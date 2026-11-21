# MCP tools and transports

[Project README](../../README.md) · [Documentation index](../README.md)

## Server entry points

The project implements two FastMCP servers. Their required root entry points delegate to source modules:

| Launcher | Implementation | Resource | Prompt |
| --- | --- | --- | --- |
| [`mcp_tools_mbpp.py`](../../mcp_tools_mbpp.py) | [`src/mcp_tools_mbpp.py`](../../src/mcp_tools_mbpp.py) | `docs://usage` | `solve_mbpp(problem)` |
| [`mcp_tools_swebench.py`](../../mcp_tools_swebench.py) | [`src/mcp_tools_swebench.py`](../../src/mcp_tools_swebench.py) | `docs://usage` | `investigate(problem)` |

The tools can be used independently of the agent loop through any compatible MCP client. Starting a server by itself does not start an LLM or solve a task.

Both launchers accept:

| Option | Default | Values / purpose |
| --- | --- | --- |
| `--transport` | `stdio` | `stdio` or `streamable-http` |
| `--host` | `127.0.0.1` | Bind address for HTTP |
| `--port` | `8000` | HTTP port |

For stdio, let a client launch the process:

```bash
uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_mbpp.py"
```

For local SWE-bench tool development, prepare a repository workspace and set the exact variable read by the server:

```bash
mkdir -p testbed
TESTBED_PATH="$PWD/testbed" uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_swebench.py"
```

Use a real Git repository inside `testbed` when testing patch generation. The example starts a server on the host, so its shell tools operate with the server process's host permissions. Normal SWE-bench agent runs launch that server inside a task container instead.

## MBPP tool

### `run_tests(code: str, test_list: list[str]) -> str`

Concatenates candidate source and test assertions, writes them into a temporary UTF-8 Python file, and executes that file with the server's current Python interpreter. The temporary directory is cleaned up afterward.

Example in a sandbox connected to the MBPP server:

```python
import json
result = json.loads(run_tests(
    code="def square(x):\n    return x * x\n",
    test_list=["assert square(0) == 0", "assert square(5) == 25"],
))
print(result["success"])
print(result["output"])
```

The return value is a JSON **string** with:

```json
{
  "success": true,
  "output": "\n"
}
```

`success` reflects the subprocess exit code. `output` combines stdout and stderr. A test failure returns `success: false` with diagnostics. The subprocess times out after **10 seconds** and returns an explicit timeout message. A passing result covers only the supplied assertions.

Include solution and test imports inside `code`. The tool does not receive the task's `test_imports` field separately. This subprocess is outside the restricted worker; see the [sandbox trust boundaries](../sandbox/README.md#security-boundaries-and-limitations).

## SWE-bench repository paths

The server resolves its repository root from `TESTBED_PATH`, falling back to `.` if it is unset. Relative paths are resolved under that root. `/testbed/...` paths map to the configured root, which lets the same tool calls work in a task container or a local test fixture.

File helper paths are resolved before checking containment. Paths outside the repository are rejected. For consistent independent testing, always set `TESTBED_PATH` explicitly.

### `read_file(filepath, start_line=None, end_line=None) -> str`

Read UTF-8 text with **one-based, inclusive** line bounds. The returned format is:

```text
1: def square(x):
2:     return x * x
```

Omitting the bounds reads the whole file. A start after the end, an end beyond the file length, an inaccessible file, or a missing file produces a diagnostic rather than source text.

```python
print(read_file(filepath="/testbed/example.py", start_line=1, end_line=2))
```

### `edit_file(filepath, old_str, new_str) -> str`

Replace the **first** exact occurrence of nonempty `old_str` in an existing file. The operation does not create a new file and does not replace every occurrence.

```python
print(edit_file(
    filepath="example.py",
    old_str="return x + x",
    new_str="return x * x",
))
```

For `.py` files, the server compiles the edited source for syntax checking and then runs Flake8 using its current interpreter. Flake8 has a 10-second timeout. Returned text distinguishes a clean update from syntax errors or lint diagnostics.

**The edit remains written when a check fails.** Read the diagnostic and fix the file; there is no automatic rollback.

### `list_files(directory, pattern) -> str`

Recursively match `pattern` below `directory`, returning one file path per line. Paths are relative to the supplied directory.

```python
print(list_files(directory=".", pattern="*.py"))
```

### `search_code(pattern, file_pattern="*") -> str`

Search for literal substring occurrences in matching files. `pattern` is not a regular expression. Unreadable files are skipped. Matches use:

```text
/absolute/path/example.py:2 return x * x
```

