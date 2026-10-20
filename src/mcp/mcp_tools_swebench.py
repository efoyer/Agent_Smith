import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP


mcp = FastMCP("swebench-tools")


def _resolve_path(filepath: str) -> Path:
    """Resolve file path relative to TESTBED_PATH."""
    testbed_env = os.environ.get("TESTBED_PATH", ".")
    testbed_path = Path(testbed_env).resolve()

    path = Path(filepath)

    if str(filepath).startswith("/testbed/"):
        rel_parts = path.parts[2:]
        return testbed_path.joinpath(*rel_parts)

    if not path.is_absolute():
        return testbed_path / path

    return path


@mcp.tool()
def read_file(filepath: str, start_line: int | None = None, end_line: int | None = None):
    """Read the content of a file with line numbers (cat -n format).

    Args:
        filepath: Path to the target file.
        start_line: 1-indexed start line number (inclusive, optional).
        end_line: 1-indexed end line number (inclusive, optional).
    """
    path = _resolve_path(filepath)
    if not path.exists() or not path.is_file():
        return "not found file"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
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
def edit_file(filepath: str, old_str: str, new_str: str):
    """Replace an exact string in a file with a new string.

    Args:
        filepath: Path to the file to edit.
        old_str: Exact string snippet to replace.
        new_str: Replacement string snippet.
    """
    path = _resolve_path(filepath)
    if not path.exists() or not path.is_file():
        return "file not found"
    try:
        text = path.read_text(encoding="utf-8")
    except Exception as e:
        return e
    if old_str not in text:
        return "the string not in file"
    update_str = text.replace(old_str, new_str, 1)
    path.write_text(update_str, encoding="utf-8")
    return f"File '{filepath}' updated successfully."


if __name__ == "__main__":
    mcp.run(transport="stdio")

