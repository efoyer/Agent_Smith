import argparse
import ast
from collections.abc import Iterator
import os
from pathlib import Path
import subprocess
import sys
import tokenize

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("swebench-tools")


@mcp.resource("docs://usage", mime_type="text/plain")
def usage() -> str:
    """Describe the SWE-bench tools, repository paths, and current limitations."""
    return (
        "SWE-bench tools\n"
        "Paths are resolved relative to TESTBED_PATH; /testbed paths map to "
        "that repository. Explicit paths outside it are rejected.\n"
        "read_file(filepath, start_line=None, end_line=None): read numbered "
        "lines; line numbers start at 1 and both bounds are inclusive.\n"
        "edit_file(filepath, old_str, new_str): replace the first exact "
        "occurrence of a nonempty old_str in an existing file. Python files "
        "are checked for syntax errors and with Flake8 (10-second timeout). "
        "Diagnostics are returned; edits remain saved even when checks fail.\n"
        "list_files(directory, pattern): recursively list matching files.\n"
        "search_code(pattern, file_pattern='*'): search for literal text.\n"
        "search_function_or_class_definition_in_code(name): find Python "
        "function and class definitions with that exact name using syntax "
        "analysis.\n"
        "find_references(name, filepath, line): find Python name and "
        "attribute reads with that exact name, excluding the specified "
        "definition line. Comments and literal strings are ignored; scopes "
        "and import aliases are not resolved. Both symbol searches skip "
        "unreadable files and files with invalid Python syntax.\n"
        "run_command(command, workdir): execute a shell command and return "
        "its exit code, stdout, and stderr. The working directory does not "
        "restrict the command's filesystem access.\n"
        "run_tests(): run /tmp/agent-smith-eval.sh when present, or fall back "
        "to pytest in the repository root.\n"
        "get_patch(): return git -c core.fileMode=false diff; untracked files "
        "and staged changes are not included.\n"
    )


@mcp.prompt()
def investigate(problem: str) -> str:
    """Prepare a repository investigation and repair workflow.

    Args:
        problem: Issue description or requested change to investigate.
    """
    return (
        "Investigate and resolve the following repository issue. Read "
        "docs://usage for tool instructions and limitations. Locate relevant "
        "files and symbols, read the surrounding code, and make focused "
        "edits. Check the resulting syntax and run relevant tests with "
        "run_tests() (or run_command for custom test commands). Inspect actual "
        "exit codes and outputs before reporting success. Review get_patch() "
        "before submitting the patch.\n\n"
        f"Issue:\n{problem}"
    )


def _resolve_path(filepath: str) -> Path:
    testbed_path = Path(
        os.environ.get("TESTBED_PATH", ".")
    ).resolve(strict=False)

    path = Path(filepath)

    if path == Path("/testbed") or path.is_relative_to("/testbed"):
        relative_path = path.relative_to("/testbed")
        resolved_path = testbed_path / relative_path
    elif path.is_absolute():
        resolved_path = path
    else:
        resolved_path = testbed_path / path

    resolved_path = resolved_path.resolve()

    if not resolved_path.is_relative_to(testbed_path):
        raise ValueError(
            f"Access denied: {filepath} is outside TESTBED_PATH"
        )

    return resolved_path


@mcp.tool()
def read_file(filepath: str, start_line: int | None = None, end_line: int | None = None) -> str:
    """Read the content of a file with line numbers (cat -n format).

    Args:
        filepath: Path to the target file.
        start_line: 1-indexed start line number (inclusive, optional).
        end_line: 1-indexed end line number (inclusive, optional).
    """
    path = _resolve_path(filepath)
    if start_line is not None and end_line is not None and start_line > end_line:
        return "Error: start_line cannot be greater than end_line"
    if not path.exists() or not path.is_file():
        return "not found file"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        if end_line is None:
            end_line = len(lines)
        if end_line > len(lines):
            return "end_line is greater than len of file !"
    except Exception as e:
        return f"Error: {e}"
    total_lines = len(lines)
    if total_lines == 0:
        return ""
    start_idx = (start_line - 1) if start_line is not None else 0
    end_idx = end_line if end_line is not None else total_lines
    start_idx = max(0, min(start_idx, total_lines))
    end_idx = max(start_idx, min(end_idx, total_lines))
    formatted_lines = [f"{i + 1}: {lines[i]}" for i in range(start_idx, end_idx)]
    return "\n".join(formatted_lines)


