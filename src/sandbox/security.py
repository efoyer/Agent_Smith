from model import SandboxConfig
from importlib.abc import MetaPathFinder
from pathlib import Path 
import builtins
import socket
import ast
import traceback
import sys
import types


_native_getattr = builtins.getattr
_native_setattr = builtins.setattr
_native_import = builtins.__import__
_SOCKET_TARGETS = [
    "socket",
    "getaddrinfo",
    "create_connection",
    "gethostbyname",
    "gethostbyname_ex",
    "gethostbyaddr",
    "create_server",
    "socketpair",
    "fromfd",
]
_native_socket_attrs = {
    attr: _native_getattr(socket, attr)
    for attr in _SOCKET_TARGETS
    if hasattr(socket, attr)
}

_native_open = builtins.open
_native_socket = socket.socket
_native_getaddrinfo = socket.getaddrinfo

FRAME_PREFIXES = ("f_", "gi_", "tb_", "cr_", "ag_")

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
    "repr",
    "reversed",
    "round",
    "setattr",
    "sorted",
    "sum",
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
    "__subclasses__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__base__",
    "__bases__",
    "__class__",
    "__mro__",
    "__closure__",
    "__func__",
    "__self__"
}


class SafeCallable:
    __slots__ = ["_func"]
    def __init__(self, func):
        object.__setattr__(self, "_func", func)

    def __getattribute__(self, name):
        if name == "__call__":
            return object.__getattribute__(self, name)
        raise SecurityError(f"Access to internal attribute '{name}' on SafeCallable is strictly forbidden.")

    def __call__(self, *args, **kwds):
        func = object.__getattribute__(self, "_func")
        return func(*args, **kwds)


class SecurityError(Exception):
    pass


class SecurityVisitor(ast.NodeVisitor):
    """AST Node Visitor that inspects code structure for dangerous attribute access."""
    def visit_Attribute(self, node):
        """Visits attribute access nodes and blocks access to blacklisted dunder attributes.

        Args:
            node (ast.Attribute): The AST node representing an attribute access
                (e.g., `obj.__class__`).

        Raises:
            SecurityError: If the accessed attribute is present in `BLACKLIST`.
        """
        attr_name = node.attr
        if attr_name.startswith("_") or attr_name.startswith(FRAME_PREFIXES):
            raise SecurityError(f"Access to forbidden attribute '{attr_name}' is blocked.")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            val = str.__str__(node.value)
            if val.startswith("_") or val.startswith(FRAME_PREFIXES):
                raise SecurityError(f"Access to forbidden attribute '{val}' is blocked.")
            if "{" in val and "}" in val and ("." in val or "_" in val):
                raise SecurityError(f"Format string pattern in '{val}' is blocked.")
        self.generic_visit(node)

def is_import_allowed(fullname: str, authorized_imports: list[str]):
    if fullname in authorized_imports:
        return True
    for auth in authorized_imports:
        if auth.endswith(".*"):
            parent = auth[:-2]
            if fullname == parent or fullname.startswith(parent + "."):
                return True
    return False


class ValidImport(MetaPathFinder):
    """Meta path finder that intercepts module imports to enforce an import allowlist."""
    def __init__(self, config: SandboxConfig):
        """Initializes the import finder with the provided sandbox configuration.

        Args:
            config (SandboxConfig): Sandbox configuration containing `authorized_imports`.
        """
        self.config = config

    def find_spec(self, fullname, path, target=None):
        """Checks whether a module import request is allowed by the sandbox policy.

        Args:
            fullname (str): Fully qualified name of the module being imported.
            path (Any, optional): Path entries for module search. Defaults to None.
            target (Any, optional): Target module object. Defaults to None.

        Returns:
            ModuleSpec | None: Returns `None` to pass import resolution to default finders
            if authorized.

        Raises:
            ImportError: If the requested module is not present in `authorized_imports`.
        """
        if not is_import_allowed(fullname, self.config.authorized_imports):
            raise ImportError(
                f"Importing the '{fullname}' module is prohibited by the sandbox security policy. "
                f"Authorized module: {', '.join(self.config.authorized_imports)}"
            )
        return None


def _validate_path(filepath, config: SandboxConfig):
    """Validates that a file path falls within allowed sandbox directories.

    Args:
        filepath (str | Path): Path to validate.
        config (SandboxConfig): Sandbox configuration containing `allowed_directories`.

    Returns:
        Path: Resolved absolute path if valid.

    Raises:
        PermissionError: If the resolved path is outside all allowed directories.
    """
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

