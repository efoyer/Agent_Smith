from model import SandboxConfig
from .security import disable_network, get_sandbox_builtins, check_code_safety, ValidImport, secure_module
from contextlib import redirect_stderr, redirect_stdout
from .mcp_client import MCPClient
from pathlib import Path
import resource
import multiprocessing
import sys
import io
import traceback
import os
import signal
import queue as queue_mod

MAX_OUTPUT_CHARS = 8000

def _limit_memory(config: SandboxConfig):
    """Sets the maximum virtual memory (RAM) limit allocated to the current process.

    Args:
        config (SandboxConfig): Configuration object containing the memory
            limit in megabytes (`max_memory_mb`).
    """
    max_memory = config.max_memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (max_memory, max_memory))

def _trunc_output(text: str, max_chars: int = MAX_OUTPUT_CHARS):
    if len(text) > max_chars:
        return text[:max_chars] + "\n[Output truncated due to size limit]"
    return text

def _trunc_error(text: str, max_chars: int = MAX_OUTPUT_CHARS):
    if len(text) > max_chars:
        return text[max_chars // 2:max_chars] + text[:max_chars // 2] + "\n[Error output truncated due to size limit]"
    return text

class FinalAnswerException(BaseException):
    def __init__(self, value):
        self.value = value
    
def final_answer(val):
    raise FinalAnswerException(str(val))

def _sandbox_worker(code: str, config: SandboxConfig, conn: multiprocessing.Queue, mcp_command):
    """Executes Python code in a dedicated subprocess under security constraints.

    This function serves as the entry point for the `multiprocessing` worker. It:
    1. Initializes the connection to the MCP server if a command is provided.
    2. Applies system restrictions (RAM memory, network, import filtering).
    3. Prepares the restricted global scope (filtered `__builtins__` + MCP functions).
    4. Redirects `stdout` and `stderr` to capture user code output.
    5. Executes the code via `exec()` and sends the result dictionary through the `queue`.
    6. Guarantees the shutdown of the MCP client in the `finally` block.

    Args:
        code (str): The dynamic Python script to execute.
        config (SandboxConfig): Configuration settings for sandbox constraints.
        queue (multiprocessing.Queue): Inter-process queue to return the result.
        mcp_command (str | None): Command to launch the MCP tool server,
            or `None` if no MCP server is required.
    """
    try:
        os.setsid()
    except Exception:
        pass

    client = None
    exit_buffer = io.StringIO()
    error_buffer = io.StringIO()
    try:
        if mcp_command is not None:
            client = MCPClient(mcp_command)
            client.connect()
        _limit_memory(config)
        disable_network()
        secure_module(config)
        sys.meta_path.insert(0, ValidImport(config))

        exec_globals = {"__builtins__": get_sandbox_builtins(config),
                        "__name__": "__main__",
                        "final_answer": final_answer}

        if client is not None:
            exec_globals.update(client.tools)

        with redirect_stdout(exit_buffer), redirect_stderr(error_buffer):
            try:
                conn.send("READY")
                exec(code, exec_globals)
            except Exception:
                exc_trace = traceback.format_exc()
                if error_buffer.getvalue():
                    exc_trace += f"\n{error_buffer.getvalue()}"
                out = _trunc_output(exit_buffer.getvalue())
                conn.send({"success": False, "error": (f"{exc_trace}"), "output": out})
            else:
                out = _trunc_output(exit_buffer.getvalue())
                conn.send({"success": True, "output": out})
    except Exception as e:
        out = _trunc_output(exit_buffer.getvalue())
        err = _trunc_error(error_buffer.getvalue() + f"\n{traceback.format_exc()}")
        conn.send({"success": False, "error": err, "output": out})
    except FinalAnswerException as fae:
        conn.send({"success": True, "output": _trunc_output(exit_buffer.getvalue()), "final_answer": fae.value})
    except KeyboardInterrupt:
        out = _trunc_output(exit_buffer.getvalue())
        err = _trunc_error(error_buffer.getvalue() + f"\nExecution interrupted by user.")
        conn.send({"success": False, "error": err, "output": out})
    except SystemExit:
        out = _trunc_output(exit_buffer.getvalue())
        err = _trunc_error(error_buffer.getvalue() + f"\nExecution terminated via sys.exit().")
        conn.send({"success": False, "error": err, "output": out})
    finally:
        if client is not None:
            client.stop()


def _kill(process):
    try:
        pgid = os.getpgid(process.pid)
        if pgid != os.getpgrp():          # ne jamais tuer son propre groupe
            os.killpg(pgid, signal.SIGKILL)
        else:
            process.kill()
    except Exception:
        process.kill()
    process.join()

def run_in_sandbox(code: str, config: SandboxConfig, mcp_command: str = None):
    test_syntax = check_code_safety(code)
    if not test_syntax["success"]:
        return test_syntax

    parent_conn, child_conn = multiprocessing.Pipe(duplex=False)
    process = multiprocessing.Process(
        target=_sandbox_worker, args=(code, config, child_conn, mcp_command)
    )
    process.start()
    child_conn.close()   # important : permet de détecter la mort de l'enfant (EOF)

    try:
        # 1. Initialisation
        if not parent_conn.poll(35.0):
            _kill(process)
            return {"success": False, "error": "Sandbox worker failed to initialize.", "output": ""}
        try:
            status = parent_conn.recv()
        except EOFError:
            process.join()
            return {"success": False, "error": "Worker died during initialization.", "output": ""}
        if status != "READY":
            process.join()
            return status

        # 2. Exécution
        if not parent_conn.poll(config.max_execution_time_seconds):
            _kill(process)
            return {"success": False, "error": "Execution timed out.", "output": ""}
        try:
            result = parent_conn.recv()
        except EOFError:
            process.join()
            return {"success": False,
                    "error": "Process terminated abnormally (e.g. memory limit exceeded or system kill).",
                    "output": ""}

        process.join(timeout=5)
        if process.is_alive():
            _kill(process)
        return result
    finally:
        parent_conn.close()


# def run_in_sandbox(code: str, config: SandboxConfig, mcp_command: str = None):
#     """Main entry point to validate and run code inside the isolated Sandbox.

#     Performs static pre-validation via AST before instantiating an isolated
#     subprocess subject to a maximum execution timeout.

#     Args:
#         code (str): The Python code to execute.
#         config (SandboxConfig): Security parameters (timeouts, memory, allowed directories).
#         mcp_command (str | None, optional): Command to initialize the MCP server
#             (e.g., ``python3 -m mcp_tools_swebench``). Defaults to `None`.

#     Returns:
#         dict: A dictionary describing the execution result:
#             - ``success`` (bool): `True` if execution completed without exceptions.
#             - ``output`` (str): Captured print statements and standard output (`stdout`).
#             - ``error`` (str, optional): Full traceback or error message upon failure.
#     """
    
#     test_syntax = check_code_safety(code)
#     if not test_syntax["success"]:
#         return test_syntax

#     queue = multiprocessing.SimpleQueue()
#     process = multiprocessing.Process(target=_sandbox_worker, args=(code, config, queue, mcp_command))
#     process.start()
#     try:
#         status = queue.get(timeout=5.0)
#     except Exception:
#         if process.is_alive():
#             try:
#                 os.killpg(os.getpgid(process.pid), signal.SIGKILL)
#             except Exception:
#                 process.kill()
#             process.join()
#         return {
#             "success": False,
#             "error": "Execution timed out.",
#             "output": "",
#         }
#     if status != "READY":
#         process.join()
#         return status
#     process.join(timeout=config.max_execution_time_seconds)
#     if process.is_alive():
#         try:
#             os.killpg(os.getpgid(process.pid), signal.SIGKILL)
#         except Exception:
#             process.kill()
#         process.join()
#         return {
#             "success": False,
#             "error": "Sandbox worker failed to initialize.",
#             "output": "",
#         }
#     if not queue.empty():
#         return queue.get()

#     return {
#         "success": False,
#         "error": "Process terminated abnormally (e.g. memory limit exceeded or system kill).",
#         "output": "",
#     }

