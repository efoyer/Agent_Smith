# Sandbox design and usage

[Project README](../../README.md) · [Documentation index](../README.md)

## Standalone usage

The installed `sandbox` entry point is defined in `pyproject.toml` and implemented in [`src/sandbox/cli.py`](../../src/sandbox/cli.py).

```bash
# Defaults from SandboxConfig
uv run sandbox

# Explicit JSON policy
uv run sandbox sandbox_template.json

# One Python entry, then exit
uv run sandbox sandbox_template.json --code "import math; print(math.sqrt(81))"

# Discover MBPP tools through a subprocess
uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_mbpp.py"

# Inspect the generated manual
uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_mbpp.py" --manual
```

`--mcp-stdio` and `--mcp-server` are mutually exclusive. A stdio command is split into arguments and launched without a shell; shell pipelines and redirections are not interpreted as shell syntax.

For HTTP, start a server in another terminal:

```bash
uv run python mcp_tools_mbpp.py --transport streamable-http --host 127.0.0.1 --port 8000
```

Then connect:

```bash
uv run sandbox sandbox_template.json --mcp-server http://127.0.0.1:8000/mcp
```

## REPL behavior

The REPL displays `>>>` for a new entry and `...` for a continued entry. End a multiline block with a blank line. Use `exit`, `quit`, or EOF (`Ctrl+D` in the documented Linux environment) to leave. `Ctrl+C` closes the sandbox.

Variables, imports, functions, and connected tool wrappers persist within the session:

```python
>>> value = 21
>>> print(value * 2)
42
```

With the MBPP server connected:

```python
import json
source = "def square(x):\n    return x * x\n"
report = json.loads(run_tests(code=source, test_list=["assert square(4) == 16"]))
print(report)
```

Tool wrappers normally return text. MBPP `run_tests` returns JSON encoded as a string, so `json.loads()` is useful when examining its status.

## Configuration

The JSON fields correspond to `SandboxConfig` in [`src/model.py`](../../src/model.py). For example:

```json
{
  "authorized_imports": ["math", "math.*", "json"],
  "allowed_directories": ["/testbed", "/tmp/agent"],
  "max_execution_time_seconds": 30,
  "max_memory_mb": 512
}
```

| Field | Meaning |
| --- | --- |
| `authorized_imports` | Explicitly permitted modules; `package.*` also permits its submodules |
| `allowed_directories` | File roots as seen by the worker process |
| `max_execution_time_seconds` | Maximum wall-clock time for one Python entry, excluding delegated MCP calls |
| `max_memory_mb` | Worker virtual-address-space limit in MiB |

The CLI rejects unknown fields, invalid types, and nonpositive timeout or memory values. A module also has to pass the runtime policy: listing a system module such as `subprocess` does not override the hard block on unsafe modules.

Allowed directories are resolved at startup. They are permissions, not directory-creation instructions. If using the sample roots, create the directories with appropriate ownership before expecting file writes to succeed. These paths refer to the host-side worker during normal agent runs, not to the SWE-bench container's `/testbed`.

Changing this JSON affects a standalone invocation that passes it. The orchestrator currently constructs the model's defaults directly; agent runs do not load this template automatically.

## Worker and supervisor

[`SandboxSession`](../../src/sandbox/executor.py) creates a worker with the multiprocessing `spawn` context. The supervisor and worker exchange JSON messages over a pipe. Only the worker executes generated Python.

The worker creates a new Unix session, clears its environment, prepares authorized imports, installs resource limits and the runtime policy, then exposes a namespace containing:

- Restricted builtins and `__name__`.
- Discovered MCP tool wrappers.
- `sandbox_manual`, the generated manual as text; `sandbox_manual()` also returns it.
- `final_answer()`.
- MCP resource and prompt helpers when a server is connected.

Each entry is checked, compiled, and executed in that namespace. The namespace remains available for the next entry after ordinary execution or policy errors. A timeout or worker death closes the session and loses its state.

`SandboxSession.run()` returns a dictionary containing `success`, captured `output`, `stderr`, and `error`, with extra fields for specific outcomes. `run_in_sandbox()` is a convenience function for a fresh, one-shot session. `KeyboardInterrupt` and `SystemExit` are reported by the worker, then re-raised by the supervisor after session cleanup.

