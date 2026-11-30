"""Persistent session: the agent supervises; only the worker executes LLM code."""

import json
import multiprocessing
import os
import resource
import signal
import sys
import time
from contextlib import redirect_stderr, redirect_stdout

from model import SandboxConfig
from .output import HeadTailBuffer, OUTPUT_NOTICE, truncate_middle
from .security import (
    MAX_CODE_CHARS, FilePolicy, SafeCallable, check_code_safety,
    disable_network, get_sandbox_builtins, prepare_imports, validate_config,
)

MAX_OUTPUT_CHARS = 8000
MAX_MESSAGE_BYTES = 2_000_000
MAX_FINAL_CHARS = 128_000


def _send_json(conn, data):
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).encode("utf-8")
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ValueError("Sandbox message exceeds the size limit.")
    conn.send_bytes(payload)


def _recv_json(conn):
    return json.loads(conn.recv_bytes(MAX_MESSAGE_BYTES).decode("utf-8"))


def _failure(error, output="", stderr="", **extra):
    return {"success": False, "output": output, "stderr": stderr,
            "error": truncate_middle(error, MAX_OUTPUT_CHARS), **extra}


class BoundedOutput:
    """Send bounded chunks to preserve the beginning and end of the stream."""

    def __init__(self, conn, stream):
        self.conn = conn
        self.stream = stream

    def write(self, text):
        if text:
            omitted = len(text) > MAX_OUTPUT_CHARS
            chunk = truncate_middle(text, MAX_OUTPUT_CHARS, notice="")
            _send_json(self.conn, {"kind": "stream", "stream": self.stream,
                                   "text": chunk, "omitted": omitted})
        return len(text)

    def flush(self):
        pass


class FinalAnswerException(BaseException):
    def __init__(self, value):
        self.value = value


class SandboxManual(str):
    """Expose the manual as text while preserving sandbox_manual()."""

    __slots__ = ()

    def __call__(self):
        return str(self)


def _sandbox_worker(config, conn, tool_names, manual):
    """Run without the MCP SDK, network threads, or environment secrets."""
    try:
        os.setsid()
        os.environ.clear()
        prepare_imports(config)

        memory = config.max_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        policy = FilePolicy(config)
        disable_network()
        sys.addaudithook(policy.audit)

        def final_answer(code):
            answer = str(code)
            if len(answer) > MAX_FINAL_CHARS:
                raise ValueError("final_answer exceeds 128000 characters.")
            raise FinalAnswerException(answer)

        def make_remote(name):
            def remote(*args, **kwargs):
                _send_json(conn, {"kind": "mcp", "name": name, "args": args, "kwargs": kwargs})
                reply = _recv_json(conn)
                if not reply.get("success"):
                    raise RuntimeError(reply.get("error", "MCP request failed."))
                return reply["value"]
            return SafeCallable(remote)

        namespace = {
            "__builtins__": get_sandbox_builtins(config, policy),
            "__name__": "__main__",
            "final_answer": SafeCallable(final_answer),
            "sandbox_manual": SandboxManual(manual),
            "dir": SafeCallable(lambda: sorted(
                name for name in namespace if not name.startswith("_")
            ))
        }
        namespace.update({name: make_remote(name) for name in tool_names})
        _send_json(conn, {"kind": "ready"})
    except Exception as exc:
        _send_json(conn, {"kind": "init_error", "error": truncate_middle(
            f"{type(exc).__name__}: {exc}", MAX_OUTPUT_CHARS)})
        conn.close()
        return

    try:
        while True:
            request = _recv_json(conn)
            if request["kind"] == "stop":
                break
            code = request["code"]
            validation = check_code_safety(code)
            if not validation["success"]:
                validation["error"] = truncate_middle(validation["error"], MAX_OUTPUT_CHARS)
                _send_json(conn, {"kind": "result", **validation})
                continue
            try:
                compiled = compile(code, "<sandbox>", "exec")
            except Exception as exc:
                _send_json(conn, {"kind": "result", "success": False,
                                  "error": truncate_middle(f"{type(exc).__name__}: {exc}", MAX_OUTPUT_CHARS)})
                continue
            policy.entry_code = compiled
            stdout = BoundedOutput(conn, "stdout")
            stderr = BoundedOutput(conn, "stderr")
            result = {"kind": "result", "success": True, "error": None}
            with redirect_stdout(stdout), redirect_stderr(stderr):
                policy.active = True
                try:
                    #Execute le code
                    exec(compiled, namespace)
                except FinalAnswerException as exc:
                    result["final_answer"] = exc.value
                except KeyboardInterrupt:
                    result.update(success=False, status="keyboard_interrupt", error="Execution interrupted.")
                except SystemExit as exc:
                    status = exc.code if type(exc.code) is int else (0 if exc.code is None else 1)
                    result.update(success=False, status="system_exit", exit_code=status, error="Execution exited.")
                except BaseException as exc:
                    result.update(success=False, error=truncate_middle(
                        f"{type(exc).__name__}: {exc}", MAX_OUTPUT_CHARS))
                finally:
                    policy.active = False
                    policy.entry_code = None
            _send_json(conn, result)
    except (EOFError, BrokenPipeError, OSError):
        pass
    finally:
        conn.close()