def _lint_check(filepath: str) -> str | None:
    """Return Flake8 diagnostics or None when the check passes silently."""
    try:
        res = subprocess.run(
            [sys.executable, "-m", "flake8", filepath], capture_output=True, text=True, timeout=10
        )
    except FileNotFoundError:
        return "Flake8 check could not run: executable 'flake8' was not found."
    except subprocess.TimeoutExpired:
        return "Flake8 check timed out after 10 seconds; lint validation is incomplete."
    except OSError as exc:
        return f"Flake8 check could not run: {exc}"

    diag = []
    if res.stdout.strip():
        diag.append(f"stdout:\n{res.stdout.strip()}")
    if res.stderr.strip():
        diag.append(f"stderr:\n{res.stderr.strip()}")
    if res.returncode != 0:
        detail = "\n".join(diag) or "No diagnostic output was produced."
        return f"Flake8 check did not pass (exit code {res.returncode}):\n{detail}"
    if diag:
        return "Flake8 completed (exit code 0) with diagnostic:\n" + "\n".join(diag)
    return None


@mcp.tool()
def edit_file(filepath: str, old_str: str, new_str: str) -> str:
    """Replace an exact string in a file with a new string.

    Args:
        filepath: Path to the file to edit.
        old_str: Exact string snippet to replace.
        new_str: Replacement string snippet.
    """
    path = _resolve_path(filepath)
    if not path.exists() or not path.is_file():
        return "file not found"
    if old_str == "":
        return "Error: old_str cannot be empty"
    try:
        text = path.read_text(encoding="utf-8")
        count = text.count(old_str)
        if count == 0:
            return "Error: old_str not found in file"
    except Exception as e:
        return f"{e}"
    if old_str not in text:
        return "the string not in file"
    update_str = text.replace(old_str, new_str, 1)
    path.write_text(update_str, encoding="utf-8")
    if str(path).endswith(".py"):
        try:
            f = path.read_text(encoding="utf-8")
            compile(f, filename=str(path), mode="exec")
        except SyntaxError as e:
            return f"File '{filepath}' has been modified but contains errors at {e.lineno}: {e.msg}"
        lint_diag = _lint_check(str(path))
        if lint_diag:
            return f"File '{filepath}' has been modified.\n{lint_diag}"
    return f"File '{filepath}' updated successfully."


@mcp.tool()
def list_files(directory: str, pattern: str) -> str:
    """List files in a directory matching a given pattern."""
    path = _resolve_path(directory)
    if not path.exists() or not path.is_dir():
        return "directory not found"
    files_lst = []
    for i in path.rglob(pattern):
        if i.is_file():
            files_lst.append(str(i.relative_to(path)))
    if not files_lst:
        return f"No files matching pattern '{pattern}' found."
    return "\n".join(files_lst)


@mcp.tool()
def search_code(pattern: str, file_pattern: str = "*") -> str:
    """Perform a grep-like search in the codebase."""
    if not pattern:
        return "not pattern"
    path = _resolve_path(".")
    lst = []
    for x in path.rglob(file_pattern):
        if not x.is_file():
            continue
        try:
            split_line_file = x.read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line in enumerate(split_line_file, start=1):
                if pattern in line:
                    abs_path = x.resolve()
                    lst.append(f"{abs_path}:{i} {line.strip()}")
        except Exception:
            continue
    if not lst:
        return "file not found !"
    return "\n".join(lst)


