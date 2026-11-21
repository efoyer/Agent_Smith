*This project has been created as part of the 42 curriculum by efoyer, jotannie, toguilmi.*

# Agent Smith

## Description

Agent Smith is a Python framework for autonomously solving programming tasks through a **Thought → Code → Observation** loop. A language model proposes actions, a persistent sandbox executes Python, and observations are returned to the model so it can inspect, test, and revise its work.

The project targets two benchmarks:

- **MBPP**: generate a Python function from a problem statement and check it against supplied assertions.
- **SWE-bench**: investigate an issue in a real repository inside Docker, edit existing files, run the evaluation script, and return a Git patch.

The orchestration is implemented in this repository. MCP (Model Context Protocol) connects the sandbox to the project's tool servers. The LLM client supports configurable providers, multiple API keys, response normalization, and per-step execution metrics.

## Instructions

### Requirements

- **Python 3.10**: the package requires `>=3.10.0,<3.11`.
- **uv**, the package manager required by the subject.
- **Linux**. The sandbox uses Unix facilities including `resource`, `os.setsid()`, and process-group signals.
- **Git** and, for SWE-bench, a running **Docker** daemon accessible from the same environment as the agent.
- API keys and a model available through a compatible chat-completions endpoint. Evaluation must use the free quotas allowed by the subject.

### Installation

Run these commands on Linux, from the repository root:

```bash
uv python install 3.10
uv sync --locked --python 3.10
uv run python --version
```

Create a local `.env` file with the keys for your selected provider. For example:

```dotenv
OPENROUTER_API_KEY=replace_with_your_first_key,replace_with_your_second_key
GROQ_API_KEY=replace_with_your_groq_key
```

These values are placeholders. `.env` is ignored by Git. The provider URL must match a key in [`config.json`](config.json), which maps each URL to the corresponding environment-variable name. Models are selected with `--model-name`; there is no default model or automatic provider selection.

See the [installation and configuration guide](docs/installation/README.md) for provider configuration, local endpoints, and troubleshooting.

### Run the sandbox

The standalone sandbox does not require an LLM API key:

```bash
# Persistent interactive Python session
uv run sandbox sandbox_template.json

# Connect the project's MBPP tool server over stdio
uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_mbpp.py"

# Print the manual generated from the connected server
uv run sandbox sandbox_template.json --mcp-stdio "python mcp_tools_mbpp.py" --manual
```

For Streamable HTTP, start the server in a separate terminal:

```bash
uv run python mcp_tools_mbpp.py --transport streamable-http --host 127.0.0.1 --port 8000
```

Then connect:

```bash
uv run sandbox sandbox_template.json --mcp-server http://127.0.0.1:8000/mcp
```

The [sandbox guide](docs/sandbox/README.md) explains configuration, persistent state, restrictions, and `final_answer()`.

### Run an agent

Both entry points require four arguments: `--task-file`, `--output`, `--model-name`, and `--provider-url`. Replace `MODEL_ID` with a model available to your configured provider. Task files are supplied by the moulinette; a small standalone MBPP example is included in the [evaluation guide](docs/evaluation/README.md).

```bash
uv run python -m agent_mbpp --task-file ../cache/mbpp_task.json --output ../cache/mbpp_solution.json --model-name "MODEL_ID" --provider-url "https://openrouter.ai/api/v1"

uv run python -m agent_swebench --task-file ../cache/swebench_task.json --output ../cache/swebench_solution.json --model-name "MODEL_ID" --provider-url "https://openrouter.ai/api/v1"
```

SWE-bench creates a container from the task's `docker_image`, installs its MCP dependencies there, and starts the tools through `docker exec -i`. The task image must contain Python with virtual-environment support, Bash, Git, and the repository at `/testbed`. Dependency installation needs package-index access. Container removal is attempted in `finally`.

Each run writes a `SolutionOutput` JSON file containing the solution, metrics, execution trace, and any error. MBPP solutions contain Python source; SWE-bench solutions contain a unified Git diff. Exit status `0` means the agent submitted a solution, `1` indicates an execution or submission failure, and `2` indicates an argument or task-input error. The moulinette independently determines correctness.

### Validation

The external moulinette and its exam scripts are not included in this repository. In its own environment, dump a task before running the agent, then validate the resulting file:

```bash
# Run from the external moulinette directory
uv run moulinette_eval dump mbpp --output ../cache/mbpp_task.json
uv run moulinette_eval validate mbpp ../cache/mbpp_task.json ../cache/mbpp_solution.json
```

Use `swebench` instead of `mbpp` for the other benchmark. Locally, the repository's tool tests can be run from the project root:

```bash
uv run python -m unittest discover -s tests -v
```

The [evaluation guide](docs/evaluation/README.md) covers the complete workflow, output fields, exam requirements, and benchmark methodology.

## System architecture

```mermaid
flowchart TD
    CLI["Agent CLI + task JSON"] --> O["Custom orchestrator"]
    O <--> L["LLM client + API key manager"]
    L <--> P["Configured LLM provider"]
    O --> N["Normalize model response into Python"]
    N --> S["Sandbox supervisor"]
    S <--> W["Persistent restricted Python worker"]
    S <--> C["MCP client"]
    C <-->|stdio or Streamable HTTP| T["Project MCP tool server"]
    T --> B["MBPP test subprocess / SWE-bench repository in Docker"]
    W --> R["Execution observations / final_answer"]
    R --> O
    O --> J["SolutionOutput JSON"]
```

The supervisor owns the MCP connection and communicates with the restricted worker through a JSON pipe. For MBPP, the MCP server runs on the host. For SWE-bench, the sandbox remains on the host while its MCP server runs inside the task container. API credentials belong to the host-side client, and the worker clears its environment before executing generated code.

| Location | Responsibility |
| --- | --- |
| [`agent_mbpp.py`](agent_mbpp.py), [`agent_swebench.py`](agent_swebench.py) | Benchmark entry points |
| [`cli_common.py`](cli_common.py) | Input validation, budgets, logging, Docker lifecycle, result writing |
| [`src/orchestrator/`](src/orchestrator/) | Agent loop, provider client, key rotation |
| [`src/sandbox/`](src/sandbox/) | Restricted worker, supervision, output handling, MCP client |
| [`src/mcp_tools_mbpp.py`](src/mcp_tools_mbpp.py), [`src/mcp_tools_swebench.py`](src/mcp_tools_swebench.py) | Tool implementations; root-level files are launchers |
| [`src/model.py`](src/model.py) | Task inputs, sandbox configuration, result and step models |
| [`src/AVAILABLE_TOOLS.py`](src/AVAILABLE_TOOLS.py) | Local tool schemas combined with discovered MCP tools |
| [`src/mcp/`](src/mcp/) | Standalone MCP server Dockerfiles |
| [`docs/`](docs/README.md) | Detailed documentation |

Read the [architecture guide](docs/architecture/README.md) for component boundaries, data flow, and design choices.

## Agent loop explanation

1. Load and validate the task, select the provider and model, then start the relevant MCP server and sandbox session.
2. Discover the server's tools and build a manual from their descriptions and parameter schemas. Append it to the benchmark-specific system prompt.
3. Send the conversation and available tool schemas to the LLM.
4. Normalize supported responses into tool calls. Python blocks become `run_python_code` calls; named tool calls become Python function invocations.
5. Execute that Python inside the persistent sandbox. Add captured output and errors to the conversation as observations.
6. Record per-step token usage, request time, retries, and execution details. Continue until submission, a limit, or an error ends the loop.
7. Capture `final_answer(code)` for MBPP or `final_answer(get_patch())` for SWE-bench, then serialize the result.

`final_answer()` is provided by the sandbox itself. The orchestrator can expose a submission schema to the model, but no MCP server implements this function. Submission records the agent's answer; it does not prove that the answer passes the benchmark.

The [agent-loop guide](docs/agent-loop/README.md) describes response formats, prompts, metrics, and current implementation limitations.

## Sandbox design

The sandbox uses a separate, persistent Python process. It validates generated code through an AST policy, supplies restricted builtins, checks imports against an allowlist, and limits file access to configured directories. Audit hooks and socket wrappers block network and process operations inside the worker. Unix resource limits cap the worker's virtual address space; the supervisor terminates an entry that exceeds its execution time.

[`sandbox_template.json`](sandbox_template.json) defines the standalone CLI's example configuration: a standard-library import allowlist, `/testbed` and `/tmp/agent` file roots, a **30-second code timeout**, and **512 MiB of virtual memory**. The agent loop currently constructs `SandboxConfig()` directly, using the same defaults; changing the template alone does not change agent runs.

MCP calls execute in a separate security domain. Their execution time is excluded from the sandbox's code timeout, and their permissions depend on the server. In particular, the MBPP test tool executes a regular Python subprocess, while SWE-bench tools can run shell commands inside their container. The Python policy is not a complete operating-system isolation boundary for hostile code.

Output truncation is explicit: sandbox streams retain their beginning and end, with a marker when content is omitted. Timeout errors identify partial output and close the session. See the [sandbox guide](docs/sandbox/README.md) for the exact limits and trust boundaries.

