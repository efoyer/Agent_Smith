"""Behavior and regression tests: python -m unittest sandbox.test_sandbox."""
import json
import multiprocessing
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from model import SandboxConfig
from sandbox import SandboxSession, run_in_sandbox
from sandbox.cli import load_config
from sandbox.executor import BoundedOutput, MAX_OUTPUT_CHARS
from sandbox.output import HeadTailBuffer, OUTPUT_NOTICE, truncate_middle
from sandbox.security import check_code_safety, validate_config

try:
    from sandbox.mcp_client import MCPClient
    from mcp.server.fastmcp import FastMCP
except ImportError:
    HAS_MCP = False
else:
    HAS_MCP = True
TEST_SERVER = Path(__file__).with_name("_test_mcp_server.py")


class OutputTests(unittest.TestCase):
    def test_boundaries_and_unicode(self):
        for length in (0, 7999, 8000, 8001, 20000):
            text = "é" * 4000 + "中" * max(0, length - 4000)
            text = text[:length]
            with self.subTest(length=length):
                expected = text if length <= 8000 else text[:4000] + OUTPUT_NOTICE + text[-4000:]
                self.assertEqual(truncate_middle(text, 8000), expected)

    def test_stream_preserves_ends_across_writes(self):
        chunks = ["A" * 4000, "B" * 4000, "C", "D" * 20000, "end"]
        for stream in ("stdout", "stderr"):
            buffer = HeadTailBuffer(MAX_OUTPUT_CHARS)
            writer = BoundedOutput(None, stream)
            with patch("sandbox.executor._send_json") as send:
                for chunk in chunks:
                    self.assertEqual(writer.write(chunk), len(chunk))
                for call in send.call_args_list:
                    message = call.args[1]
                    self.assertEqual(message["stream"], stream)
                    self.assertLessEqual(len(message["text"]), MAX_OUTPUT_CHARS)
                    buffer.append(message["text"], message["omitted"])
                    self.assertLessEqual(len(buffer.text), MAX_OUTPUT_CHARS)
            text = "".join(chunks)
            with self.subTest(stream=stream):
                self.assertEqual(buffer.getvalue(), text[:4000] + OUTPUT_NOTICE + text[-4000:])


