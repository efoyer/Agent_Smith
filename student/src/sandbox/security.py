"""Worker Python policy: AST, attribute, import, and file checks.

These checks limit errors and known bypasses. CPython is not a hostile-code
sandbox; see GUIDE.md for the trust boundary. No global modifications are made
in the agent process.
"""

import ast
import builtins
import importlib
import os
import socket
import stat
import string
import sys
import types
from pathlib import Path

from model import SandboxConfig

MAX_CODE_CHARS = 128_000
FRAME_PREFIXES = ("f_", "gi_", "tb_", "cr_", "ag_")

UNSAFE_MODULES = {
    "builtins", "ctypes", "importlib", "inspect", "marshal", "multiprocessing",
    "os", "pickle", "posix", "resource", "runpy", "signal", "subprocess",
    "threading", "timeit", "types", "gc", "_thread", "_socket",
}
WHITELIST = set("""
abs all any ascii bin bool bytearray bytes callable chr complex dict divmod
 enumerate filter float format frozenset hash hex id int isinstance issubclass
iter len list map max min next oct ord pow print range repr reversed round set
slice sorted str sum tuple zip __build_class__
ArithmeticError AssertionError AttributeError BaseException BufferError EOFError
Exception FileNotFoundError ImportError IndexError KeyError KeyboardInterrupt
LookupError MemoryError NameError NotImplementedError OSError OverflowError
PermissionError RecursionError RuntimeError StopIteration SyntaxError SystemExit
TimeoutError TypeError UnboundLocalError ValueError ZeroDivisionError
""".split())


class SecurityError(Exception):
    """The requested code exceeds the sandbox policy."""


def validate_config(config: SandboxConfig | dict) -> SandboxConfig:
    """Validate configuration at the sandbox boundary without changing its model.

    Revalidating instances also protects against model_copy(update=...) and later
    assignments, which are not validated by the provided model.
    """
    data = config.model_dump() if isinstance(config, SandboxConfig) else config
    if not isinstance(data, dict):
        raise ValueError("Sandbox configuration must be a JSON object or SandboxConfig.")
    unknown = data.keys() - SandboxConfig.model_fields.keys()
    if unknown:
        raise ValueError(f"Unknown sandbox configuration fields: {', '.join(map(str, unknown))}")
    validated = SandboxConfig.model_validate(data, strict=True)
    for name in ("max_execution_time_seconds", "max_memory_mb"):
        if getattr(validated, name) <= 0:
            raise ValueError(f"{name} must be a strictly positive integer.")
    return validated


def check_attribute(name):
    # On force le str pour eviter une sous-classe qui falsifie startswith/eq
    if type(name) is not str:
        raise SecurityError("Attribute names must be plain strings.")
    if name.startswith("_") or name.startswith(FRAME_PREFIXES):
        raise SecurityError(f"Access to forbidden attribute '{name}' is blocked.")
    # str.format utilise son propre getattr et echappe au wrapper cidessous
    if name in {"format", "format_map"}:
        raise SecurityError("Use f-strings instead of str.format/format_map.")


class SecurityVisitor(ast.NodeVisitor):
    """Reject introspection, including directly accessible special names."""

    def visit_Attribute(self, node):
        check_attribute(node.attr)
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id.startswith("_") and node.id not in {"__name__", "_"} :
            raise SecurityError(f"Name '{node.id}' is forbidden.")


def check_code_safety(code: str) -> dict:
    if not isinstance(code, str) or len(code) > MAX_CODE_CHARS:
        return {"success": False, "output": "", "error": "Code must be a string of at most 128000 characters."}
    try:
        SecurityVisitor().visit(ast.parse(code, filename="<sandbox>"))
    except (SyntaxError, ValueError, RecursionError, SecurityError) as e:
        return {"success": False, "output": "", "error": f"{type(e).__name__}: {e}"}
    return {"success": True, "output": "", "error": None}


def is_import_allowed(fullname: str, authorized_imports: list[str]) -> bool:
    return any(
        fullname == rule or
        (rule.endswith(".*") and (fullname == rule[:-2] or fullname.startswith(rule[:-1])))
        for rule in authorized_imports
    )