```python
print(search_code(pattern="return x", file_pattern="*.py"))
```

### `search_function_or_class_definition_in_code(name) -> str`

Parse Python files and find exact class, function, and async-function names, including nested definitions. The result uses the same path/line format as `search_code`. Comments and strings that resemble definitions are excluded.

Files with syntax, encoding, or read errors are skipped. Python encoding declarations are respected through `tokenize.open()`.

```python
print(search_function_or_class_definition_in_code(name="square"))
```

### `find_references(name, filepath, line) -> str`

Search Python syntax trees for exact `Name` or `Attribute` reads matching `name`, omitting the supplied definition file/line. Results are deduplicated per source line and ordered by line within each file.

```python
print(find_references(name="square", filepath="example.py", line=1))
```

The search excludes comments, literal strings, assignment targets, and import declarations. It includes references such as function calls, attribute reads, annotations, and decorators. It does **not** resolve scopes, imports, or aliases: two unrelated objects with the same name can both match.

### `run_command(command, workdir) -> str`

Execute a shell command in a validated repository directory:

```python
print(run_command(command="git status --short", workdir="/testbed"))
```

The return format includes all three diagnostic components:

```text
Exit code: 0
Stdout: ...
Stderr: ...
```

The validated working directory does not restrict the command's filesystem access. The server does not set a per-command subprocess timeout here. An MCP client timeout limits how long the client waits; it is not itself a guarantee that the shell process is terminated.

### `run_tests() -> str`

Run `bash /tmp/agent-smith-eval.sh` when the CLI has written the task's script there. Otherwise run `pytest` from the repository root. Return the command's exit code, stdout, and stderr in the same format as `run_command()`.

```python
print(run_tests())
```

In standalone usage, install the test runner and repository dependencies yourself if relying on the fallback. The server does not impose its own subprocess timeout on this tool.

### `get_patch() -> str`

Execute:

```bash
git -c core.fileMode=false diff
```

The result is the unified diff of tracked, unstaged modifications. It omits untracked files and staged changes. An empty diff produces a status message rather than a patch, and a Git failure produces an error message.

Review the result before submitting it:

```python
patch = get_patch()
print(patch)
```

The model should submit the patch string with `final_answer(patch)`. That function belongs to the sandbox and is not among the MCP tools.

## Resources and prompts

Each server publishes `docs://usage` with its execution behavior and limitations. `solve_mbpp(problem)` provides a suggested test-and-revise workflow; `investigate(problem)` suggests repository exploration, focused editing, validation, and patch review.

From a connected sandbox:

```python
print(mcp_list_resources())
print(mcp_read_resource("docs://usage"))
print(mcp_list_prompts())
```

The resource and prompt helpers are supervisor-provided wrappers around MCP operations. The dynamic manual also lists tool aliases and parameter schemas, including for an unfamiliar compatible server.

## Standalone Docker images

Build from the repository root, since the Dockerfiles copy paths relative to it:

```bash
docker build -f src/mcp/Dockerfile.stdio -t agent-smith-mcp-stdio .
docker build -f src/mcp/Dockerfile.http -t agent-smith-mcp-http .
```

These images use Python 3.10 and install Git, MCP, pytest, and Flake8. Both contain the MBPP and SWE-bench server modules; the default command selects SWE-bench. `src/mcp/Dockerfile` is also available and defaults to the SWE-bench stdio server.

For an interactive client connected through Docker stdio:

```bash
uv run sandbox sandbox_template.json --mcp-stdio "docker run --rm -i -v '$PWD/testbed:/testbed' agent-smith-mcp-stdio"
```

Use `-i` to keep stdin open and omit `-t`, since the stream carries protocol messages. The shell expands `$PWD` to an absolute mount source; the inner quotes preserve it as one argument when the MCP client splits the command.

For local HTTP access:

```bash
docker run --rm -p 127.0.0.1:8000:8000 -v "$PWD/testbed:/testbed" agent-smith-mcp-http
```

Connect from another terminal:

```bash
uv run sandbox sandbox_template.json --mcp-server http://127.0.0.1:8000/mcp
```

To select MBPP in the stdio image, override the command with `python mcp_tools_mbpp.py --transport stdio`. The SWE-bench agent itself uses each task's supplied image rather than these development images.

## Tool tests

From the repository root:

```bash
uv run python -m unittest discover -s tests -v
```

The current suite covers exact symbol matching, nested/async definitions, reference filtering, duplicate matches, multiline attributes, definition-location exclusion, invalid/unreadable files, and source encoding. It does not establish that all mandatory tools, MCP transports, sandbox security requirements, or benchmark tasks pass.
