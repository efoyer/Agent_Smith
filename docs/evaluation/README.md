# Evaluation and benchmark methodology

[Project README](../../README.md) · [Documentation index](../README.md) · [Benchmark report](../../BENCHMARK_REPORT.md)

## MBPP input

`MBPPTaskInput` in [`src/model.py`](../../src/model.py) requires `task_id`, `task_definition`, and `function_definition`. `test_imports` and `test_list` default to empty lists.

For a local smoke task, save this as `../cache/mbpp_task.json`, creating the parent directory first:

```json
{
  "task_id": 1,
  "task_definition": "Write a function that returns the square of an integer.",
  "function_definition": "def square(x):",
  "test_imports": [],
  "test_list": [
    "assert square(0) == 0",
    "assert square(3) == 9",
    "assert square(-4) == 16"
  ]
}
```

This is a documentation example, not a claim about an official dataset task. Run it with a model and provider you configured:

```bash
uv run python -m agent_mbpp --task-file ../cache/mbpp_task.json --output ../cache/mbpp_solution.json --model-name "MODEL_ID" --provider-url "https://openrouter.ai/api/v1"
```

Fix the [known agent-loop issues](../agent-loop/README.md#current-implementation-limitations) before expecting a complete run. The example provides an input format, not recorded execution evidence.

## SWE-bench input

`SWEBenchTaskInput` contains:

| Field | Required | Meaning |
| --- | --- | --- |
| `instance_id` | Yes | Unique benchmark task identifier |
| `problem_statement` | Yes | Issue or requested behavior to address |
| `docker_image` | Yes | Task image containing the repository/environment |
| `eval_script` | Yes | Bash script used to evaluate the patch |
| `hints_text` | No | Optional hints; defaults to an empty string |
| `repo` | No | Repository name; defaults to an empty string |

Use tasks exported by the moulinette so the image, repository, and evaluation script match. The CLI writes `eval_script` into the container and its `run_tests()` tool invokes that script.

## Common output contract

Both agents serialize `SolutionOutput`:

| Field | Meaning |
| --- | --- |
| `task_id` | MBPP numeric ID converted to a string, or SWE-bench instance ID |
| `benchmark` | `mbpp` or `swebench` |
| `success` | Whether the agent submitted a solution |
| `solution` | Python source for MBPP; unified Git diff for SWE-bench |
| `iterations` | Number of recorded agent steps |
| `total_requests` | Sum of `1 + retries` across recorded steps |
| `total_input_tokens`, `total_output_tokens` | Sum of recorded per-step usage |
| `total_time_seconds` | Wall-clock time measured by the CLI through solver cleanup |
| `steps` | Per-step usage, timing, endpoint/model identity, model text, execution input/output, retries |
| `system_prompt` | Benchmark prompt plus dynamic sandbox manual |
| `error` | Failure diagnostic, or `null` |
| `timestamp` | ISO-format creation timestamp |

Every step should make the execution understandable: what the model returned, what Python ran, what the sandbox observed, and which endpoint/model was involved. See the [metrics discussion](../agent-loop/README.md#metrics-and-output-provenance) for current fidelity limitations.

`success=True` is not an externally validated pass. A submitted function can fail hidden tests; a patch can fail to apply or fail evaluation. Keep the agent's status and the evaluator's verdict separate in the benchmark report.

An ordinary solver failure can still produce a valid JSON result with `success=False`, an empty solution, and an error. When the CLI cannot recover an agent result, it uses zero counters and explicitly reports that per-step usage is unavailable. Those zeros are not evidence that no provider request occurred.

## Moulinette workflow

The moulinette is external to this repository. The following paths assume these sibling directories:

```text
workspace/
├── Agent_Smith/
├── moulinette/
└── cache/
```

Create the shared output directory from `workspace/`:

```bash
mkdir -p cache
```

Then, from `workspace/moulinette/`, export a task:

```bash
uv run moulinette_eval dump mbpp --output ../cache/mbpp_task.json
```

From `workspace/Agent_Smith/`, run the agent:

```bash
uv run python -m agent_mbpp --task-file ../cache/mbpp_task.json --output ../cache/mbpp_solution.json --model-name "MODEL_ID" --provider-url "https://openrouter.ai/api/v1"
```

Back in `workspace/moulinette/`, validate:

```bash
uv run moulinette_eval validate mbpp ../cache/mbpp_task.json ../cache/mbpp_solution.json
```

For SWE-bench, use the same three steps with the `swebench` selector, `agent_swebench`, and distinct task/solution filenames. Dumping tasks, running models, and validating solutions happen in their respective projects' uv environments.

The subject also defines external exam scripts with this interface:

```bash
./exam_mbpp.sh --student-path ./Agent_Smith --moulinette-path ./moulinette --env-file /absolute/path/to/.env
./exam_swebench.sh --student-path ./Agent_Smith --moulinette-path ./moulinette --env-file /absolute/path/to/.env
./exam_sandbox.sh --student-path ./Agent_Smith --moulinette-path ./moulinette --env-file /absolute/path/to/.env
```

These examples assume the scripts and sibling directories are in the current working directory. Adjust paths to the actual evaluation distribution. The scripts are not shipped by Agent Smith.

## Limits and pass criteria

| Requirement | MBPP | SWE-bench |
| --- | --- | --- |
| Random tasks during examination | 5 | 3 |
| Required successful tasks | At least 4 | At least 2 |
| Maximum agent iterations per task | 10 | 30 |
| Cumulative input tokens per task | 6,000 | 300,000 |
| Cumulative output tokens per task | 1,500 | 10,000 |
| Overall timeout per task | 120 seconds | 900 seconds |

The token limits cover all iterations, including reasoning tokens. The external infrastructure enforces deadlines and can terminate the process tree. Cleanup must be planned within the SWE-bench budget; a forced kill cannot execute a `finally` block.

Failed exam tasks are not re-run. Internal provider-call retries are allowed and must be recorded. Passing also requires independent mandatory-tool checks and all sandbox security checks: import/builtin restrictions, no worker network access, file-root enforcement, timeout, memory behavior, and MCP support.

The subject's external evaluation artifacts use:

```text
evaluations/<EVAL_TYPE>/<YYYY-MM-DD_HH-MM-SS>/<task_id>/
├── task.json
├── solution.json
├── stdout.log
└── stderr.log
```

This is the external evaluation layout, distinct from the CLI's `agent_logs/` diagnostics.

## Model comparison protocol

The subject requires a real [`BENCHMARK_REPORT.md`](../../BENCHMARK_REPORT.md) at the repository root comparing at least **five models**, across **two providers**, on the **same set of at least three SWE-bench tasks**. This means at least 15 model/task combinations before an ablation comparison.

### Fix the experimental setup

Record the Git revision, environment, task files and image references, model identifiers, provider URLs, prompts, tool set, budgets, and run dates. Choose the common task set before comparing models and explain the choice. The subject suggests `sympy__sympy-14711`, `sympy__sympy-13480`, and `pydata__xarray-4629` as initial debugging tasks; using them is optional and does not constitute results.

Use the same configuration across the model comparison. If quotas force runs at different times, record those conditions rather than quietly replacing the failed or unavailable runs. Prepare additional providers if needed, while respecting the subject's free-tier conditions.

### Collect each run

For every model/task combination, retain the actual `solution.json` and evaluator verdict. The report must include:

- Externally validated Pass/Fail.
- Iterations used.
- Total input and output tokens.
- Wall-clock duration.
- A relative link to the supporting solution file.

Use a separate path per provider/model/task/run so later experiments do not overwrite evidence. Keep failures and unavailable runs visible. Distinguish a model's unsuccessful solution from a provider or setup failure.

### Measure provider reliability

For each model/provider, summarize average response time per request, retry count, and observed availability. `request_time_ms` wraps the generation call and can include retry waits; dividing only successful step durations does not necessarily measure the latency of each underlying HTTP attempt. Explain the denominator and missing data.

If a run stops before step metrics are written, use stderr and session logs to establish what is known. Do not infer missing token usage from a zero-filled failure output.

### Inspect intermediary metrics

Select at least two of the subject's metrics and measure them from the recorded traces:

| Metric | How to identify it |
| --- | --- |
| Exploration efficiency | First step that reads or edits a file appearing in the final patch |
| Partial progress | First step where the observed test-failure count decreases compared with a recorded baseline |
| Submission discipline | Difference between the first passing-test step and the final submission step; zero means submission in the same step |

Use `N/A` with an explanation if a run never edits a final-patch file, establishes no comparable test baseline, or never gets passing tests. Manual trace inspection is allowed by the subject. A consistent measurement is more useful than an unsupported precise number.

### Run an ablation

Change one aspect of the agent, such as the prompt, tool set, or a parameter. Compare before and after using the **same model and tasks**. Preserve both configurations and evidence. Report changes in correctness, iterations, tokens, duration, and exploration behavior; a single successful example does not prove the change generalizes.

### Analyze and retain evidence

Explain the final model choice using the collected data. Consider solve rate, iteration discipline, token consumption, latency, and provider reliability. State sample-size and availability limitations, and explain why any models are discarded.

The subject requires the backing solution JSON files in the repository for the report. Retain this selected benchmark evidence while keeping unrelated generated outputs, Docker images, model weights, and credentials out of the submission. Review traces for secrets before committing them.

## Results and analysis

The [benchmark report](../../BENCHMARK_REPORT.md) analyzes the 15 retained SWE-bench runs: five models, two API providers, and the same three SymPy tasks. The [project README](../../README.md#benchmark-results-and-analysis) summarizes their measured usage, agent completions, and validated solves. Each run has a sibling moulinette `stdout.txt`: the final results pass 11/15 solutions and mark all 15 metric checks `VALID`. Match its task identity and counters to the solution JSON, and use the final `Overall` verdict for Pass/Fail. Keep evaluator `Runtime` separate from agent wall-clock time, and do not use post-submission evaluation output to infer an in-agent first-passing iteration. A controlled same-model, same-task ablation remains to be run. Consult the report for evidence links and the exact missing comparisons.

## Local verification scope

The committed test suite can be run with:

```bash
uv run python -m unittest discover -s tests -v
```

It focuses on SWE-bench symbol-search behavior. Full project validation additionally requires real agent runs, MCP checks over both transports, sandbox security checks, Docker cleanup checks, external solution validation, and measured model comparisons. The retained benchmark traces cover historical runs; they do not establish that all of these checks pass on the current source.