class SafeCallable:
    """Hide runtime references captured by Python wrappers."""

    __slots__ = ("_func",)

    def __init__(self, func):
        object.__setattr__(self, "_func", func)

    def __getattribute__(self, name):
        raise SecurityError(f"Access to wrapper attribute '{name}' is forbidden.")

    def __call__(self, *args, **kwargs):
        return object.__getattribute__(self, "_func")(*args, **kwargs)


def _safe_getattr(obj, name, *default):
    check_attribute(name)
    return getattr(obj, name, *default)


def _safe_setattr(obj, name, value):
    check_attribute(name)
    return setattr(obj, name, value)


def _safe_delattr(obj, name):
    check_attribute(name)
    return delattr(obj, name)


def _safe_hasattr(obj, name):
    check_attribute(name)
    return hasattr(obj, name)


class SafeFormatter(string.Formatter):
    """Apply the same validation to the formatting engine provided by string.Formatter."""

    def get_field(self, field_name, args, kwargs):
        formatter_field_name_split = importlib.import_module(
            "_string"
        ).formatter_field_name_split
        _, rest = formatter_field_name_split(field_name)
        for is_attr, key in rest:
            if is_attr:
                check_attribute(key)
        return super().get_field(field_name, args, kwargs)


def _trusted_import(name, policy):
    """Loading an authorized library remains a trusted operation."""
    was_active = policy.active
    policy.active = False
    try:
        return importlib.import_module(name)
    finally:
        policy.active = was_active

# La class est une protection qui joue le role d'un filtre qu'on ajoute a chaque module importe
# Permet de controler les attributs accessibles et de bloquer les modules interdits
class ModuleView:
    """Hide private attributes and nested unauthorized modules."""

    __slots__ = ("_module", "_config", "_policy")

    def __init__(self, module, config, policy):
        object.__setattr__(self, "_module", module)
        object.__setattr__(self, "_config", config)
        object.__setattr__(self, "_policy", policy)

    def __getattribute__(self, name):
        check_attribute(name)
        module = object.__getattribute__(self, "_module")
        config = object.__getattribute__(self, "_config")
        policy = object.__getattribute__(self, "_policy")
        if module.__name__ == "sys" and name not in {
            "version", "version_info", "maxsize", "platform", "exit",
            "getsizeof", "float_info", "int_info", "byteorder",
        }:
            raise SecurityError(f"sys.{name} is forbidden.")
        # update_wrapper peut copier __globals__ vers un objet controle par
        # l'appelant en utilisant le getattr natif de functools.
        if module.__name__ == "functools" and name in {"update_wrapper", "wraps"}:
            raise SecurityError(f"functools.{name} exposes unrestricted introspection.")
        if module.__name__ == "operator" and name in {"attrgetter", "methodcaller"}:
            original = getattr(module, name)

            def checked(*items, **kwargs):
                for item in (items if name == "attrgetter" else items[:1]):
                    if type(item) is not str:
                        raise SecurityError("Attribute paths must be plain strings.")
                    for part in item.split("."):
                        check_attribute(part)
                return original(*items, **kwargs)

            return SafeCallable(checked)
        if module.__name__ == "string" and name == "Formatter":
            return SafeFormatter
        try:
            value = getattr(module, name)
        except AttributeError:
            fullname = module.__name__ + "." + name
            if not _module_allowed(fullname, config):
                raise
            value = _trusted_import(fullname, policy)
        if isinstance(value, types.ModuleType):
            if not _module_allowed(value.__name__, config):
                raise ImportError(f"Importing '{value.__name__}' is prohibited.")
            return ModuleView(value, config, policy)
        if not _module_allowed(module.__name__, config):
            raise ImportError(f"Importing '{module.__name__}' is prohibited.")
        return value

    def __setattr__(self, name, value):
        raise SecurityError("Imported module views are read-only.")


def _module_allowed(name, config):
    root = name.split(".")[0]
    return root not in UNSAFE_MODULES and not root.startswith("_") and is_import_allowed(name, config.authorized_imports)


def prepare_imports(config):
    """Load trusted modules before closing off worker access.

        The developer chooses the allowlist, never the LLM code. A module's internal
        dependencies are loaded normally.
        """
    for rule in config.authorized_imports:
        name = rule.removesuffix(".*")
        if _module_allowed(name, config):
            importlib.import_module(name)
    # Sous-module courant de collections, necessaire meme avec un import strict.
    importlib.import_module("collections.abc")


