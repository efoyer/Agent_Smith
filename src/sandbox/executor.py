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

def _sandbox_worker(code: str, config: SandboxConfig, queue: multiprocessing.Queue, mcp_command):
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
        exec_globals = {"__builtins__": get_sandbox_builtins(config)}
        if client is not None:
            exec_globals.update(client.tools)

        with redirect_stdout(exit_buffer), redirect_stderr(error_buffer):
            try:
                queue.put("READY")
                exec(code, exec_globals)
            except BaseException:
                exc_trace = traceback.format_exc()
                if error_buffer.getvalue():
                    exc_trace += f"\n{error_buffer.getvalue()}"
                queue.put({"success": False, "error": (f"{exc_trace}"), "output": _trunc_output(exit_buffer.getvalue())})
            else:
                queue.put({"success": True, "output": _trunc_output(exit_buffer.getvalue())})
    except BaseException as e:
        queue.put({"success": False, "error": (f"{traceback.format_exc()}"), "output": _trunc_output(exit_buffer.getvalue())})
    finally:
        if client is not None:
            client.stop()

def run_in_sandbox(code: str, config: SandboxConfig, mcp_command: str = None):
    """Main entry point to validate and run code inside the isolated Sandbox.

    Performs static pre-validation via AST before instantiating an isolated
    subprocess subject to a maximum execution timeout.

    Args:
        code (str): The Python code to execute.
        config (SandboxConfig): Security parameters (timeouts, memory, allowed directories).
        mcp_command (str | None, optional): Command to initialize the MCP server
            (e.g., ``python3 -m mcp_tools_swebench``). Defaults to `None`.

    Returns:
        dict: A dictionary describing the execution result:
            - ``success`` (bool): `True` if execution completed without exceptions.
            - ``output`` (str): Captured print statements and standard output (`stdout`).
            - ``error`` (str, optional): Full traceback or error message upon failure.
    """
    test_syntax = check_code_safety(code)
    if not test_syntax["success"]:
        return test_syntax

    queue = multiprocessing.SimpleQueue()
    process = multiprocessing.Process(target=_sandbox_worker, args=(code, config, queue, mcp_command))
    process.start()
    status = queue.get()
    if status == "READY":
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
    return status