def secure_module(config: SandboxConfig):
    """Négative les modules non autorisés dans sys.modules tout en préservant le runtime Python et l'infrastructure MCP."""
    protected_core = {
        # Moteur interne Python et système
        "sys",
        "builtins",
        "_thread",
        "signal",
        "_signal",
        "exceptions",
        "threading",
        "time",
        "io",
        "typing",
        "types",
        "importlib",
        "errno",
        "posix",
        "nt",
        "_abc",
        "_stat",
        "_io",
        "_locale",
        "_codecs",
        "_weakref",
        "_weakrefset",
        # Boucle asynchrone et infrastructure MCP
        "asyncio",
        "_asyncio",
        "contextvars",
        "_contextvars",
        "concurrent",
        "queue",
        "select",
        "mcp",
        "anyio",
        "sniffio",
        "pydantic",
        "pydantic_core",
        "typing_extensions",
        "json",
        "shlex",
        "dataclasses",
        "socket",
        "_socket",
        "_ssl",
        "jsonschema",
        "jsonschema_specifications",
        "referencing",
        "rpds",
        "attr",
        "attrs",
    }

    for module_name in list(sys.modules.keys()):
        root_package = module_name.split(".")[0]
        if root_package in protected_core:
            continue

        if not is_import_allowed(module_name, config.authorized_imports):
            sys.modules[module_name] = None


def _make_safe_open():
    native_open = builtins.open
    def get_safe_open(config: SandboxConfig):
        """Creates a sandboxed replacement for the built-in `open` function.

        Args:
            config (SandboxConfig): Sandbox configuration for path validation.

        Returns:
            Callable[..., Any]: A restricted `open` function that enforces path restrictions.
        """
        validate_path = _validate_path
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
            return native_open(file=abs_path,
                               mode=mode,
                               buffering=buffering,
                               encoding=encoding,
                               errors=errors,
                               newline=newline,
                               closefd=closefd,
                               opener=opener)
        clean_globals = {
            "__name__": 'open',
            "__doc__": "Sandboxed open function."
        }
        isolated_safe_open = types.FunctionType(
            safe_open.__code__,
            clean_globals,
            name="open",
            argdefs=safe_open.__defaults__,
            closure=safe_open.__closure__
        )

        return isolated_safe_open
    return get_safe_open


get_safe_open = _make_safe_open()


def _block_network(*args, **kwargs):
    """Helper callback that unconditionally raises a `PermissionError` on network calls."""
    raise PermissionError("Network access is disabled in the sandbox policy.")


def disable_network():
    """Monkey-patches `socket.socket` and `socket.getaddrinfo` to block all outgoing network connections."""
    for attr in _SOCKET_TARGETS:
        if hasattr(socket, attr):
            _native_setattr(socket, attr, _block_network)


def restore_network():
    """Restores original native socket implementations."""
    for attr, orig_func in _native_socket_attrs.items():
        _native_setattr(socket, attr, orig_func)


def _safe_getattr(object, name, *args):
    if name in BLACKLIST:
        raise SecurityError(f"Access to attribute '{name}' is forbidden via getattr.")
    return _native_getattr(object, name, *args)


def _safe_setattr(object, name, *args):
    if name in BLACKLIST:
        raise SecurityError(f"Access to attribute '{name}' is forbidden via setattr.")
    return _native_setattr(object, name, *args)


def get_safe_import(config: SandboxConfig):
    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        if not is_import_allowed(name, config.authorized_imports):
            allowed_str = ", ".join(config.authorized_imports)
            raise ImportError(
                f"Importing the '{name}' module is prohibited by the sandbox security policy. "
                f"Authorized module: {allowed_str}"
            )
        mod = _native_import(name, globals, locals, fromlist, level)

        if name == "operator":
            orig_attrgetter = mod.attrgetter

            def safe_attrgetter(*items):
                for item in items:
                    if any(forbidden in str(item) for forbidden in BLACKLIST):
                        raise SecurityError(f"Access to attribute '{item}' via operator.attrgetter is forbidden.")
                return orig_attrgetter(*items)
            mod.attrgetter = safe_attrgetter
        return mod
    return safe_import


def get_sandbox_builtins(config: SandboxConfig):
    """Constructs a restricted `__builtins__` dictionary containing only whitelisted functions.

    Args:
        config (SandboxConfig): Sandbox configuration used to generate the restricted `open` wrapper.

    Returns:
        dict[str, Any]: A safe built-in namespace dictionary.
    """
    safe_builtins = {}
    for key in WHITELIST:
        if key in builtins.__dict__:
            safe_builtins[key] = builtins.__dict__[key]

    safe_builtins["open"] = get_safe_open(config)
    safe_builtins["getattr"] = _safe_getattr
    safe_builtins["setattr"] = _safe_setattr
    safe_builtins["__import__"] = get_safe_import(config)

    return safe_builtins


def check_code_safety(code: str):
    """Performs static code safety checks using AST parsing and visitor validation.

    Args:
        code (str): Python source code string to analyze.

    Returns:
        dict[str, Any]: Dictionary containing execution status (`success`),
        and error trace or validation output.
    """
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