def get_safe_import(config, policy):
    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level or not _module_allowed(name, config):
            raise ImportError(f"Importing '{name}' is prohibited by the sandbox policy.")
        for item in fromlist or ():
            check_attribute(item)
            if item == "*":
                raise ImportError("Star imports are forbidden; import explicit names.")
            full = name + "." + item
            if full in sys.modules and not _module_allowed(full, config):
                raise ImportError(f"Importing '{full}' is prohibited.")
        _trusted_import(name, policy)
        module = sys.modules[name if fromlist else name.split(".")[0]]
        return ModuleView(module, config, policy)
    return SafeCallable(safe_import)

# Class qui limite les fichiers accessibles et evite les moyens de contourner les restrictions
class FilePolicy:
    """Fix roots at startup; open() does not follow symlinks while opening files."""

    def __init__(self, config):
        self.roots = tuple(Path(d).resolve() for d in config.allowed_directories)
        self.opening = False
        self.active = False
        self.entry_code = None

    def validate(self, path):
        if not isinstance(path, (str, bytes, os.PathLike)):
            raise PermissionError("File descriptors are forbidden.")
        resolved = Path(os.fsdecode(path)).resolve()
        if not any(resolved.is_relative_to(root) for root in self.roots):
            raise PermissionError(f"Access denied for path '{resolved}'.")
        return resolved

    def open(self, file, mode="r", buffering=-1, encoding=None, errors=None,
             newline=None, closefd=True, opener=None):
        if opener is not None or closefd is not True:
            raise PermissionError("Custom openers and closefd=False are forbidden.")
        path = self.validate(file)
        # Le controle puis builtins.open(path) laisserait une course aux symlinks
        # Chaque composant est ouvert relativement au fd du parent, sans symlink
        def nofollow_opener(_path, flags):
            directory_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
            try:
                for part in path.parts[1:-1]:
                    next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                      dir_fd=directory_fd)
                    os.close(directory_fd)
                    directory_fd = next_fd
                fd = os.open(path.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK,
                             0o600, dir_fd=directory_fd)
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    os.close(fd)
                    raise PermissionError("Only regular files may be opened.")
                return fd
            finally:
                os.close(directory_fd)
        self.opening = True
        try:
            return builtins.open(path, mode, buffering, encoding, errors, newline,
                                 opener=nofollow_opener)
        finally:
            self.opening = False

    def audit(self, event, args):
        """Provide extra protection for io.open/pathlib and indirect APIs."""
        if not self.active:
            return
        if event == "open" and not self.opening:
            raise PermissionError("Use sandbox open() to access regular files safely.")
        elif event.startswith(("socket.", "subprocess.", "ctypes.", "winreg.")):
            raise PermissionError("Network and process access is disabled in the sandbox.")
        elif event in {"compile", "exec"}:
            if event != "exec" or args[0] is not self.entry_code:
                raise SecurityError("Dynamic code execution is forbidden.")
        elif event in {"sys._getframe", "sys._current_frames", "sys.settrace",
                       "sys.setprofile", "sys.addaudithook", "code.__new__",
                       "function.__new__"}:
            raise SecurityError(f"Runtime introspection '{event}' is forbidden.")
        elif event.startswith("os."):
            raise PermissionError(f"System operation '{event}' is forbidden.")


def disable_network():
    """Add a layer alongside the audit hook, applied only to the worker."""
    def blocked(*args, **kwargs):
        raise PermissionError("Network access is disabled in the sandbox.")
    for name in ("socket", "socketpair", "fromfd", "getaddrinfo", "gethostbyname",
                 "gethostbyname_ex", "gethostbyaddr", "create_connection", "create_server"):
        if hasattr(socket, name):
            setattr(socket, name, blocked)


def get_sandbox_builtins(config, policy=None):
    policy = policy or FilePolicy(config)
    result = {name: getattr(builtins, name) for name in WHITELIST}
    result.update({
        "open": SafeCallable(policy.open),
        "getattr": SafeCallable(_safe_getattr),
        "setattr": SafeCallable(_safe_setattr),
        "delattr": SafeCallable(_safe_delattr),
        "hasattr": SafeCallable(_safe_hasattr),
        "__import__": get_safe_import(config, policy),
    })
    return result