class SandboxSession:
    """Supervise the worker and MCP tools without executing code in the agent.

    A session preserves its namespace. A timeout or worker death closes the
    session, and the caller must create a new one.
    """

    def __init__(self, config: SandboxConfig, mcp_command=None, *, mcp_server=None):
        self.config = validate_config(config).model_copy(deep=True)
        self.client = None
        self.process = None
        self.parent_conn = None
        self.closed = False
        if mcp_command and mcp_server:
            raise ValueError("Choose either MCP stdio or HTTP.")
        try:
            if mcp_command or mcp_server:
                from .mcp_client import MCPClient
                self.client = MCPClient(mcp_command, url=mcp_server)
                self.client.connect()
            self.manual = self._make_manual()
            names = list(self.client.tools) if self.client else []
            if self.client:
                names += ["mcp_list_resources", "mcp_list_resource_templates", "mcp_read_resource",
                          "mcp_list_prompts", "mcp_get_prompt"]
            ctx = multiprocessing.get_context("spawn")
            self.parent_conn, child_conn = ctx.Pipe()
            self.process = ctx.Process(target=_sandbox_worker,
                                       args=(self.config, child_conn, names, self.manual))
            try:
                self.process.start()
            finally:
                child_conn.close()
            if not self.parent_conn.poll(15):
                raise RuntimeError("Sandbox worker initialization timed out.")
            try:
                status = _recv_json(self.parent_conn)
            except EOFError:
                raise RuntimeError("Sandbox worker stopped during initialization.") from None
            if status.get("kind") != "ready":
                raise RuntimeError(status.get("error", "Sandbox initialization failed."))
        except BaseException:
            self.close()
            raise

    def _make_manual(self):
        text = (
            "Python sandbox\n"
            f"Imports: {', '.join(self.config.authorized_imports)}. Runtime/system modules remain blocked.\n"
            f"File roots: {', '.join(self.config.allowed_directories)}. Use open() for regular files.\n"
            f"Code timeout: {self.config.max_execution_time_seconds}s (MCP time excluded). "
            f"Virtual memory: {self.config.max_memory_mb} MiB.\n"
            "No network, subprocesses, private attributes or dynamic exec/eval. Use f-strings.\n"
            "Variables persist. print() is captured (8000 characters per stream; "
            "on overflow, first 4000 and last 4000 characters plus a truncation marker).\n"
            "final_answer(answer) ends the current entry and returns the final string (max 128000 characters).\n"
            "sandbox_manual contains this manual as text; sandbox_manual() also returns it.\n"
        )
        if self.client:
            text += self.client.manual()
        return text

    def run(self, code: str) -> dict:
        if self.closed:
            return _failure("Sandbox session is closed; create a new session.")
        if not isinstance(code, str) or len(code) > MAX_CODE_CHARS:
            return _failure("Code must be a string of at most 128000 characters.")
        output = {"stdout": "", "stderr": ""}
        buffers = {stream: HeadTailBuffer(MAX_OUTPUT_CHARS) for stream in output}
        deadline = time.monotonic() + self.config.max_execution_time_seconds
        try:
            _send_json(self.parent_conn, {"kind": "run", "code": code})
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self.parent_conn.poll(remaining):
                    self.close()
                    return _failure("Execution timed out; output is partial and the session is closed.",
                                    output["stdout"], output["stderr"], timed_out=True)
                message = _recv_json(self.parent_conn)
                kind = message.get("kind")
                if kind == "stream":
                    stream = message["stream"]
                    buffers[stream].append(message["text"], message.get("omitted", False))
                    output[stream] = buffers[stream].getvalue()
                elif kind == "mcp":
                    start = time.monotonic()
                    try:
                        if self.client is None:
                            raise RuntimeError("No MCP server is connected.")
                        value = self.client.dispatch(message["name"], message["args"], message["kwargs"])
                        reply = {"success": True, "value": value}
                    except Exception as exc:
                        reply = {"success": False, "error": truncate_middle(str(exc), MAX_OUTPUT_CHARS)}
                    _send_json(self.parent_conn, reply)
                    deadline += time.monotonic() - start
                elif kind == "result":
                    message.pop("kind")
                    message.update(output=output["stdout"], stderr=output["stderr"])
                    if message.get("status") == "keyboard_interrupt":
                        self.close()
                        raise KeyboardInterrupt()
                    if message.get("status") == "system_exit":
                        self.close()
                        raise SystemExit(message["exit_code"])
                    return message
                else:
                    raise ValueError("Invalid sandbox protocol message.")
        except (EOFError, OSError, ValueError, TypeError, KeyError) as exc:
            self.close()
            return _failure(f"Sandbox worker stopped or protocol failed (memory limit possible): {exc}",
                            output["stdout"], output["stderr"])
        except BaseException:
            self.close()
            raise

    def close(self):
        """Close idempotently; never kill the parent process group."""
        if self.closed:
            return
        self.closed = True
        if self.process is not None and self.process.pid is not None:
            if self.process.is_alive():
                try:
                    if os.getpgid(self.process.pid) == self.process.pid:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    else:
                        self.process.kill()
                except ProcessLookupError:
                    pass
            self.process.join(2)
            self.process.close()
        if self.parent_conn is not None:
            self.parent_conn.close()
        if self.client is not None:
            self.client.stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def run_in_sandbox(code: str, config: SandboxConfig, mcp_command=None, *, mcp_server=None) -> dict:
    """Run once without sharing state with subsequent calls."""
    try:
        with SandboxSession(config, mcp_command, mcp_server=mcp_server) as session:
            return session.run(code)
    except (RuntimeError, ValueError, OSError, ImportError) as exc:
        return _failure(f"Sandbox initialization failed: {exc}")