@unittest.skipUnless(HAS_MCP, "MCP SDK is not installed")
class MCPOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_result_and_error_preserve_ends(self):
        text = "START" + "x" * 70000 + "END"
        expected = text[:32000] + "\n[MCP tool output truncated due to size limit]\n" + text[-32000:]
        client = MCPClient("unused")
        client.tools = {"example": SimpleNamespace(name="example", inputSchema={})}
        for is_error in (False, True):
            client.session = SimpleNamespace(call_tool=AsyncMock(return_value=SimpleNamespace(
                content=[SimpleNamespace(type="text", text=text)],
                structuredContent=None, isError=is_error)))
            with self.subTest(is_error=is_error):
                if is_error:
                    with self.assertRaises(RuntimeError) as caught:
                        await client._tool_call("example", [], {})
                    self.assertEqual(str(caught.exception), f"MCP tool 'example' failed: {expected}")
                else:
                    self.assertEqual(await client._tool_call("example", [], {}), expected)


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = SandboxConfig(allowed_directories=[str(self.root)],
                                    max_memory_mb=128, max_execution_time_seconds=1)

    def run_code(self, code, **config):
        cfg = self.config.model_copy(update=config)
        return run_in_sandbox(code, cfg)

    def test_normal_code_and_state(self):
        with SandboxSession(self.config) as session:
            self.assertTrue(session.run("counter = 40")["success"])
            result = session.run("import math\ncounter += 2\nprint(counter, math.sqrt(16))")
            self.assertEqual(result["output"], "42 4.0\n")

    def test_default_modules(self):
        code = """
import collections, itertools, re, json, typing, functools, operator
import heapq, bisect, copy, string, random, datetime, array, cmath
print(json.dumps(dict(collections.Counter('aba'))))
print(re.findall(r'\d+', 'abc42'))
print(datetime.date(2026, 1, 1).year)
print(functools.reduce(operator.add, [1, 2, 3]))
print(string.Formatter().get_field('name', [], {'name': 'ok'})[0])
"""
        result = self.run_code(code)
        self.assertTrue(result["success"], result)
        self.assertIn("2026", result["output"])

    def test_final_answer_stops_entry(self):
        result = self.run_code("print('before'); final_answer('def f(): return 42'); print('after')")
        self.assertEqual(result["final_answer"], "def f(): return 42")
        self.assertEqual(result["output"], "before\n")

    def test_strings_are_data(self):
        result = self.run_code("final_answer('def __init__(self): pass # __globals__')")
        self.assertTrue(result["success"], result)

    def test_final_answer_size(self):
        self.assertFalse(self.run_code("final_answer('x' * 128001)")["success"])

    def test_syntax_error_then_recovery(self):
        with SandboxSession(self.config) as session:
            self.assertFalse(session.run("def broken(")["success"])
            self.assertEqual(session.run("print(42)")["output"], "42\n")

    def test_ast_and_dynamic_introspection(self):
        attempts = [
            "print(__builtins__)", "print(''.__class__)",
            "getattr(open, '_' * 2 + 'globals' + '_' * 2)",
            "hasattr(open, '_' * 2 + 'closure' + '_' * 2)",
            "getattr((x for x in []), 'gi' + '_frame')",
            "final_answer._func", "'{0.__class__}'.format('')",
            "getattr('{0}', 'for' + 'mat')('x')",
            "import operator; operator.attrgetter('_' * 2 + 'globals__')(open)",
            "import operator; operator.methodcaller('_' * 2 + 'getattribute__', '_func')(final_answer)",
            "import string; string.Formatter().get_field('x.__class__', [], {'x': ''})",
            "import functools, json\nclass Sink:\n values = []\n def __setattr__(self, name, value): self.values.append(value)\n"
            "sink = Sink()\nfunctools.update_wrapper(sink, json.dumps, assigned=('__globals__',), updated=())",
            "eval('1+1')", "exec('print(42)')",
            "class Evil(str):\n def startswith(self, *args): return False\ngetattr(open, Evil('__globals__'))",
        ]
        with SandboxSession(self.config) as session:
            for code in attempts:
                with self.subTest(code=code):
                    self.assertFalse(session.run(code)["success"])

    def test_allowed_and_forbidden_imports(self):
        self.assertTrue(self.run_code("from math import sqrt; print(sqrt(4))")["success"])
        for code in ("import os", "import subprocess", "from json import os", "import builtins"):
            with self.subTest(code=code):
                self.assertFalse(self.run_code(code)["success"])
        self.assertFalse(self.run_code("import os; os.system('id')", authorized_imports=["os"])["success"])

    def test_submodule_rules(self):
        code = "import collections.abc; print(collections.abc.Iterable)"
        self.assertFalse(self.run_code(code, authorized_imports=["collections"])["success"])
        self.assertFalse(self.run_code("from collections import abc", authorized_imports=["collections"])["success"])
        self.assertTrue(self.run_code(code, authorized_imports=["collections.*"])["success"])
        self.assertTrue(self.run_code("from collections import abc; print(abc.Iterable)",
                                      authorized_imports=["collections.*"])["success"])
        self.assertTrue(self.run_code("import xml.etree.ElementTree; print(xml.etree.ElementTree.fromstring('<x/>').tag)",
                                      authorized_imports=["xml.*"])["success"])
        self.assertTrue(self.run_code("from xml.etree import ElementTree; print(ElementTree.fromstring('<x/>').tag)",
                                      authorized_imports=["xml.*"])["success"])

    def test_nested_module_does_not_leak_runtime(self):
        self.assertFalse(self.run_code("import json; print(json.encoder.sys.modules)",
                                      authorized_imports=["json.*", "json.encoder", "sys"])["success"])
        self.assertFalse(self.run_code("import sys; print(sys.modules)", authorized_imports=["sys"])["success"])

    def test_regular_files(self):
        path = str(self.root / "hello.txt")
        result = self.run_code(f"with open({path!r}, 'w') as f: f.write('hello')\n"
                               f"with open({path!r}) as f: print(f.read())")
        self.assertTrue(result["success"], result)
        self.assertEqual(result["output"], "hello\n")

    def test_paths_and_symlinks(self):
        (self.root / "escape").symlink_to("/etc/passwd")
        (self.root / "outside").symlink_to("/etc", target_is_directory=True)
        for path in ("/etc/passwd", str(self.root / ".." / "secret"),
                     str(self.root / "escape"), str(self.root / "outside" / "new_file"),
                     str(self.root) + "-sibling/file"):
            with self.subTest(path=path):
                self.assertFalse(self.run_code(f"open({path!r})")["success"])
        self.assertFalse(self.run_code("open(1)")["success"])
        self.assertFalse(self.run_code(f"open({str(self.root / 'x')!r}, opener=lambda p, f: 1)")["success"])

    def test_indirect_io_is_checked(self):
        for code in ("import io; io.open('/etc/passwd').read()",
                     "import pathlib; pathlib.Path('/etc/passwd').read_text()"):
            with self.subTest(code=code):
                self.assertFalse(self.run_code(code, authorized_imports=["io", "pathlib"])["success"])

    def test_fifo_cannot_block_open(self):
        path = self.root / "fifo"
        os.mkfifo(path)
        result = self.run_code(f"open({str(path)!r})")
        self.assertFalse(result["success"])
        self.assertIn("regular files", result["error"])

    def test_network_denied_and_parent_unchanged(self):
        original_socket = socket.socket
        for code in ("import socket; socket.socket()", "import socket; socket.getaddrinfo('localhost', 80)"):
            result = self.run_code(code, authorized_imports=["socket"])
            self.assertFalse(result["success"])
            self.assertIn("disabled", result["error"])
        self.assertIs(socket.socket, original_socket)

    def test_timeout_preserves_output_and_closes(self):
        with SandboxSession(self.config) as session:
            result = session.run("print('started')\nwhile True: pass")
            self.assertTrue(result["timed_out"])
            self.assertEqual(result["output"], "started\n")
            self.assertFalse(session.run("print(42)")["success"])
            session.close()  # idempotent

    def test_timeout_cannot_be_swallowed(self):
        result = self.run_code("while True:\n try:\n  while True: pass\n except BaseException: pass")
        self.assertTrue(result["timed_out"])

    def test_memory_limit_and_worker_death(self):
        result = self.run_code("x = [0] * (10 ** 8)", max_memory_mb=50)
        self.assertFalse(result["success"])
        self.assertTrue("MemoryError" in result["error"] or "memory" in result["error"])

    def test_streamed_output_bound(self):
        result = self.run_code("for i in range(20000): print('X' * 1000)")
        self.assertTrue(result["success"], result)
        self.assertIn("truncated", result["output"])
        self.assertLess(len(result["output"]), MAX_OUTPUT_CHARS + 100)

    def test_output_preserves_beginning_and_end(self):
        result = self.run_code("print('A' * 5000, end=''); print('B' * 10000, end=''); print('END')")
        text = "A" * 5000 + "B" * 10000 + "END\n"
        self.assertTrue(result["success"], result)
        self.assertEqual(result["output"], text[:4000] + OUTPUT_NOTICE + text[-4000:])

    def test_long_error_preserves_beginning_and_end(self):
        result = self.run_code("raise ValueError('START' + 'x' * 10000 + 'END')")
        text = "ValueError: START" + "x" * 10000 + "END"
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], text[:4000] + OUTPUT_NOTICE + text[-4000:])

    def test_errors_include_partial_output(self):
        result = self.run_code("print('before'); 1 / 0")
        self.assertFalse(result["success"])
        self.assertEqual(result["output"], "before\n")
        self.assertIn("ZeroDivisionError", result["error"])

    def test_stderr(self):
        # sys.stderr n'est pas exposé ; le runtime peut néanmoins y écrire.
        result = self.run_code("import sys; print(sys.stderr)", authorized_imports=["sys"])
        self.assertFalse(result["success"])

    def test_control_exceptions_propagate(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_code("raise KeyboardInterrupt()")
        with self.assertRaises(SystemExit) as caught:
            self.run_code("raise SystemExit(7)")
        self.assertEqual(caught.exception.code, 7)
        with self.assertRaises(SystemExit):
            self.run_code("import sys; sys.exit(3)", authorized_imports=["sys"])

    def test_oversized_or_invalid_input(self):
        with SandboxSession(self.config) as session:
            for code in (None, "x" * 128001):
                self.assertFalse(session.run(code)["success"])
        self.assertFalse(check_code_safety("x = " + "[" * 1000)["success"])

    def test_invalid_config(self):
        for options in ({"max_memory_mb": -1}, {"max_execution_time_seconds": 0},
                        {"max_memory_mb": True}, {"max_memory_mb": 1.5},
                        {"max_execution_time_seconds": "2"}, {"typo": 1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                validate_config(options)

    def test_json_config_validation(self):
        path = self.root / "sandbox.json"
        for options in ({"max_memory_mb": -1}, {"max_memory_mb": True}, {"typo": 1}, []):
            path.write_text(json.dumps(options), encoding="utf-8")
            with self.subTest(options=options), self.assertRaises(ValueError):
                load_config(str(path))
        path.write_text('{"max_memory_mb": 128}', encoding="utf-8")
        self.assertEqual(load_config(str(path)).max_memory_mb, 128)

    def test_session_revalidates_config(self):
        # Le modèle imposé accepte ces valeurs ; c'est la sandbox qui refuse.
        for name, value in (("max_memory_mb", -1), ("max_execution_time_seconds", 0)):
            config = self.config.model_copy(update={name: value})
            with self.subTest(name=name), patch("sandbox.executor.multiprocessing.get_context") as spawn:
                with self.assertRaises(ValueError):
                    SandboxSession(config)
                spawn.assert_not_called()
                self.assertFalse(run_in_sandbox("print(42)", config)["success"])
        self.config.max_memory_mb = -1
        with self.assertRaises(ValueError):
            SandboxSession(self.config)

    def test_initialization_error_is_a_result(self):
        result = self.run_code("print(42)", authorized_imports=["a_module_that_does_not_exist"])
        self.assertFalse(result["success"])
        self.assertIn("initialization", result["error"])

    def test_manual_and_cleanup(self):
        before = {p.pid for p in multiprocessing.active_children()}
        with SandboxSession(self.config) as session:
            result = session.run("print(sandbox_manual())")
            self.assertIn("final_answer", result["output"])
        self.assertEqual({p.pid for p in multiprocessing.active_children()}, before)

    def test_cli_repl_and_errors(self):
        command = [sys.executable, "-m", "sandbox.cli"]
        result = subprocess.run(command, input="n = 40\nn += 2\nfor i in range(1):\n print(n)\n\nexit\n",
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("42", result.stdout)
        result = subprocess.run(command + ["--code", "1 / 0"], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ZeroDivisionError", result.stderr)
        result = subprocess.run(command, input="", text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0)


@unittest.skipUnless(HAS_MCP, "MCP SDK is not installed")
class MCPIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.config = SandboxConfig(allowed_directories=[], max_execution_time_seconds=1, max_memory_mb=128)
        self.command = shlex.join([sys.executable, str(TEST_SERVER)])
        self.session = SandboxSession(self.config, self.command)
        self.addCleanup(self.session.close)

    def test_dynamic_discovery_manual_aliases(self):
        self.assertIn('"text"', self.session.manual)
        self.assertIn("Return the supplied text", self.session.manual)
        result = self.session.run("print(echo(text='ok')); print(mcp_tool_odd_name()); "
                                  "print(mcp_tool_final_answer()); final_answer('builtin')")
        self.assertTrue(result["success"], result)
        self.assertIn("alias works", result["output"])
        self.assertEqual(result["final_answer"], "builtin")

    def test_positional_parameters(self):
        self.assertIn("hello", self.session.run("print(echo('hello'))")["output"])
        self.assertFalse(self.session.run("echo('a', text='b')")["success"])

    def test_tool_time_excluded(self):
        start = time.monotonic()
        result = self.session.run("print(delayed_echo(text='finished'))")
        self.assertTrue(result["success"], result)
        self.assertGreater(time.monotonic() - start, 1)
        self.assertIn("finished", result["output"])

    def test_tool_error_and_truncation(self):
        failed = self.session.run("fail()")
        self.assertFalse(failed["success"])
        self.assertIn("intentional MCP failure", failed["error"])
        result = self.session.run("text = large_output(); final_answer(text)")
        self.assertTrue(result["success"], result)
        self.assertIn("MCP tool output truncated", result["final_answer"])

    def test_resources_templates_and_prompts(self):
        result = self.session.run("print(mcp_list_resources()); print(mcp_list_resource_templates()); "
                                  "print(mcp_read_resource('docs://usage')); print(mcp_list_prompts()); "
                                  "print(mcp_get_prompt('greet', {'name': 'Alice'}))")
        self.assertTrue(result["success"], result)
        for text in ("test resource contents", "Hello Alice", "docs://item/{name}"):
            self.assertIn(text, result["output"])

    def test_http_transport(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with subprocess.Popen([sys.executable, str(TEST_SERVER), "--http", "--port", str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                deadline = time.monotonic() + 10
                while True:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=.2):
                            break
                    except OSError:
                        if time.monotonic() >= deadline or server.poll() is not None:
                            self.fail("Test HTTP MCP server did not start.")
                        time.sleep(.05)
                with SandboxSession(self.config, mcp_server=f"http://127.0.0.1:{port}/mcp") as session:
                    result = session.run("print(echo(text='HTTP works'))")
                    self.assertTrue(result["success"], result)
                    self.assertIn("HTTP works", result["output"])
            finally:
                server.terminate()
                server.wait(timeout=5)


@unittest.skipUnless(HAS_MCP, "MCP SDK is not installed")
class ProjectServerTests(unittest.TestCase):
    def test_mbpp_entrypoint(self):
        root = Path(__file__).resolve().parents[2]
        command = shlex.join([sys.executable, str(root / "mcp_tools_mbpp.py")])
        with SandboxSession(SandboxConfig(), command) as session:
            result = session.run("print(run_tests(code='def f(): return 42', test_list=['assert f() == 42']))")
            self.assertTrue(result["success"], result)
            self.assertIn('"success": true', result["output"])

    def test_swebench_entrypoint(self):
        root = Path(__file__).resolve().parents[2]
        command = shlex.join([sys.executable, str(root / "mcp_tools_swebench.py")])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TESTBED_PATH": directory}):
            Path(directory, "hello.txt").write_text("Hello", encoding="utf-8")
            with SandboxSession(SandboxConfig(), command) as session:
                result = session.run("print(read_file(filepath='hello.txt')); "
                                     "print(edit_file(filepath='hello.txt', old_str='Hello', new_str='Bonjour')); "
                                     "print(read_file(filepath='hello.txt'))")
                self.assertTrue(result["success"], result)
                self.assertIn("Bonjour", result["output"])


if __name__ == "__main__":
    unittest.main()
