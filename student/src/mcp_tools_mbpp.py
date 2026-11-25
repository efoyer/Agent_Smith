import json
from mcp.server.fastmcp import FastMCP
import subprocess
import tempfile
from pathlib import Path
import argparse
import sys

mcp = FastMCP("MBPP Tools")


@mcp.resource("docs://usage", mime_type="text/plain")
def usage() -> str:
    """Describe the MBPP tools and their execution behavior."""
    return (
        "MBPP tools\n"
        "run_tests(code: str, test_list: list[str]) -> str: execute Python "
        "source followed by the supplied test assertions in a temporary file. "
        "Include any imports needed by the solution and tests in code. "
        "Returns a JSON string with success (boolean) and output (stdout and "
        "stderr). The subprocess timeout is 10 seconds.\n"
        "A passing result only covers the supplied tests.\n"
    )


@mcp.prompt()
def solve_mbpp(problem: str) -> str:
    """Prepare a Python problem-solving workflow for an MBPP task.

    Args:
        problem: Task statement, including the required function signature.
    """
    return (
        "Solve the following Python programming problem. Read docs://usage "
        "for tool instructions. Preserve the required function signature, "
        "include necessary imports, and use run_tests(code, test_list) with "
        "the supplied assertions to check candidate solutions. Inspect the "
        "returned success and output fields, and revise the solution when "
        "tests fail. Only report tests as passing when confirmed by the tool.\n\n"
        f"Problem:\n{problem}"
    )


@mcp.tool()
def run_tests(code: str, test_list: list[str]) -> str:
    """Execute Python code with a list of tests and return the results.

    Args:
        code: Python source code to test.
        test_list: List of Python tests to execute.

    Returns:
        JSON string containing the success status and execution output.
    """
    test_line = "\n".join(test_list)
    full_code = f"{code}\n\n{test_line}"
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            file_temp = Path(tmp_dir) / "mcp_file_temp.py"
            file_temp.write_text(full_code, encoding="utf-8")
            result = subprocess.run([sys.executable, str(file_temp)],
                                    capture_output=True,
                                    text=True,
                                    timeout=10)
            success = (result.returncode == 0)
            output = result.stdout + "\n" + result.stderr
        return json.dumps({
            "success": success,
            "output": output
        })
    except subprocess.TimeoutExpired:
        return json.dumps({
            "success": False,
            "output": "Error: Tests exceeded the 10-second timeout"
        })
    except Exception as e:
        return json.dumps({
            "success": False,
            "output": f"Error execution: {e}"
        })


def main():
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


if __name__ == "__main__":
    main()
