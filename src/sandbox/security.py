from ..model import SandboxConfig
from importlib.abc import MetaPathFinder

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

        raise ImportError(f"Importing the '{fullname}' module is prohibited by the sandbox security policy.")
