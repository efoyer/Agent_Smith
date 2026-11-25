# Installation and configuration

[Project README](../../README.md) · [Documentation index](../README.md)

## Runtime environment

Use Python **3.10** and **uv**, as required by the subject and by [`pyproject.toml`](../../pyproject.toml). There is no native compilation command for the Python application; uv creates the environment and installs the package and its dependencies.

The full agent and sandbox require a Linux environment. The implementation imports `resource`, creates Unix sessions with `os.setsid()`, and uses `os.killpg()` to terminate the worker. File access also uses Unix directory descriptors and `O_NOFOLLOW`. Ensure Docker is accessible from the same environment as the agent.

Install uv using its [official installation instructions](https://docs.astral.sh/uv/getting-started/installation/). Then, from the repository root:

```bash
uv python install 3.10
uv sync --locked --python 3.10
uv run python --version
uv run python -m agent_mbpp --help
uv run python -m agent_swebench --help
uv run sandbox --help
```

`uv sync --locked` uses the committed lockfile and fails if it is inconsistent with the package metadata. Avoid silently regenerating the lockfile while reproducing an existing benchmark.

## Credentials and provider mapping

[`config.json`](../../config.json) maps provider URLs to environment-variable names. The URL passed to `--provider-url` is looked up exactly, including its path and trailing-slash convention.

The following table documents the repository configuration. It does not guarantee current model availability, free quotas, or compatibility of every endpoint.

| Configured URL | Environment variable |
| --- | --- |
| `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| `https://api.groq.com/openai/v1` | `GROQ_API_KEY` |
| `https://api.together.xyz/v1` | `TOGETHER_API_KEY` |
| `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| `https://api.mistral.ai/v1` | `MISTRAL_API_KEY` |
| `https://api.cohere.ai/compatibility/v1` | `COHERE_API_KEY` |
| `https://api.fireworks.ai/inference/v1` | `FIREWORKS_API_KEY` |
| `https://api.perplexity.ai` | `PERPLEXITY_API_KEY` |
| `https://api.deepseek.com/v1` | `DEEPSEEK_API_KEY` |
| `https://api.cerebras.ai/v1` | `CEREBRAS_API_KEY` |
| `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| `https://api.anthropic.com/v1` | `ANTHROPIC_API_KEY` |
| `http://127.0.0.1:11434/v1` | `LOCALHOST` |

The HTTP client uses the OpenAI SDK's chat-completions interface with a custom `base_url`. A URL entry alone does not implement a provider-specific protocol. The selected endpoint must accept compatible requests; native Anthropic Messages requests, for example, are not implemented by this client.

Store keys in the environment or in a `.env` file at the repository root:

```dotenv
OPENROUTER_API_KEY=replace_with_key_1,replace_with_key_2
GROQ_API_KEY=replace_with_groq_key
```

[`KeyManager`](../../src/orchestrator/client/key_manager.py) calls `load_dotenv()`, reads the variable selected by the provider mapping, splits its value on commas, and strips surrounding whitespace. Existing environment values take precedence under the default dotenv behavior. Configure only the providers you intend to use.

For a local compatible server, `KeyManager` still requires a nonempty value:

```dotenv
LOCALHOST=local-placeholder
```

Use the local server's actual credential if it requires authentication. Keep its URL aligned with `config.json`, and ensure it exposes the requested model identifier.

API keys are not command-line arguments. `--env-file` belongs to the external exam scripts, not to `agent_mbpp` or `agent_swebench`. Evaluation must use the free-tier conditions stated in the subject; listing a provider here is not a claim that a particular account qualifies.

## CLI contract

| Argument | Required | Purpose |
| --- | --- | --- |
| `--task-file PATH` | Yes | UTF-8 JSON input validated against the benchmark's Pydantic model |
| `--output PATH` | Yes | Destination of the `SolutionOutput` JSON file |
| `--model-name MODEL_ID` | Yes | Exact identifier sent to the provider |
| `--provider-url URL` | Yes | Exact URL key from `config.json` |

```bash
uv run python -m agent_mbpp --task-file ../cache/mbpp_task.json --output ../cache/mbpp_solution.json --model-name "MODEL_ID" --provider-url "https://openrouter.ai/api/v1"
```

Run from the repository root so the `agent_mbpp` and `agent_swebench` modules are available. Their shared CLI resolves project configuration and launcher paths relative to `cli_common.py`.

The output's parent directory is created if necessary. The CLI prepares a temporary file beside the destination and atomically replaces the destination once serialization succeeds. A new run using the same `--output` path replaces the previous result, so use distinct paths for benchmark evidence.

| Exit code | Meaning |
| --- | --- |
| `0` | The agent returned `success=True`; correctness still requires external validation |
| `1` | Dependency, output, or agent-execution failure; an agent failure normally produces a JSON result with `success=False` |
| `2` | Argument parsing or task loading/validation failure |
| `130` | A keyboard interruption handled by the outer CLI |

Other signal-related exits can occur. A failure before task validation or output preparation can prevent result creation; inspect stderr as well as the destination file.

## SWE-bench prerequisites

Before an actual SWE-bench run:

```bash
docker version
docker info
```

The CLI creates a uniquely named `agent-smith-...` container from `docker_image`. It overrides the entrypoint with `sleep infinity`, sets `/testbed` as the working directory, and starts the container. It then:

1. Creates `/tmp/agent-smith-mcp` with the image's `python3 -m venv`.
2. Installs `mcp<2` and `flake8>=7.4.1` inside that virtual environment.
3. Copies the project's SWE-bench tools and writes the task's evaluation script under `/tmp`.
4. Connects to the MCP server with `docker exec -i`, passing `TESTBED_PATH=/testbed`.
5. Attempts `docker rm -f` during cleanup.

The task image therefore needs Python/venv support, Bash, Git, and its evaluation dependencies. Package installation requires access to the configured package index. The helper virtual environment is installed inside the task image; it is not copied from the host's uv environment.

The standalone Dockerfiles in `src/mcp/` are useful for tool development. The agent's SWE-bench path uses the image supplied by the task instead; see [the tool guide](../tools/README.md#standalone-docker-images).

## Logs and configuration ownership

Diagnostic logs are written beneath:

```text
agent_logs/Agent.mbpp/<model-name>/<task-id>/agent_session_<timestamp>.log
agent_logs/Agent.swebench/<model-name>/<instance-id>/agent_session_<timestamp>.log
```

The path uses the string form of the `Agent` enum. A slash in a model identifier creates extra directory levels. Logging also goes to stderr, and the CLI reports a warning if the file handler cannot be created.

[`sandbox_template.json`](../../sandbox_template.json) configures the standalone sandbox when passed as its positional argument. The agent currently creates `SandboxConfig()` in the orchestrator instead. Agent budgets are passed by the benchmark solvers in `cli_common.py`; they are not CLI flags or model settings in `config.json`.

## Troubleshooting

| Symptom | What to inspect |
| --- | --- |
| Import error for `resource`, or missing Unix process APIs | Use Linux with Python 3.10 |
| `No API keys ... found` | Exact URL in `config.json`, environment-variable name, nonempty `.env` value |
| Authentication failure | Correct key for the selected provider and a compatible endpoint |
| Rate limits or exhausted keys | Key queue, free quota, stderr and per-step retry metrics |
| Docker access failure | Daemon availability and permissions from the agent's own environment |
| Container setup failure | Image availability, Python/venv support, package-index access, stderr |
| Empty or rejected patch | Changes must affect tracked, unstaged files; inspect `get_patch()` |
| Sandbox session closed after timeout | Create a new session; state from the terminated worker is lost |
| First agent turn stops with `UnboundLocalError` | In `Orchestrator.run`, `current_step_metric` is accessed before its first assignment |

The last item is a known issue in the current source. This documentation change does not repair the agent loop or claim a successful end-to-end benchmark. Fixing that execution path is necessary before collecting meaningful results.
