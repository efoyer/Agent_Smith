# Agent loop, model responses, and metrics

[Project README](../../README.md) · [Documentation index](../README.md)

## Loop ownership

[`Orchestrator.run()`](../../src/orchestrator/orchestrator.py) implements the shared agent loop. `Agent.mbpp` and `Agent.swebench` select the prompt, while the root CLI solvers select tool servers and budgets. `max_iter` is an argument of the loop; the benchmark CLIs do not expose a `--max-iterations` flag.

The overall workflow is:

```text
validated task
    -> benchmark prompt + dynamic sandbox manual
    -> LLM response
    -> response normalization
    -> Python execution in the persistent worker
    -> tool output / stdout / stderr / execution error
    -> conversation update and next model turn
    -> final submission or termination
    -> SolutionOutput
```

This describes the implemented control flow. The current source has execution issues listed below that must be resolved before treating it as a validated end-to-end pipeline.

## Prompts and tool exposure

The MBPP system prompt asks the model to preserve the expected function signature, use the standard library, test the candidate, and submit raw Python source through `final_answer`.

The SWE-bench prompt asks it to inspect the repository, reproduce the issue, apply a focused fix to tracked files, run tests, and submit a Git diff. The CLI also adds task-specific instructions to verify the solution; for SWE-bench it explicitly requests `run_tests()` and `final_answer(get_patch())`.

The effective system message combines the benchmark prompt and `session.manual`. The manual contains the active import/file policy and tool descriptions generated from the connected MCP server. [`build_session_tools()`](../../src/AVAILABLE_TOOLS.py) combines local `run_python_code` and `final_answer` schemas with that server's discovered tool schemas.

The model can therefore request a single named tool or send a Python program through `run_python_code`. Both execution routes ultimately pass through `SandboxSession.run()`.

## Response normalization

[`HttpLLMClient`](../../src/orchestrator/client/http_client.py) uses `chat.completions` with the configured model and endpoint. It initially attempts native function calling and can fall back to textual tool instructions when native tools are rejected.

| Response form | Current normalization |
| --- | --- |
| Native API tool calls | Decode function arguments from JSON into `ToolCall` records |
| JSON objects with `name` or nested `function` | Read `arguments` or `parameters`, including JSON objects inside textual wrappers |
| Hermes-style `<tool_call>{...}</tool_call>` | Extract the JSON tool call and remove surrounding wrapper text |
| Selected `<function=...>` / `(function=...)` forms | Extract a function name and simple attribute-style arguments |
| Fenced Python blocks | Convert to `run_python_code(code=...)` calls |
| Unlabelled fenced blocks | Accept as Python only when `ast.parse()` succeeds |
| Plain prose without an extracted action | Return no tool calls; the orchestrator adds corrective feedback |

This parser is not a general XML interpreter. Nested Anthropic-style `<parameter>` bodies and ReAct `Action` / `Action Input` syntax do not have dedicated parsers. Their presence in the subject's examples does not mean every variant is implemented here.

For a Python entry, the orchestrator executes the `code` value directly. For an ordinary named call it constructs Python equivalent to:

```python
print(read_file(filepath="/testbed/example.py", start_line=1, end_line=20))
```

Malformed native JSON arguments produce an unsuccessful tool-call record with an error message. Some API errors containing `failed_generation` can be recovered as tool calls. The textual fallback sends closing-tag stop sequences to reduce continued generation after an action.

## Observations and persistent state

`SandboxSession` preserves the worker namespace across entries. A model can store a tool response, parse it later, define a helper, or run several tool calls in one entry:

```python
import json
candidate = "def add(a, b):\n    return a + b\n"
tests = ["assert add(2, 3) == 5"]
report = json.loads(run_tests(code=candidate, test_list=tests))
print(report)
```

The worker captures printed output and errors. The orchestrator converts the execution response into a tool observation and adds it to the conversation. Printing a value matters: evaluating an expression alone is not an interactive display operation inside the worker's `exec()` entry.

Restrictions, malformed code, tool failures, truncation markers, and timeout errors form part of the model's feedback. A worker timeout closes the session, so its state cannot be reused afterward.