## Tool implementation details

The root launchers `mcp_tools_mbpp.py` and `mcp_tools_swebench.py` expose independent FastMCP servers over stdio or Streamable HTTP. Both publish a `docs://usage` resource and a workflow prompt. Tools are discovered dynamically, including when connecting another compatible server.

| Server | Tool | Behavior |
| --- | --- | --- |
| MBPP | `run_tests(code, test_list)` | Execute source followed by assertions in a temporary Python file; return a JSON string with `success` and `output`; timeout after 10 seconds |
| SWE-bench | `read_file(filepath, start_line, end_line)` | Read numbered lines with inclusive bounds |
| SWE-bench | `edit_file(filepath, old_str, new_str)` | Replace the first exact occurrence; report Python syntax and Flake8 diagnostics |
| SWE-bench | `list_files(directory, pattern)` | Recursively list matching files |
| SWE-bench | `search_code(pattern, file_pattern)` | Search literal text and return paths and line numbers |
| SWE-bench | `search_function_or_class_definition_in_code(name)` | Find exact Python definition names through AST analysis |
| SWE-bench | `find_references(name, filepath, line)` | Find matching Python name/attribute reads, excluding the supplied definition location |
| SWE-bench | `run_tests()` | Run the injected evaluation script, or fall back to `pytest` |
| SWE-bench | `get_patch()` | Return `git -c core.fileMode=false diff` |
| SWE-bench | `run_command(command, workdir)` | Run a shell command and return exit code, stdout, and stderr |

SWE-bench file tools resolve paths against `TESTBED_PATH`. `find_references` does not resolve scopes or import aliases. Edits remain saved when validation reports an error. `get_patch()` excludes untracked files and staged changes. The [tool reference](docs/tools/README.md) gives signatures, examples, return formats, and Docker launch commands.

## Benchmark results and analysis

### Results

<!-- To be completed with measured MBPP and SWE-bench results and links to supporting solution files. -->

### Analysis

<!-- To be completed with interpretation of the measured results and final model selection. -->

The subject requires a separate root-level [benchmark report](BENCHMARK_REPORT.md): at least **5 models**, **2 providers**, and **3 identical SWE-bench tasks**, plus provider reliability, at least two intermediary metrics, and an ablation study. Its sections are prepared for completion. The [evaluation guide](docs/evaluation/README.md) explains how to collect the evidence.

The following values are evaluation requirements, rather than measured project results:

| Constraint | MBPP | SWE-bench |
| --- | --- | --- |
| Maximum iterations | 10 | 30 |
| Cumulative input tokens | 6,000 | 300,000 |
| Cumulative output tokens | 1,500 | 10,000 |
| Total task time | 120 seconds | 900 seconds |
| Exam pass threshold | 4 of 5 tasks | 2 of 3 tasks |

### Current execution limitation

In the checked-in orchestrator, `current_step_metric` is read before it is assigned on the first model turn. This can stop an agent run before the first step is recorded. The execution path needs correction and validation before collecting benchmark results; see [troubleshooting](docs/installation/README.md#troubleshooting).

## Resources

- **Project subject, version 1.1**: the supplied PDF, especially sections V.2 (sandbox), V.5 (tools), V.7 (benchmark report), VI (evaluation), and VII (README requirements).
- [uv documentation](https://docs.astral.sh/uv/): environment setup, Python selection, dependency synchronization, and command execution.
- [MCP architecture](https://modelcontextprotocol.io/docs/learn/architecture): clients, servers, tools, resources, prompts, and transports.
- [Python 3.10 resource limits](https://docs.python.org/3.10/library/resource.html): the Unix resource controls used by the sandbox.
- [Program Synthesis with Large Language Models](https://arxiv.org/abs/2108.07732): the paper introducing MBPP.
- [SWE-bench](https://www.swebench.com/): benchmark background and links to its official documentation.

### AI usage

<!-- To be completed: describe how AI was used, the tasks it assisted with, the affected project parts, and the human review performed. -->

## Detailed documentation

- [Documentation index](docs/README.md)
- [Installation and configuration](docs/installation/README.md)
- [System architecture](docs/architecture/README.md)
- [Agent loop, model responses, and metrics](docs/agent-loop/README.md)
- [Sandbox design and usage](docs/sandbox/README.md)
- [MCP tools and transports](docs/tools/README.md)
- [Evaluation and benchmark methodology](docs/evaluation/README.md)
- [Benchmark report](BENCHMARK_REPORT.md)
