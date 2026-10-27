import json
from mcp.server.fastmcp import FastMCP
import subprocess
import tempfile
from pathlib import Path
import sys

mcp = FastMCP("MBPP Tools")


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
    finally:
        if file_temp.exists():
            file_temp.unlink()


if __name__ == "__main__":
    mcp.run(transport="stdio")
