from model import SandboxConfig
from .security import disable_network, get_sandbox_builtins, check_code_safety, ValidImport
from contextlib import redirect_stderr, redirect_stdout
from .mcp_client import MCPClient
import resource
import multiprocessing
import sys
import io
import traceback

def _limit_memory(config: SandboxConfig):
    max_memory = config.max_memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (max_memory, max_memory))

def _sandbox_worker(code: str, config: SandboxConfig, queue: multiprocessing.Queue, mcp_command):
    client = None
    exit_buffer = io.StringIO()
    error_buffer = io.StringIO()
    try:
        if mcp_command is not None:
            client = MCPClient(mcp_command)
            client.connect()
        _limit_memory(config)
        disable_network()
        sys.meta_path.insert(0, ValidImport(config))
        exec_globals = {"__builtins__": get_sandbox_builtins(config)}
        if client is not None:
            exec_globals.update(client.tools)



        with redirect_stdout(exit_buffer), redirect_stderr(error_buffer):
            try:
                exec(code, exec_globals)
            except Exception:
                exc_trace = traceback.format_exc()
                if error_buffer.getvalue():
                    exc_trace += f"\n{error_buffer.getvalue()}"
                queue.put({"success": False, "error": (f"{exc_trace}"), "output": exit_buffer.getvalue()})
            else:
                queue.put({"success": True, "output": exit_buffer.getvalue()})
    except Exception as e:
        queue.put({"success": False, "error": (f"{traceback.format_exc()}"), "output": exit_buffer.getvalue()})
    finally:
        if client is not None:
            client.stop()

def run_in_sandbox(code: str, config: SandboxConfig, mcp_command: str = None):
    test_syntax = check_code_safety(code)
    if not test_syntax["success"]:
        return test_syntax

    queue = multiprocessing.SimpleQueue()
    process = multiprocessing.Process(target=_sandbox_worker, args=(code, config, queue, mcp_command))
    process.start()
    process.join(timeout=config.max_execution_time_seconds)
    if process.is_alive():
        process.kill()
        process.join()
        return {"success": False, "error": "Execution timed out.", "output": ""}
    else:
        if not queue.empty():
            return queue.get()
        else:
            return {
            "success": False,
            "error": "Process terminated abnormally (e.g. memory limit exceeded or system kill).",
            "output": "",
            }