## Submission and termination

`final_answer()` is injected into the sandbox namespace. It raises an internal control-flow exception that ends the current entry and returns a `final_answer` field to the supervisor. This function remains available regardless of the MCP server.

Conceptually, submission is:

```python
# MBPP
final_answer(candidate)

# SWE-bench
final_answer(get_patch())
```

The model-facing tool schema uses `{"code": "..."}` as its submission argument. The Python callable receives that value inside the sandbox. A submission is the agent's claim of completion; the external evaluator still runs the benchmark checks.

Other termination conditions include iteration exhaustion, input-budget checks, provider failure, sandbox failure, and the watchdog deadline. The CLI turns ordinary solver exceptions into a failure output when task loading and output preparation have succeeded.

## Budgets

| Budget | MBPP | SWE-bench |
| --- | --- | --- |
| Model turns | 10 | 30 |
| Cumulative input tokens | 6,000 | 300,000 |
| Cumulative output tokens | 1,500 | 10,000 |
| CLI task deadline | 120 s | 900 s |

The CLI reserves 2 seconds for result writing. SWE-bench also reserves up to 20 seconds for Docker cleanup. The remaining time is passed to the orchestrator after setup.

The loop estimates the next conversation's token count before a request and tracks remaining budgets using provider-reported usage. Output budgets are sent as `max_tokens`. These mechanisms need validation against provider behavior: estimates are approximate, and the source's current output guard is faulty. The subject counts cumulative tokens, including reasoning tokens, so provider-specific accounting must be checked before reporting compliance.

## API keys and retries

`KeyManager` stores `(available_at, key)` pairs in a priority queue. Keys become available again after a cooldown; an invalid key can be removed. If all keys are cooling down or no key remains, the manager raises an explicit error.

The HTTP client attempts native-to-text fallback and has a bounded retry loop. Depending on status and queue size, it waits on rate limiting, rotates a key with a cooldown, or removes an unauthorized key. Provider switching is explicit through CLI arguments; there is no automatic cross-provider failover.

## Metrics and output provenance

[`StepMetrics`](../../src/model.py) defines:

| Fields | Meaning |
| --- | --- |
| `step` | One-based model-turn index |
| `input_tokens`, `output_tokens` | Usage reported for that turn |
| `request_time_ms` | Time around the HTTP client's generation call |
| `timestamp`, `api_url`, `model_name` | When and where the turn was generated |
| `llm_output` | Text retained from the model response |
| `sandbox_input`, `sandbox_output` | Recorded Python and execution response |
| `retries` | Retry count reported by the client |

`SolutionOutput` aggregates steps into `iterations`, `total_requests`, input/output token totals, and total execution time. It also includes the task identity, benchmark, solution, effective system prompt, optional error, and timestamp. The CLI updates total wall-clock time after solver cleanup.

Inspect traces when interpreting these numbers. In the current client, normalized text can replace or remove the original tool-call text, and not every failed request path has full usage data. Aggregated metrics are therefore not independent proof that all network attempts or reasoning tokens were accounted for.

## Current implementation limitations

These points describe the checked-in source, not hypothetical benchmark results:

- `current_step_metric.output_tokens` is read before `current_step_metric` is assigned on the first turn. This can end the run with `UnboundLocalError` before a step is recorded.
- That output-budget guard also compares the current turn's output to a small fraction of the total budget, rather than correctly checking the remaining cumulative budget.
- The branch handling a swallowed native tool call invokes `_call_prompt_fallback` without its required `attempts` argument.
- Completion detection currently requires the outer tool-call name to be `final_answer`. Calling `final_answer()` from inside `run_python_code` returns a captured answer from the sandbox, but that branch does not mark the orchestrator result as solved.
- Some required response formats and feedback cases are only partially covered, as described above.

These issues should be corrected and exercised with real tasks before collecting further results from this source version. The [benchmark report](../../BENCHMARK_REPORT.md) analyzes historical artifacts whose agent source revision is not recorded. The documentation does not modify runtime code.
