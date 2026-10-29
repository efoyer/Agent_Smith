import io
import multiprocessing
import os
import resource
import signal
import sys
import json
import traceback
from contextlib import redirect_stderr, redirect_stdout

from model import SandboxConfig
from .mcp_client import MCPClient
from .security import (
    ValidImport,
    check_code_safety,
    disable_network,
    get_sandbox_builtins,
    secure_module,
)

MAX_OUTPUT_CHARS = 8000


def _limit_memory(config: SandboxConfig):
    """Définit la limite maximale de mémoire virtuelle (RAM) allouée au processus."""
    max_memory = config.max_memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (max_memory, max_memory))


def _send_json(conn, data):
    payload = json.dumps(data).encode("utf-8")
    conn.send_bytes(payload)


def _recv_json(conn):
    payload = conn.recv_bytes()
    return json.loads(payload.decode("utf-8"))


def _trunc_output(text: str, max_chars: int = MAX_OUTPUT_CHARS):
    if len(text) > max_chars:
        return text[:max_chars] + "\n[Output truncated due to size limit]"
    return text


def _trunc_error(text: str, max_chars: int = MAX_OUTPUT_CHARS):
    if len(text) > max_chars:
        return text[max_chars // 2 : max_chars] + text[: max_chars // 2] + "\n[Error output truncated due to size limit]"
    return text


class FinalAnswerException(BaseException):
    def __init__(self, value):
        self.value = value


class SafeCallable:
    """Enveloppe les fonctions pour bloquer l'évasion via object.__getattribute__."""

    __slots__ = ["_func"]

    def __init__(self, func):
        object.__setattr__(self, "_func", func)

    def __getattribute__(self, name):
        if name == "__call__":
            return object.__getattribute__(self, name)
        from .security import SecurityError

        raise SecurityError(f"Access to internal attribute '{name}' on SafeCallable is strictly forbidden.")

    def __call__(self, *args, **kwargs):
        func = object.__getattribute__(self, "_func")
        return func(*args, **kwargs)


def _timeout_handler(signum, frame):
    """Intercepte les signaux SIGXCPU et SIGALRM en cas de dépassement de temps."""
    raise TimeoutError("Execution timed out.")


def _clean_environment():
    allowed_vars = {"PATH", "PYTHONPATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "TEMP", "TMP"}
    for key in list(os.environ.keys()):
        if key not in allowed_vars:
            del os.environ[key]


def _sandbox_worker(config: SandboxConfig, conn, mcp_command: str | None = None):
    """Processus de travail persistant de la Sandbox (REPL)."""
    _clean_environment()
    try:
        os.setsid()
    except Exception:
        pass

    client = None
    try:
        # 1. Initialisation MCP
        if mcp_command is not None:
            client = MCPClient(mcp_command)
            client.connect()

        # 2. Sécurité système
        _limit_memory(config)
        disable_network()
        secure_module(config)
        sys.meta_path.insert(0, ValidImport(config))

        # 3. Association des gestionnaires de signaux de timeout
        signal.signal(signal.SIGXCPU, _timeout_handler)
        signal.signal(signal.SIGALRM, _timeout_handler)

        def _trigger_final(val):
            raise FinalAnswerException(str(val))

        exec_globals = {
            "__builtins__": get_sandbox_builtins(config),
            "__name__": "__main__",
            "final_answer": SafeCallable(_trigger_final),
        }

        if client is not None:
            exec_globals.update({k: SafeCallable(v) for k, v in client.tools.items()})

        _send_json(conn, "READY")

        while True:
            try:
                code = _recv_json(conn)
                if code == "STOP":
                    break

                # Ajustement de la limite douce CPU sans toucher à la limite dure
                try:
                    soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
                    usage = resource.getrusage(resource.RUSAGE_SELF)
                    current_cpu = usage.ru_utime + usage.ru_stime
                    max_cpu = max(1, int(config.max_execution_time_seconds))
                    resource.setrlimit(resource.RLIMIT_CPU, (int(current_cpu) + max_cpu, hard))
                except Exception:
                    pass

                # Armement de l'alarme temps-réel (fallback)
                timeout_sec = max(1, int(config.max_execution_time_seconds))
                signal.alarm(timeout_sec)

                exit_buffer = io.StringIO()
                error_buffer = io.StringIO()

                with redirect_stdout(exit_buffer), redirect_stderr(error_buffer):
                    try:
                        exec(code, exec_globals)
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        _send_json(conn, {"success": True, "output": out})

                    except TimeoutError as e:
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        _send_json(conn, {"success": False, "error": _trunc_error(str(e)), "output": out})

                    except FinalAnswerException as fae:
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        _send_json(conn, {"success": True, "output": out, "final_answer": fae.value})

                    except KeyboardInterrupt:
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        err = _trunc_error(error_buffer.getvalue() + "\nExecution interrupted by user.")
                        _send_json(conn, {"success": False, "error": err, "output": out, "status": "keyboard_interrupt"})

                    except SystemExit:
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        err = _trunc_error(error_buffer.getvalue() + "\nExecution terminated via sys.exit().")
                        _send_json(conn, {"success": False, "error": err, "output": out, "status": "system_exit"})

                    except Exception:
                        signal.alarm(0)
                        out = _trunc_output(exit_buffer.getvalue())
                        err = _trunc_error(error_buffer.getvalue() + "\n" + traceback.format_exc())
                        _send_json(conn, {"success": False, "error": err, "output": out})

            except EOFError:
                break
    finally:
        signal.alarm(0)
        if client is not None:
            client.stop()


class SandboxSession:
    def __init__(self, config: SandboxConfig, mcp_command: str | None = None):
        self.config = config

        ctx = multiprocessing.get_context("spawn")
        self.parent_conn, self.child_conn = ctx.Pipe(duplex=True)
        self.process = ctx.Process(
            target=_sandbox_worker, args=(config, self.child_conn, mcp_command)
        )

        self.process.start()

        if not self.parent_conn.poll(35.0):
            self.close()
            raise RuntimeError("Le worker Sandbox n'a pas répondu dans le délai d'initialisation.")

        try:
            status = self.parent_conn.recv()
            if status != "READY":
                self.close()
                raise RuntimeError(f"L'initialisation de la sandbox a échoué: {status}")
        except EOFError:
            self.close()
            raise RuntimeError("Le worker de la sandbox s'est arrêté pendant l'initialisation.")

    def run(self, code: str) -> dict:
        test_syntax = check_code_safety(code)
        if not test_syntax["success"]:
            return test_syntax

        _send_json(self.parent_conn, code)
        wall_clock_timeout = float(self.config.max_execution_time_seconds) + 5.0

        if self.parent_conn.poll(wall_clock_timeout):
            try:
                res = _recv_json(self.parent_conn)
            except EOFError:
                return {
                    "success": False,
                    "error": "Processus terminé anormalement (ex: limite mémoire RAM dépassée ou SIGKILL).",
                    "output": "",
                }

            if isinstance(res, dict):
                if res.get("status") == "keyboard_interrupt":
                    raise KeyboardInterrupt()
            return res
        else:
            self.close()
            return {
                "success": False,
                "error": "Execution timed out (worker no longer responding).",
                "output": "",
            }

    def close(self):
        try:
            _send_json(self.parent_conn, "STOP")
        except Exception:
            pass

        self.process.join(2)
        if self.process.is_alive():
            try:
                os.killpg(os.getpgid(self.process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass


def run_in_sandbox(code: str, config: SandboxConfig, mcp_command: str | None = None) -> dict:
    session = SandboxSession(config, mcp_command=mcp_command)
    try:
        return session.run(code)
    finally:
        session.close()