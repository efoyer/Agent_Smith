from model import SandboxConfig
from importlib.abc import MetaPathFinder
from pathlib import Path
from typing import Any  
import builtins
import socket
import ast
import traceback

_native_open = builtins.open
_native_socket = socket.socket
_native_getaddrinfo = socket.getaddrinfo

WHITELIST = {
    # Types de base
    "bool",
    "bytearray",
    "bytes",
    "complex",
    "dict",
    "float",
    "frozenset",
    "int",
    "list",
    "object",
    "range",
    "set",
    "slice",
    "str",
    "tuple",
    # Fonctions utilitaires et d'introspection sures
    "abs",
    "all",
    "any",
    "bin",
    "callable",
    "chr",
    "delattr",
    "divmod",
    "enumerate",
    "filter",
    "format",
    "getattr",
    "hasattr",
    "hash",
    "hex",
    "id",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "map",
    "max",
    "min",
    "next",
    "oct",
    "ord",
    "pow",
    "print",
    "property",
    "repr",
    "reversed",
    "round",
    "setattr",
    "sorted",
    "sum",
    "super",
    "zip",
    # Moteur interne Python et constantes
    "__build_class__",
    "__import__",
    "True",
    "False",
    "None",
    # Exceptions courantes
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "BaseException",
    "BufferError",
    "EOFError",
    "Exception",
    "FileNotFoundError",
    "ImportError",
    "IndexError",
    "KeyError",
    "LookupError",
    "MemoryError",
    "NameError",
    "OSError",
    "OverflowError",
    "PermissionError",
    "RecursionError",
    "RuntimeError",
    "StopIteration",
    "SyntaxError",
    "TypeError",
    "UnboundLocalError",
    "ValueError",
    "ZeroDivisionError",
}

BLACKLIST = {
    "__subclass__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__base__",
    "__class__",
    "__mro__"
}


class SecurityError(Exception):
    pass

class SecurityVisitor(ast.NodeVisitor):
    def visit_Attribute(self, node):
        if node.attr in BLACKLIST:
            raise SecurityError(f"{node.attr} is not allowed. List of forbidden attributes: {', '.join(BLACKLIST)}")
        self.generic_visit(node)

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

def _validate_path(filepath, config: SandboxConfig):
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
        abs_path = _validate_path(filepath=file, config=config)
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
    socket.getaddrinfo = _block_network

def restore_network():
    socket.socket = _native_socket
    socket.getaddrinfo = _native_getaddrinfo



def get_sandbox_builtins(config: SandboxConfig):
    safe_builtins = {}
    for key in WHITELIST:
        if key in builtins.__dict__:
            safe_builtins[key] = builtins.__dict__[key]
    safe_builtins["open"] = get_safe_open(config)
    return safe_builtins
    
def check_code_safety(code: str):
    try:
        tree = ast.parse(code)
        sv = SecurityVisitor()
        sv.visit(tree)

    except SyntaxError:
        return ({"success": False, "error": (f"{traceback.format_exc()}")})
    except SecurityError as e:
        return ({"success": False, "error": str(e)})
    else:
        return ({"success": True, "output": "Valid syntax."})