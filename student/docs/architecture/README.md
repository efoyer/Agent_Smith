# System architecture

[Project README](../../README.md) · [Documentation index](../README.md)

## Components and responsibilities

Agent Smith separates benchmark lifecycle management, LLM communication, sandbox execution, and external tools. The central loop is custom Python code; no agent-orchestration framework drives it.

```text
.
├── README.md
├── BENCHMARK_REPORT.md
├── agent_mbpp.py                 # MBPP CLI entry point
├── agent_swebench.py             # SWE-bench CLI entry point
├── cli_common.py                 # Shared CLI, deadlines, Docker, output
├── mcp_tools_mbpp.py             # Root MCP launcher
├── mcp_tools_swebench.py          # Root MCP launcher
├── config.json                  # Provider URL -> environment variable
├── sandbox_template.json        # Standalone sandbox configuration
├── tools_definition.json        # Local execution/submission schemas
├── pyproject.toml
├── uv.lock
├── src/
│   ├── model.py                 # Pydantic input/output/config models
│   ├── AVAILABLE_TOOLS.py       # Merge local and discovered tool schemas
│   ├── mcp_tools_mbpp.py        # MBPP FastMCP server
│   ├── mcp_tools_swebench.py    # SWE-bench FastMCP server
│   ├── mcp/                    # Standalone server Dockerfiles
│   ├── orchestrator/
│   │   ├── orchestrator.py     # Prompts, loop, watchdog, result aggregation
│   │   └── client/
│   │       ├── http_client.py  # Provider requests and response parsing
│   │       └── key_manager.py  # API key queue and cooldowns
│   └── sandbox/
│       ├── cli.py             # REPL and one-shot CLI
│       ├── executor.py        # Worker process and supervisor
│       ├── security.py        # AST, imports, builtins, files, audit policy
│       ├── mcp_client.py      # Transports, discovery, tools/resources/prompts
│       └── output.py          # Bounded output buffers
├── tests/
│   └── test_mcp_tools_swebench.py
└── docs/
```

The root MCP files are launchers that re-export their implementations from `src/`. This keeps the required root entry points available while grouping the actual server logic with the source code.

## Process and trust boundaries

```mermaid
flowchart LR
    subgraph Host["Agent host"]
        CLI["CLI"] --> O["Orchestrator"]
        O <--> H["LLM HTTP client"]
        O <--> S["Sandbox supervisor"]
        S <-->|JSON pipe| W["Restricted worker"]
        S <--> M["MCP client / async thread"]
    end
    H <--> P["LLM provider"]
    M <-->|stdio| MB["Host MBPP MCP server"]
    MB --> PY["Test subprocess"]
    M <-->|docker exec -i / stdio| SW["SWE-bench MCP server inside task container"]
    SW --> REPO["/testbed + evaluation script"]
```

The worker is where model-generated Python executes. It does not hold the MCP session or perform provider requests. Instead, wrappers send tool requests through the pipe, and the supervisor dispatches only discovered tool names or supported MCP helper operations.

The MCP client owns an asynchronous session in a background thread. Its synchronous interface lets the worker-facing supervisor request tool execution without moving the SDK or network connection into the restricted worker.

Tools are trusted operations outside the worker's Python policy. For example, `run_command()` invokes a shell in the SWE-bench container, and MBPP `run_tests()` invokes the host interpreter. These operations do not inherit the worker's import allowlist or file policy. See [sandbox boundaries](../sandbox/README.md#security-boundaries-and-limitations).

## MBPP data flow

1. The root entry point calls `run_agent_cli("mbpp", solve_mbpp)`.
2. `MBPPTaskInput` validates the task JSON.
3. The solver selects MBPP budgets and starts the root MCP launcher with the current Python interpreter.
4. The orchestrator opens a sandbox session, discovers `run_tests`, and adds the dynamic manual to its system prompt.
5. The model proposes Python or named tool actions. The sandbox executes normalized Python, preserving variables between entries.
6. The MBPP tool writes candidate source and assertions to a temporary file and runs a Python subprocess.
7. `final_answer(source)` supplies the result string. The CLI writes a common `SolutionOutput` JSON file.

`test_imports` is part of the task delivered to the model. The test tool accepts only `code` and `test_list`; necessary imports must be included in the submitted `code` argument.

## SWE-bench data flow

1. The CLI validates `SWEBenchTaskInput`, including the issue, image name, and evaluation script.
2. It creates and starts the task container, prepares an isolated tool virtual environment, and installs the server dependencies.
3. It copies the SWE-bench tool source and writes the task's `eval_script` into `/tmp/agent-smith-eval.sh`.
4. The host's sandbox connects over stdio to `docker exec -i ... /tmp/agent-smith-tools.py`.
5. The model uses repository tools to inspect and change `/testbed`; tool results return to the host conversation.
6. `run_tests()` invokes the supplied script. `get_patch()` retrieves tracked, unstaged modifications.
7. `final_answer(get_patch())` submits the patch. The solver attempts container removal before the CLI writes its final result.

Docker creation, dependency installation, agent execution, cleanup, and result writing share the CLI's task deadline. A short reserve is kept for cleanup and serialization. The watchdog and shell-command behavior still need to be checked against real exam runs; a deadline is not a guarantee that every external operation stops immediately.

## Data models and configuration

[`src/model.py`](../../src/model.py) defines task inputs, `SandboxConfig`, `StepMetrics`, and `SolutionOutput`. The two benchmarks use the same output structure, with different meanings for `solution`.

| Setting | Source | Consumer |
| --- | --- | --- |
| Provider URL and model identifier | Agent CLI flags | HTTP client |
| URL-to-key-variable mapping | `config.json` | Orchestrator and key manager |
| API keys | Environment / `.env` | Host-side key manager |
| Standalone sandbox policy | JSON argument or model defaults | Sandbox CLI |
| Agent sandbox policy | `SandboxConfig()` defaults | Orchestrator |
| Iteration/token budgets | `solve_mbpp` / `solve_swebench` arguments | Orchestrator |
| Overall task deadlines | `TASK_TIMEOUT_SECONDS` in `cli_common.py` | CLI, Docker helpers, solver |
| Repository root for SWE tools | `TESTBED_PATH` | SWE-bench server |

## Design choices

- **One orchestration loop for both benchmarks**: shared execution and output handling, with benchmark-specific prompts and server schemas.
- **Persistent worker**: variables and functions survive across iterations, enabling multi-action Python workflows.
- **Dynamic discovery**: tool schemas and documentation come from the connected server rather than a hardcoded SWE-bench-only list.
- **Host-side sandbox with Docker tools for SWE-bench**: the model executes restricted Python on the host and delegates repository actions into the task image.
- **Common result models**: task correctness can be evaluated separately from token use, latency, and execution provenance.

For runtime details and known gaps, continue with the [agent-loop guide](../agent-loop/README.md) and [evaluation guide](../evaluation/README.md).
