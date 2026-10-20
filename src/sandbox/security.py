from ..model import SandboxConfig
from importlib.abc import MetaPathFinder
from pathlib import Path
import builtins
import socket

_native_open = builtins.open
_native_socket = socket.socket


class ValidImport(MetaPathFinder):
    def __init__(self, config: SandboxConfig):
        self.config = config

    def find_spec(self, fullname, path, target = None):
        parts = fullname.split(".")
        for i in range(1, len(parts) + 1):
            libname = ".".join(parts[:i])
            if (libname in self.config.authorized_imports or
                (f"{libname}.*" in self.config.authorized_imports)):
                return None          
        allowed_str = ", ".join(self.config.authorized_imports)
        raise ImportError(f"Importing the '{fullname}' module is prohibited by the sandbox security policy."
                          f"Authorized module: {allowed_str}")

def validate_path(filepath, config: SandboxConfig):
    if isinstance(filepath, Path):
        abs_path = filepath.resolve()
    else:
        abs_path = Path(filepath).resolve()
    for d in config.allowed_directories:
        if abs_path.is_relative_to(Path(d).resolve()):
            return abs_path
    allowed_str = ", ".join(config.allowed_directories)
    raise PermissionError(f"Access denied for path '{abs_path}'. "
                          f"It is outside the allowed sandbox directories: [{allowed_str}].")

def get_safe_open(config: SandboxConfig):
    def safe_open(
        file,
        mode="r",
        buffering=-1,
        encoding=None,
        errors=None,
        newline=None,
        closefd=True,
        opener=None,
    ):
        abs_path = validate_path(filepath=file, config=config)
        return _native_open(file=abs_path,
                            mode=mode,
                            buffering=buffering,
                            encoding=encoding,
                            errors=errors,
                            newline=newline,
                            closefd=closefd,
                            opener=opener)

    return safe_open


def _block_network(*args, **kwargs):
    raise PermissionError("Network access is disabled in the sandbox policy.")

def disable_network():
    socket.socket = _block_network

def restore_network():
    socket.socket = _native_socket

