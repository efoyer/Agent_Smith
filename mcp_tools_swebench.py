import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
import subprocess


mcp = FastMCP("swebench-tools")


def _resolve_path(filepath: str) -> Path:
    testbed_path = Path(
        os.environ["TESTBED_PATH"]
    ).resolve(strict=True)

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
        return "not file found !"
    return "\n".join(lst)


@mcp.tool()
def search_function_or_class_definition_in_code(name: str) -> str:
    """Find the definition of a function or a class."""
    if not name:
        return "not name"
    path = _resolve_path(".")
    lst = []
    for x in path.rglob("*.py"):
        if not x.is_file():
            continue
        try:
            lines = x.read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line in enumerate(lines, start=1):
                if f"def {name}(" in line or f"class {name}" in line:
                    abs_path = x.resolve()
                    lst.append(f"{abs_path}:{i} {line.strip()}")
        except Exception:
            continue
    if not lst:
        return "not file found !"
    return "\n".join(lst)


@mcp.tool()
def find_references(name: str, filepath: str, line: int) -> str:
    """Find all usages of a symbol (function or class)."""
    if not name:
        return "not name"
    if not filepath:
        return "not filepath"
    if not line:
        return "not line define"
    path = _resolve_path(".")
    lst = []
    for x in path.rglob("*.py"):
        if not x.is_file():
            continue
        try:
            split_line_text = x.read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line_t in enumerate(split_line_text, start=1):
                if x.resolve() == _resolve_path(filepath) and i == line:
                    continue
                else:
                    if name in line_t:
                        abs_path = x.resolve()
                        lst.append(f"{abs_path}:{i} {line_t.strip()}")
        except Exception:
            continue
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
    """Execute the evaluation script."""
    path = _resolve_path(".")
    command = "pytest"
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
        if not stdout:
            return "No changes made yet"
        else:
            return stdout
    except Exception as e:
        return f"Error executing command: {e}"


if __name__ == "__main__":
    mcp.run(transport="stdio")
