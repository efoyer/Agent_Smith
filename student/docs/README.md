# Agent Smith documentation

[Back to the project README](../README.md)

The root README contains the overview and the sections required by the subject. These guides expand the implementation, usage, and evaluation details.

| Guide | Contents |
| --- | --- |
| [Installation and configuration](installation/README.md) | Linux setup, Python 3.10, uv, credentials, provider URLs, CLI arguments, troubleshooting |
| [System architecture](architecture/README.md) | Repository structure, process boundaries, MBPP/SWE-bench data flow, configuration ownership |
| [Agent loop](agent-loop/README.md) | Prompts, model response normalization, execution feedback, termination, budgets, metrics |
| [Sandbox](sandbox/README.md) | REPL, JSON configuration, persistent worker, security mechanisms, MCP discovery, limitations |
| [MCP tools](tools/README.md) | Tool signatures, output formats, resources, prompts, stdio/HTTP transports, Docker images |
| [Evaluation](evaluation/README.md) | Task schemas, local examples, output contract, moulinette, limits, reproducible comparisons |
| [Benchmark report](../BENCHMARK_REPORT.md) | Analysis of 15 saved runs and their moulinette verdicts across five models and two providers, reliability, intermediary metrics, conclusions, and the missing ablation comparisons |

For a first run, follow installation, try the sandbox without an LLM, then run an MBPP task. For implementation work, read the architecture and agent-loop guides before changing the sandbox or tools.

Commands assume Linux and the repository root unless another working directory is stated. `MODEL_ID`, example keys, and example paths must be replaced with values from your own environment.
