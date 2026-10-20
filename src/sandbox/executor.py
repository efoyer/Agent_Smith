from ..model import SandboxConfig
from .security import disable_network, get_sandbox_builtins, ValidImport
from contextlib import redirect_stderr, redirect_stdout
import resource
import multiprocessing
import sys
import io



def _limit_memory(config: SandboxConfig):
    max_memory = config.max_memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (max_memory, max_memory))

def _sandbox_worker(code: str, config: SandboxConfig, queue: multiprocessing.Queue):
    _limit_memory(config)
    disable_network()
    sys.meta_path.insert(0, ValidImport(config))
    exec_globals = {"__builtins__": get_sandbox_builtins(config)}

    exit_buffer = io.StringIO()
    error_buffer = io.StringIO()
    with redirect_stdout(exit_buffer), redirect_stderr(error_buffer):
        try:
            exec(code, exec_globals)
        except Exception as e:
            queue.put({"success": False, "error": (f"{type(e).__name__}: {e}\n{error_buffer.getvalue()}"), "output": exit_buffer.getvalue()})
        else:
            queue.put({"success": True, "output": exit_buffer.getvalue()})

def run_in_sandbox(code: str, config: SandboxConfig):
    queue = multiprocessing.Queue()
    process = multiprocessing.Process(target=_sandbox_worker, args=(code, config, queue))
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