## Security mechanisms

| Mechanism | Implementation |
| --- | --- |
| AST checks | Reject forbidden attributes, private names, and oversized source before execution |
| Restricted builtins | Provide selected operations and checked wrappers; omit unrestricted `eval`, `exec`, and runtime introspection |
| Import checks | Match allowlist rules, reject unsafe modules and relative/star imports, expose checked module views |
| Filesystem checks | Validate roots; the supplied `open()` uses directory descriptors and no-follow flags for regular files |
| Audit hook | Reject indirect file opens, subprocess/network operations, dynamic code execution, and selected introspection |
| Socket wrappers | Block common network entry points in the worker |
| Memory | Apply Unix `RLIMIT_AS`; disable core dumps |
| Timeout | Supervise each entry, preserve partial output, and terminate the worker on expiry |
| Environment | Clear inherited environment variables before generated code executes |

Attribute names starting with `_`, frame-related prefixes, and `str.format` / `format_map` are blocked. Use f-strings for formatting. Authorized imports remain trusted library code and must be selected by the application developer.

`max_memory_mb` limits virtual address space rather than directly measuring resident RAM. Interpreter state and imported libraries consume part of that allowance.

## Dynamic MCP integration

The MCP client discovers tools and creates Python aliases. Names that are invalid identifiers, collide with reserved names, or duplicate another alias are rewritten. The generated manual lists the Python alias, original server name, description, and JSON input schema. Prefer keyword arguments.

The supervisor exposes these helpers to a connected worker:

```python
print(mcp_list_resources())
print(mcp_list_resource_templates())
print(mcp_read_resource("docs://usage"))
print(mcp_list_prompts())
print(mcp_get_prompt("solve_mbpp", {"problem": "Write a square function."}))
```

Resource and prompt availability depends on the server. The MBPP prompt is `solve_mbpp`; the SWE-bench prompt is `investigate`. The agent does not automatically execute every server prompt: they are exposed for discovery and explicit use.

`final_answer(value)` is always local to the sandbox. It captures the value as a string and ends the current entry. A standalone REPL prints the captured answer and can accept another entry; the agent loop is responsible for stopping the benchmark task. See [current completion handling](../agent-loop/README.md#current-implementation-limitations).

## Output and protocol limits

| Item | Limit / behavior |
| --- | --- |
| Python source per entry | 128,000 characters |
| Captured stdout and stderr | Each keeps 8,000 content characters: beginning and end, plus a truncation notice |
| MCP tool text | 64,000 content characters, plus a truncation notice |
| Final answer | 128,000 characters |
| Pipe message | 2,000,000 encoded bytes |
| MCP resource/prompt helper response | Error above 200,000 serialized JSON characters |
| MCP manual | Error above 128,000 characters |
| MCP connection startup | 30 seconds |
| MCP request | Separate 120-second client timeout |

The code timeout is paused while the supervisor dispatches an MCP call. This keeps external tool time distinct from worker code time, but it means a 30-second code timeout is not a 30-second total task deadline. The agent CLI and exam infrastructure have their own overall time limits.

## Security boundaries and limitations

The policy uses Python standard-library mechanisms and a separate worker process. It is not a complete OS sandbox for arbitrary hostile CPython programs. An additional operating-system isolation layer is needed when the deployment requires that stronger guarantee.

MCP servers are trusted and run outside the worker's import, filesystem, and memory policy. The MBPP server's test subprocess executes supplied Python with a 10-second timeout, but without the worker's restricted builtins or memory cap. SWE-bench `run_command()` uses a shell; its working directory does not prevent commands from accessing other paths in the container.

Stdio server startup forwards a selected set of environment variables for executable lookup, repository configuration, and Docker connectivity. It does not deliberately forward the host's LLM API-key variables. HTTP MCP access occurs in the supervisor, so it remains usable even though the worker itself has no network access.

SWE-bench repository file helpers check resolved paths against `TESTBED_PATH`; that path policy should not be confused with a shell-command security boundary. Treat the choice of MCP server, its tools, and any container mounts as part of the application's trusted configuration.