def _iter_python_sources() -> Iterator[tuple[Path, list[str], ast.Module]]:
    """Yield source lines and syntax trees for readable, valid Python files."""
    for path in _resolve_path(".").rglob("*.py"):
        if not path.is_file():
            continue
        try:
            resolved_path = _resolve_path(str(path))
            with tokenize.open(resolved_path) as source_file:
                source = source_file.read()
            tree = ast.parse(source, filename=str(resolved_path))
        except (OSError, SyntaxError, UnicodeError, ValueError):
            continue
        yield resolved_path, source.splitlines(), tree


@mcp.tool()
def search_function_or_class_definition_in_code(name: str) -> str:
    """Find Python function and class definitions with an exact name."""
    if not name:
        return "not name"
    definition_types = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    lst = []
    for path, lines, tree in _iter_python_sources():
        matching_lines = {
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, definition_types)
            and node.name == name
        }
        for line in sorted(matching_lines):
            lst.append(f"{path}:{line} {lines[line - 1].strip()}")
    if not lst:
        return "not file found !"
    return "\n".join(lst)


@mcp.tool()
def find_references(name: str, filepath: str, line: int) -> str:
    """Find exact name/attribute reads, without resolving scopes or imports."""
    if not name:
        return "not name"
    if not filepath:
        return "not filepath"
    if not line:
        return "not line define"
    definition_path = _resolve_path(filepath)
    lst = []
    for path, lines, tree in _iter_python_sources():
        matching_lines = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == name:
                reference_line = node.lineno
            elif isinstance(node, ast.Attribute) and node.attr == name:
                reference_line = node.end_lineno or node.lineno
            else:
                continue
            if isinstance(node.ctx, ast.Load):
                matching_lines.add(reference_line)
        for reference_line in sorted(matching_lines):
            if path == definition_path and reference_line == line:
                continue
            lst.append(
                f"{path}:{reference_line} {lines[reference_line - 1].strip()}"
            )
    if not lst:
        return "not file found !"
    return "\n".join(lst)


@mcp.tool()
def run_command(command: str, workdir: str) -> str:
    """Execute a shell command in the specified working directory."""
    path = _resolve_path(workdir)
    try:
        run = subprocess.run(args=command,
                             shell=True,
                             cwd=path,
                             capture_output=True,
                             text=True)
    except Exception as e:
        return f"Error executing command: {e}"
    return f"Exit code: {run.returncode}\nStdout: {run.stdout}\nStderr: {run.stderr}"


@mcp.tool()
def run_tests() -> str:
    """Execute the task evaluation script (/tmp/agent-smith-eval.sh) or pytest."""
    path = _resolve_path(".")
    eval_script = Path("/tmp/agent-smith-eval.sh")
    command = "bash /tmp/agent-smith-eval.sh" if eval_script.is_file() else "pytest"
    try:
        run = subprocess.run(args=command,
                             shell=True,
                             cwd=path,
                             capture_output=True,
                             text=True)
        return f"Exit code: {run.returncode}\nStdout: {run.stdout}\nStderr: {run.stderr}"
    except Exception as e:
        return f"Error executing command: {e}"


@mcp.tool()
def get_patch() -> str:
    """Retrieve the unified git diff of all changes made to the repository."""
    path = _resolve_path(".")
    command = "git -c core.fileMode=false diff"
    try:
        run = subprocess.run(args=command,
                             shell=True,
                             cwd=path,
                             capture_output=True,
                             text=True)
        stdout = run.stdout
        stderr = run.stderr
        returncode = run.returncode
        if returncode != 0:
            return f"Error executing command: {stderr.strip()}"
        if not stdout:
            return "No changes made yet"
        else:
            return stdout
    except Exception as e:
        return f"Error executing command: {e}"



def main():
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument(
            "--transport",
            choices=["stdio", "streamable-http"],
            default="stdio",
        )
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8000)
        args = parser.parse_args()
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport=args.transport)
    except Exception as e:
        raise Exception(e)


if __name__ == "__main__":
    main()
