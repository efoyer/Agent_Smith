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
GEMINI_API_KEY=replace_with_your_google_key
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

The [benchmark report](BENCHMARK_REPORT.md) analyzes **25 recorded SWE-bench runs** across **nine models**, **three API providers** (OpenRouter, Google, and Groq), and the same three tasks from `sympy/sympy` (`sympy__sympy-13480`, `sympy__sympy-18189`, and `sympy__sympy-20916`), recorded on November 19–21 and November 26, 2026 (2 additional cells for `openai/gpt-oss-120b` were not run). All figures below are extracted or aggregated from the retained [solution files, session logs, and moulinette outputs](agent_logs/Agent.swebench/). Totals include failed and unfinished runs; wall-clock totals are rounded to three decimal places.

**Validated solves, agent completions, and unfinished token-window runs are tracked separately.** The `success` field means the agent submitted a solution; validated solves use the final `Overall` verdict in the sibling moulinette `stdout.txt`. Across the **17 completed runs**, the moulinette passes **12 of 17 solutions** and marks all 17 metric checks `VALID`. The remaining **8 unfinished runs** stopped before writing `swebench_solution.json` due to low token windows (cumulative output-token exhaustion on `nvidia/nemotron-3.5-lightning:free` for `sympy__sympy-20916`, and Groq `on_demand` 7,000 ITPM / 8,000 TPM rate limits on `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, and `qwen/qwen3.8-27b`); their turn counts, token sums, and log spans are read from the retained `.log` files. No MBPP benchmark measurements were found in `agent_logs/`.

| Model | API provider | Moulinette solves | Agent completions | Total iterations / logged turns | Total input tokens | Total output tokens | Total wall-clock / log span (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `baidu/ernie-5.5-flash-preview:free` | OpenRouter | 3/3 | 3/3 | 29 | 220,002 | 7,642 | 394.491 (JSON) |
| `gemini-3.1-flash-lite` | Google | 2/3 | 3/3 | 69 | 617,988 | 7,784 | 1,048.171 (JSON) |
| `gemma-4-26b-a4b-it` | Google | 2/3 | 2/3 | 61 | 521,496 | 4,439 | 2,106.697 (JSON) |
| `openai/gpt-oss-120b` | Groq | 0/3 (1 unfinished, 2 not run) | 0/3 | 3 (logged) | 11,404 (logged) | 174 (logged) | 40.689 (log span, 1 run) |
| `openai/gpt-oss-20b` | Groq | 0/3 (3 unfinished) | 0/3 | 15 (logged) | 57,046 (logged) | 879 (logged) | 197.126 (log span) |
| `inclusionai/ling-3.2-flash:free` | OpenRouter | 3/3 | 3/3 | 39 | 366,739 | 10,944 | 1,594.296 (JSON) |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter | 1/3 | 1/3 | 88 | 803,360 | 17,274 | 624.853 (JSON) |
| `nvidia/nemotron-3.5-lightning:free` | OpenRouter | 1/3 (2 completed, 1 unfinished) | 2/3 | 53 (33 JSON + 20 logged) | 486,252 | 14,768 | 295.230 (JSON, 2 runs) + 97.788 (log span) |
| `qwen/qwen3.8-27b` | Groq | 0/3 (3 unfinished) | 0/3 | 7 (logged) | 36,727 (logged) | 556 (logged) | 171.735 (log span) |

The report contains the model-by-task results, exact API endpoints, request latency, retries and HTTP errors, observed availability, exploration and submission metrics, prompt differences, and links to all 25 recorded runs (17 backing solutions with moulinette validation outputs and 8 unfinished session logs). Aggregate token totals in this summary span the recorded tasks for each model; the limits below apply separately to each task.

### Analysis

ERNIE is the recommended primary model: it achieves 3/3 moulinette-validated passes with the fewest iterations, least input usage, and shortest total time among the models solving all three tasks. Ling also passes 3/3 and detects and corrects a broader Unicode regression, but incurs 116 retries and 1,594.296 seconds. Gemini and Gemma each pass 2/3. Gemini is the faster Google candidate, although its Unicode patch fails application and task evaluation despite `success=true`. Gemma incurs 161 retries; Nemotron passes 1/3 and fails to submit on two tasks. Nemotron's Diophantine solution passes the moulinette despite its local pytest failures.

Among the newly evaluated models, `nvidia/nemotron-3.5-lightning:free` achieves the lowest mean generation-cycle latency (`2,824.020 ms` across its 2 completed runs) and passes `sympy__sympy-13480` in 7 steps (`47.014 s`), but passes only 1/3 overall: on `sympy__sympy-18189` it submits a malformed manually re-typed patch despite `success=true`, and on `sympy__sympy-20916` it exhausts the 10,000-output-token limit at turn 20. All three Groq-hosted models (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, and `qwen/qwen3.8-27b`) fail to finish any task (`0/3`) because Groq's `on_demand` tier imposes `7,000` ITPM (`qwen/qwen3.8-27b`) and `8,000` TPM (`openai/*`) windows, causing `AllKeysExhaustedError` after repeated `HTTP 429`s or immediate `HTTP 413 Payload Too Large` once prompt and tool-output history exceeds the window.

These conclusions are limited by the small, hint-rich sample from one repository and by prompt/retry-policy differences. The report follows the six-section structure required by subject V.7 and includes all 17 external verdicts plus all 8 unfinished log traces, but **the ablation requirement is not yet satisfied**. Its [ablation section](BENCHMARK_REPORT.md#5-ablation-study) lists the exact missing same-model, same-task comparisons. See the [evaluation guide](docs/evaluation/README.md) for validation and evidence collection.

The following values are evaluation requirements, rather than measured project results:

| Constraint | MBPP | SWE-bench |
| --- | --- | --- |
| Maximum iterations | 10 | 30 |
| Cumulative input tokens | 6,000 | 300,000 |
| Cumulative output tokens | 1,500 | 10,000 |
| Total task time | 120 seconds | 900 seconds |
| Exam pass threshold | 4 of 5 tasks | 2 of 3 tasks |

Token budgets are cumulative across all iterations of one task, including thinking/reasoning tokens. All 17 completed runs receive `Metrics: VALID` from the moulinette against these per-task limits. This validates the recorded counters; a complete separate reasoning-token breakdown is not retained, and these historical validations do not establish that the current checkout passes the entire exam.

### Current execution limitation

In the checked-in orchestrator, `current_step_metric` is read before it is assigned on the first model turn. This can stop an agent run before the first step is recorded. The execution path needs correction and validation before collecting further results from this source version; see [troubleshooting](docs/installation/README.md#troubleshooting). The historical logs do not identify their agent source revision, so their results do not establish that the current checkout can reproduce them.

## Resources

- [Project subject, version 1.1](smithen%5C.pdf): especially sections V.2 (sandbox), V.5 (tools), V.7 (benchmark report), VI (evaluation), and VII (README requirements).
- [uv documentation](https://docs.astral.sh/uv/): environment setup, Python selection, dependency synchronization, and command execution.
- [MCP architecture](https://modelcontextprotocol.io/docs/learn/architecture): clients, servers, tools, resources, prompts, and transports.
- [Python 3.10 resource limits](https://docs.python.org/3.10/library/resource.html): the Unix resource controls used by the sandbox.
- [Program Synthesis with Large Language Models](https://arxiv.org/abs/2108.07732): the paper introducing MBPP.
- [SWE-bench](https://www.swebench.com/): benchmark background and links to its official documentation.

### AI usage

Assistance with drafting Markdown files. 
In the sandbox, it helped identify security vulnerabilities, making the sandbox more secure. 
Finding bugs in the program.

## Detailed documentation

- [Documentation index](docs/README.md)
- [Installation and configuration](docs/installation/README.md)
- [System architecture](docs/architecture/README.md)
- [Agent loop, model responses, and metrics](docs/agent-loop/README.md)
- [Sandbox design and usage](docs/sandbox/README.md)
- [MCP tools and transports](docs/tools/README.md)
- [Evaluation and benchmark methodology](docs/evaluation/README.md)
- [Benchmark report](BENCHMARK_REPORT.md)
