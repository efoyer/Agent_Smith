from ..model import SandboxConfig
from importlib.abc import MetaPathFinder
from pathlib import Path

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

def validate_path(filepath_str: str, config: SandboxConfig):
    abs_path = Path(filepath_str).resolve()
    for d in config.allowed_directories:
        if abs_path.is_relative_to(Path(d).resolve()):
            return abs_path
    allowed_str = ", ".join(config.allowed_directories)
    raise PermissionError(f"Access denied for path '{abs_path}'. "
                          f"It is outside the allowed sandbox directories: [{allowed_str}].")