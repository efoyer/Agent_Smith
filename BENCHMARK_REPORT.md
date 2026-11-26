# SWE-bench benchmark report

[Project README](README.md) · [Benchmark methodology](docs/evaluation/README.md#model-comparison-protocol)

This report covers **25 recorded runs across nine models, three API providers (OpenRouter, Google, and Groq), and the same three SymPy tasks** under `agent_logs/Agent.swebench/`. Solution and session timestamps span November 19–21, 2026 (original five models: 15 completed runs) and November 26, 2026 (four newly evaluated models: 2 completed runs and 8 unfinished runs; 2 tasks for `GPT-OSS-120B` were not run). Every measurement below comes from the retained JSON files, sibling session logs, or moulinette validation outputs in `stdout.txt`; aggregates are calculated from those measurements. No new benchmark was run to write this report.

**Correctness and completion evidence:**

- **17 completed runs** (the 15 original runs plus `Nemotron-3.5` on `sympy__sympy-13480` and `sympy__sympy-18189`) have a `swebench_solution.json` and a retained moulinette `stdout.txt`. Its `FINAL RESULT` block provides separate `Correctness`, `Metrics`, and `Overall` verdicts. The moulinette validates **12/17 completed solutions** and reports **17/17 metric checks VALID**. The JSON `success` field remains the agent's completion claim, recorded separately from the evaluator verdict.
- **8 unfinished runs** (`Nemotron-3.5-20916`, `GPT-OSS-120B-13480`, all three `GPT-OSS-20B` runs, and all three `Qwen3.8-27B` runs) terminated inside the orchestrator before writing `swebench_solution.json` or running the moulinette. All 8 failures are **token-window / rate-limit failures**: one cumulative output-token budget exhaustion (`10,000` tokens on OpenRouter for `Nemotron-3.5-20916`) and seven Groq `on_demand` per-minute token-window failures (`7,000` ITPM for `Qwen3.8-27B`, `8,000` TPM for `GPT-OSS-120B` and `GPT-OSS-20B`), surfacing as `AllKeysExhaustedError` after repeated `HTTP 429` responses or `HTTP 413 Payload Too Large` when a single turn exceeded the window. Their per-turn tokens, HTTP attempts, and trace actions are extracted directly from the retained `.log` files.
- **2 not-run cells:** `GPT-OSS-120B` was not run on `sympy__sympy-18189` or `sympy__sympy-20916` after `sympy__sympy-13480` hit Groq's 8,000 TPM ceiling.

The format follows the six required sections in subject V.7. The controlled ablation is still missing; Section 5 specifies the remaining runs.

- [1. Setup](#1-setup)
- [2. Results table](#2-results-table)
- [3. Provider reliability](#3-provider-reliability)
- [4. Intermediary metrics](#4-intermediary-metrics)
- [5. Ablation study](#5-ablation-study)
- [6. Conclusions](#6-conclusions)
- [Backing files verification](#backing-files-verification)

## 1. Setup

### Models and providers

For the 17 completed runs, the `model_name` and `api_url` strings below match `steps[]` in each `swebench_solution.json` (these fields are not top-level solution fields). For the 3 models with only unfinished runs (`GPT-OSS-120B`, `GPT-OSS-20B`, and `Qwen3.8-27B`), all of which use **Groq** as their provider, no `swebench_solution.json` was written; their exact model identifiers and endpoint (`https://api.groq.com/openai/v1/chat/completions`, corresponding to `https://api.groq.com/openai/v1` in [`config.json`](config.json)) are verified from the `POST` request lines and error payloads in their session `.log` files. “Provider” here means the API service receiving the requests; OpenRouter's downstream inference provider is not identified by these fields.

| Report alias | Exact `model_name` | API provider | Exact `api_url` | Coverage |
| --- | --- | --- | --- | --- |
| ERNIE | `baidu/ernie-5.5-flash-preview:free` | OpenRouter | `https://openrouter.ai/api/v1` | 3 completed |
| Gemini | `gemini-3.1-flash-lite` | Google | `https://generativelanguage.googleapis.com/v1beta/openai` | 3 completed |
| Gemma | `gemma-4-26b-a4b-it` | Google | `https://generativelanguage.googleapis.com/v1beta/openai` | 3 completed |
| GPT-OSS-120B | `openai/gpt-oss-120b` | Groq | `https://api.groq.com/openai/v1` | 1 unfinished (`13480`), 2 not run |
| GPT-OSS-20B | `openai/gpt-oss-20b` | Groq | `https://api.groq.com/openai/v1` | 3 unfinished |
| Ling | `inclusionai/ling-3.2-flash:free` | OpenRouter | `https://openrouter.ai/api/v1` | 3 completed |
| Nemotron | `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter | `https://openrouter.ai/api/v1` | 3 completed |
| Nemotron-3.5 | `nvidia/nemotron-3.5-lightning:free` | OpenRouter | `https://openrouter.ai/api/v1` | 2 completed (`13480`, `18189`), 1 unfinished (`20916`) |
| Qwen3.8-27B | `qwen/qwen3.8-27b` | Groq | `https://api.groq.com/openai/v1` | 3 unfinished |

### Tasks and selection rationale

Each recorded run has a `swebench_task.json` copy (25 copies total across all model/task directories); the parsed task objects are identical across all 25 copies, including the problem, hints, Docker image, and evaluation script. All runs therefore use the same task inputs. The titles below are extracted verbatim from the first line of `problem_statement`; the explanations summarize that field.

| Exact `instance_id` | Exact `repo` | Problem title and summary | Task input |
| --- | --- | --- | --- |
| `sympy__sympy-13480` | `sympy/sympy` | .subs on coth(log(tan(x))) errors for certain integral values. Substituting certain integers into `coth(log(tan(x)))` raises `NameError` because the implementation references `cotm` instead of `cothm`. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/swebench_task.json) |
| `sympy__sympy-18189` | `sympy/sympy` | diophantine: incomplete results depending on syms order with permute=True. Changing the order of `syms` with `permute=True` changes the returned solutions: the issue shows the full set for `(m,n)` but only `{(3, 2)}` for `(n,m)`. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/swebench_task.json) |
| `sympy__sympy-20916` | `sympy/sympy` | pprint unicode does not format subscripts on Greek letters. Unicode pretty printing renders numeric subscripts for Latin symbol names but leaves digits unsubscripted on Greek names such as omega. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/swebench_task.json) |

The original task-selection decision is not recorded. A retrospective justification for this set is that it holds the repository constant while covering a name-resolution typo, recursive argument propagation, and Unicode parsing/printing. These are bounded fixes with concrete reproductions and task-specific evaluation scripts. This gives a useful comparison of tool use and execution discipline, but not broad SWE-bench coverage: all tasks come from SymPy, and `hints_text` includes substantial guidance (including the typo correction and a suggested patch). These runs must not be described as a random or representative SWE-bench sample.

The task files specify these Docker images:

| Task | Exact `docker_image` |
| --- | --- |
| `sympy__sympy-13480` | `swebench/sweb.eval.x86_64.sympy_1776_sympy-13480:latest` |
| `sympy__sympy-18189` | `swebench/sweb.eval.x86_64.sympy_1776_sympy-18189:latest` |
| `sympy__sympy-20916` | `swebench/sweb.eval.x86_64.sympy_1776_sympy-20916:latest` |

### Evaluation limits and provenance

The required SWE-bench hard limits are:

| Budget | Limit per task |
| --- | --- |
| Maximum iterations | 30 |
| Maximum input tokens | 300,000 |
| Maximum output tokens | 10,000 |
| Timeout | 900 seconds |

> Token limits are cumulative across all iterations of a single task (all Thought → Code → Observation cycles combined).

> Thinking/reasoning tokens (when used by reasoning models) count toward the limit just like all other tokens.

These are the evaluation contract, not budgets that reset at each request. All 17 saved aggregate counters satisfy the numeric limits, and all 17 moulinette outputs independently report `Metrics: VALID` against these same limits. Three completed runs explicitly confirm termination at 30 iterations; Gemini-20916 submits at iteration 30 without an iteration-limit error.

The 8 unfinished runs reveal two distinct token-window bottlenecks that prevent completion before reaching 30 iterations or submitting:

1. **Cumulative agent output-token budget (`10,000`):** `Nemotron-3.5-20916` consumed `4,768` output tokens in a single `edit_file` turn (turn 6) and `1,172` in turn 13, reaching `Remaining Output budget: 0` at turn 20 (`finish_reason='length'`, `output_tokens=12`) and raising `AgentLoopError: Agent loop stopped: output token budget exhausted (10000).`
2. **Groq `on_demand` per-minute token windows (`7,000` ITPM / `8,000` TPM):** Every Groq model hit tight per-minute token ceilings (`7,000` input tokens per minute for `qwen/qwen3.8-27b`; `8,000` tokens per minute for `openai/gpt-oss-120b` and `openai/gpt-oss-20b`). Because the SWE-bench system prompt, tool definitions, and accumulated file/test observations start at ~2,687–4,682 input tokens on turn 1 and exceed 6,000–10,000+ tokens within 2–6 turns, Groq either throttled every subsequent call with `HTTP 429` until `AllKeysExhaustedError` or rejected the request outright with `HTTP 413 Payload Too Large` (`Requested 10034` vs `Limit 7000` on `Qwen3.8-27B-13480`).

The solution files do not store the full launch command, effective token-budget parameters, a run-specific source revision, or a separate reasoning-token ledger. For the 8 unfinished runs, no `swebench_solution.json` exists, so `AgentTurn` token counts and `HTTP` status records in the `.log` file establish what occurred on completed turns; the final failed API attempt does not emit an `AgentTurn` entry and no missing usage is inferred. No monetary price is inferred.

The recorded prompts describe a Python sandbox with a 30-second code timeout and 512 MiB virtual memory, and MCP calls with a separate 120-second timeout. These tool limits are distinct from the 900-second task budget. Runs also encounter different interpreter/dependency problems and API retry waits. Prompt differences and observed retry policy changes (`20s` vs `10s` vs `6s`) are documented in Section 5; this is not a perfectly controlled comparison.

## 2. Results table

For completed runs, Pass/Fail is taken from the moulinette's final `Overall` verdict in each sibling `stdout.txt`. In all 17 completed artifacts, `Overall` agrees with `Correctness` because every completed run has `Metrics: VALID`. The agent's top-level JSON `success` is a separate column. `iterations`, token totals, elapsed time, and `error` are copied from the solution JSON; wall-clock values retain the stored numeric precision. `null` means JSON null.

For the **8 unfinished runs** (marked `Unfinished` in Pass/Fail), no `swebench_solution.json` or moulinette `stdout.txt` exists. Their rows report the count of completed `AgentTurn` records from the session `.log`, the sum of `input_tokens` and `output_tokens` across those logged turns (excluding the final aborted API call), the log timestamp span (`first_ts` to `last_ts`, labeled `log span` because it excludes pre-log container startup and post-error cleanup), and the exact traceback exception from the `.log`.

| Run / evidence | Moulinette Pass/Fail | Agent `success` | Iterations / turns | Input tokens | Output tokens | Wall-clock (s) | Exact `error` | Budget / window observation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [ERNIE-13480](#evidence-ernie-13480) | Pass | `true` | 11 | 78164 | 1452 | 135.63869541199892 | `null` | Within recorded limits |
| [ERNIE-18189](#evidence-ernie-18189) | Pass | `true` | 10 | 70031 | 2298 | 134.85306995300016 | `null` | Within recorded limits |
| [ERNIE-20916](#evidence-ernie-20916) | Pass | `true` | 8 | 71807 | 3892 | 123.99891602699972 | `null` | Within recorded limits |
| [Gemini-13480](#evidence-gemini-13480) | Pass | `true` | 25 | 209531 | 1851 | 285.043364000001 | `null` | Within recorded limits |
| [Gemini-18189](#evidence-gemini-18189) | Pass | `true` | 14 | 123866 | 2038 | 539.9997974069993 | `null` | Within recorded limits |
| [Gemini-20916](#evidence-gemini-20916) | Fail | `true` | 30 | 284591 | 3895 | 223.1276139290003 | `null` | At iteration ceiling; submitted |
| [Gemma-13480](#evidence-gemma-13480) | Pass | `true` | 18 | 150378 | 960 | 798.822076342 | `null` | Within recorded limits |
| [Gemma-18189](#evidence-gemma-18189) | Pass | `true` | 13 | 122411 | 1171 | 462.84228663500016 | `null` | Within recorded limits |
| [Gemma-20916](#evidence-gemma-20916) | Fail | `false` | 30 | 248707 | 2308 | 845.0326803710004 | `Max iter reached (30). Partial solution outputted.` | Max iter reached |
| [GPT-OSS-120B-13480](#evidence-gpt-oss-120b-13480) | Unfinished | N/A (no JSON) | 3 (logged turns) | 11404 (logged) | 174 (logged) | 40.689 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq TPM limit (8,000; Used 3,320, Req 6,510) |
| GPT-OSS-120B-18189 | Not run | N/A | N/A | N/A | N/A | N/A | Not run | Omitted after 13480 hit Groq TPM ceiling |
| GPT-OSS-120B-20916 | Not run | N/A | N/A | N/A | N/A | N/A | Not run | Omitted after 13480 hit Groq TPM ceiling |
| [GPT-OSS-20B-13480](#evidence-gpt-oss-20b-13480) | Unfinished | N/A (no JSON) | 6 (logged turns) | 18980 (logged) | 374 (logged) | 65.844 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq TPM limit (8,000; Used 5,252, Req 4,497) |
| [GPT-OSS-20B-18189](#evidence-gpt-oss-20b-18189) | Unfinished | N/A (no JSON) | 3 (logged turns) | 14125 (logged) | 207 (logged) | 40.377 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq TPM limit (8,000; Used 3,937, Req 6,618) |
| [GPT-OSS-20B-20916](#evidence-gpt-oss-20b-20916) | Unfinished | N/A (no JSON) | 6 (logged turns) | 23941 (logged) | 298 (logged) | 90.905 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq TPM limit (8,000; Used 3,232, Req 6,608) |
| [Ling-13480](#evidence-ling-13480) | Pass | `true` | 12 | 113547 | 2339 | 422.64265173299987 | `null` | Within recorded limits |
| [Ling-18189](#evidence-ling-18189) | Pass | `true` | 11 | 82652 | 1637 | 613.270102769 | `null` | Within recorded limits |
| [Ling-20916](#evidence-ling-20916) | Pass | `true` | 16 | 170540 | 6968 | 558.3834469150006 | `null` | Within recorded limits |
| [Nemotron-13480](#evidence-nemotron-13480) | Fail | `false` | 30 | 234006 | 2912 | 196.71068257299976 | `Max iter reached (30). Partial solution outputted.` | Max iter reached |
| [Nemotron-18189](#evidence-nemotron-18189) | Pass | `true` | 28 | 281349 | 4824 | 212.1817275149997 | `null` | Within recorded limits |
| [Nemotron-20916](#evidence-nemotron-20916) | Fail | `false` | 30 | 288005 | 9538 | 215.96035276400016 | `Max iter reached (30). Partial solution outputted.` | Max iter reached |
| [Nemotron-3.5-13480](#evidence-nemotron-3.5-13480) | Pass | `true` | 7 | 45120 | 893 | 47.01432607099923 | `null` | Within recorded limits |
| [Nemotron-3.5-18189](#evidence-nemotron-3.5-18189) | Fail | `true` | 26 | 237858 | 3875 | 248.21573644199816 | `null` | Within limits; malformed manual patch |
| [Nemotron-3.5-20916](#evidence-nemotron-3.5-20916) | Unfinished | N/A (no JSON) | 20 (logged turns) | 203274 (logged) | 10000 (logged) | 97.788 (log span) | `AgentLoopError: Agent loop stopped: output token budget exhausted (10000).` | Output budget exhausted (10,000) |
| [Qwen3.8-27B-13480](#evidence-qwen3.8-27b-13480) | Unfinished | N/A (no JSON) | 3 (logged turns) | 15849 (logged) | 186 (logged) | 90.403 (log span) | `APIStatusError: Error code: 413 - Request too large ... on input tokens per minute (ITPM): Limit 7000, Requested 10034` | Single request > Groq ITPM limit (7,000) |
| [Qwen3.8-27B-18189](#evidence-qwen3.8-27b-18189) | Unfinished | N/A (no JSON) | 2 (logged turns) | 10190 (logged) | 190 (logged) | 39.972 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq ITPM limit (7,000; Used 3,199, Req 5,696) |
| [Qwen3.8-27B-20916](#evidence-qwen3.8-27b-20916) | Unfinished | N/A (no JSON) | 2 (logged turns) | 10688 (logged) | 180 (logged) | 41.360 (log span) | `AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.` | Groq ITPM limit (7,000; Used 3,947, Req 6,621) |

### Aggregates over the same three tasks

Totals include failed and unfinished recorded runs; unfinished runs count as non-passing (`0` validated solves, `0` agent completions). Validated solve rate is `count(moulinette Overall == PASSED) / 3`; agent completion is `count(success == true) / 3`. Derived percentages are rounded to two decimal places and total times to three. Where a model has unfinished runs, the wall-clock column notes whether the duration comes from JSON `total_time_seconds`, log spans, or both (and `GPT-OSS-120B` covers only its single recorded task).

| Model | API provider | Moulinette solve rate | Agent completion | Iterations / logged turns | Input tokens total | Output tokens total | Wall-clock / log span total (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ERNIE | OpenRouter | 3/3 (100.00%) | 3/3 (100.00%) | 29 | 220002 | 7642 | 394.491 (JSON) |
| Gemini | Google | 2/3 (66.67%) | 3/3 (100.00%) | 69 | 617988 | 7784 | 1048.171 (JSON) |
| Gemma | Google | 2/3 (66.67%) | 2/3 (66.67%) | 61 | 521496 | 4439 | 2106.697 (JSON) |
| GPT-OSS-120B | Groq | 0/3 (0.00%) [1 run, 2 not run] | 0/3 (0.00%) | 3 (logged) | 11404 (logged) | 174 (logged) | 40.689 (log span, 1 run) |
| GPT-OSS-20B | Groq | 0/3 (0.00%) [3 unfinished] | 0/3 (0.00%) | 15 (logged) | 57046 (logged) | 879 (logged) | 197.126 (log span) |
| Ling | OpenRouter | 3/3 (100.00%) | 3/3 (100.00%) | 39 | 366739 | 10944 | 1594.296 (JSON) |
| Nemotron | OpenRouter | 1/3 (33.33%) | 1/3 (33.33%) | 88 | 803360 | 17274 | 624.853 (JSON) |
| Nemotron-3.5 | OpenRouter | 1/3 (33.33%) [2 completed, 1 unfinished] | 2/3 (66.67%) | 53 (33 JSON + 20 logged) | 486252 (282978 JSON + 203274 logged) | 14768 (4768 JSON + 10000 logged) | 295.230 (JSON, 2 runs) + 97.788 (log span, 20916) |
| Qwen3.8-27B | Groq | 0/3 (0.00%) [3 unfinished] | 0/3 (0.00%) | 7 (logged) | 36727 (logged) | 556 (logged) | 171.735 (log span) |

`Gemini-20916` and `Nemotron-3.5-18189` are the two runs whose `success=true` claim disagrees with the moulinette verdict. `Gemini-20916` reports a failed patch application (`Hunk #1 FAILED at 20`), a failing `test_super_sub` assertion for `w𝟙`, `RESOLVED_NO`, and `Overall: FAILED`. `Nemotron-3.5-18189` retrieved the exact valid diff via `get_patch()` at step 17 and verified the fix locally, but at step 26 manually re-typed the patch string into `final_answer()` instead of passing `get_patch()`—dropping one space of indentation on the `-`/`+` lines and leaving a literal `\n` sequence / missing trailing newline. The moulinette rejected the malformed patch (`patch: **** malformed patch at line 10`, `patch unexpectedly ends in middle of line`), ran the unpatched test suite (`42 passed, 1 failed, 1 skipped, 2 expected to fail`), and reported `RESOLVED_NO` and `Overall: FAILED`.

`Gemma-20916`, `Nemotron-13480`, and `Nemotron-20916` have empty submitted patches; the validator reports `Solution doesn't look like a git patch` and fails correctness. `Nemotron-18189` illustrates the opposite distinction: its local pytest runs contain failures, but the moulinette's task evaluation reports 43 passed, 1 skipped, 2 expected to fail, `RESOLVED_FULL`, and `Overall: PASSED`. Its task verdict is therefore Pass. `Nemotron-20916` reaches passing targeted local tests but never submits a patch, and is correctly counted as Fail. The 8 unfinished runs never reach `final_answer` or write a solution JSON, so they also yield zero validated passes.

### Moulinette validation details

For all 17 completed runs, `stdout.txt` is paired with `swebench_solution.json` in the same directory. Its `Task ID`, `Benchmark`, `Success claimed`, iteration count, and input/output totals match the solution JSON; its displayed task time matches `total_time_seconds` rounded to one decimal place. This verifies the available identity and counter correspondence. All 17 final metric verdicts are `VALID`; the final correctness and overall verdicts agree for all completed runs.

The evaluator's `Runtime` below is the separately recorded validation duration, **not the agent's wall-clock time** in the results table. `N/A` means the evaluator rejected the empty/non-patch solution before a test run, the run stopped before producing a solution, or the cell was not run. Test summaries are copied from the evaluator output, preserving its expected failures and skips.

| Run | Resolution status | Validation runtime (s) | Exact test summary |
| --- | --- | --- | --- |
| [ERNIE-13480](#evidence-ernie-13480) | `RESOLVED_FULL` | 7.2 | 45 passed, in 4.58 seconds |
| [ERNIE-18189](#evidence-ernie-18189) | `RESOLVED_FULL` | 21.1 | 43 passed, 1 skipped, 2 expected to fail, in 18.90 seconds |
| [ERNIE-20916](#evidence-ernie-20916) | `RESOLVED_FULL` | 2.5 | 2 passed, 1 expected to fail, in 0.06 seconds |
| [Gemini-13480](#evidence-gemini-13480) | `RESOLVED_FULL` | 5.6 | 45 passed, in 3.38 seconds |
| [Gemini-18189](#evidence-gemini-18189) | `RESOLVED_FULL` | 19.8 | 43 passed, 1 skipped, 2 expected to fail, in 17.50 seconds |
| [Gemini-20916](#evidence-gemini-20916) | `RESOLVED_NO` | 2.2 | 1 passed, 1 failed, 1 expected to fail, in 0.06 seconds |
| [Gemma-13480](#evidence-gemma-13480) | `RESOLVED_FULL` | 7.5 | 45 passed, in 4.84 seconds |
| [Gemma-18189](#evidence-gemma-18189) | `RESOLVED_FULL` | 20.9 | 43 passed, 1 skipped, 2 expected to fail, in 17.94 seconds |
| [Gemma-20916](#evidence-gemma-20916) | N/A | N/A | N/A — rejected before tests |
| [GPT-OSS-120B-13480](#evidence-gpt-oss-120b-13480) | N/A | N/A | N/A — unfinished (no solution submitted) |
| GPT-OSS-120B-18189 | N/A | N/A | N/A — not run |
| GPT-OSS-120B-20916 | N/A | N/A | N/A — not run |
| [GPT-OSS-20B-13480](#evidence-gpt-oss-20b-13480) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [GPT-OSS-20B-18189](#evidence-gpt-oss-20b-18189) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [GPT-OSS-20B-20916](#evidence-gpt-oss-20b-20916) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [Ling-13480](#evidence-ling-13480) | `RESOLVED_FULL` | 7.3 | 45 passed, in 4.96 seconds |
| [Ling-18189](#evidence-ling-18189) | `RESOLVED_FULL` | 19.8 | 43 passed, 1 skipped, 2 expected to fail, in 17.57 seconds |
| [Ling-20916](#evidence-ling-20916) | `RESOLVED_FULL` | 2.0 | 2 passed, 1 expected to fail, in 0.07 seconds |
| [Nemotron-13480](#evidence-nemotron-13480) | N/A | N/A | N/A — rejected before tests |
| [Nemotron-18189](#evidence-nemotron-18189) | `RESOLVED_FULL` | 18.2 | 43 passed, 1 skipped, 2 expected to fail, in 15.74 seconds |
| [Nemotron-20916](#evidence-nemotron-20916) | N/A | N/A | N/A — rejected before tests |
| [Nemotron-3.5-13480](#evidence-nemotron-3.5-13480) | `RESOLVED_FULL` | 6.0 | 45 passed, in 4.05 seconds |
| [Nemotron-3.5-18189](#evidence-nemotron-3.5-18189) | `RESOLVED_NO` | 22.6 | 42 passed, 1 failed, 1 skipped, 2 expected to fail, in 19.55 seconds |
| [Nemotron-3.5-20916](#evidence-nemotron-3.5-20916) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [Qwen3.8-27B-13480](#evidence-qwen3.8-27b-13480) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [Qwen3.8-27B-18189](#evidence-qwen3.8-27b-18189) | N/A | N/A | N/A — unfinished (no solution submitted) |
| [Qwen3.8-27B-20916](#evidence-qwen3.8-27b-20916) | N/A | N/A | N/A — unfinished (no solution submitted) |

These final validation summaries cannot identify the iteration at which the agent first passed tests. In particular, they do not fill gaps caused by truncated in-agent outputs in Section 4. They validate the submitted patch in a separate evaluation run.

## 3. Provider reliability

For completed JSON runs, the primary latency is `sum(steps[].request_time_ms) / count(steps)`. It measures a completed generation cycle, including retries, waiting, fallback, and key rotation inside that cycle. It is **not** the mean latency of an individual HTTP attempt. The amortized column divides the same summed duration by `sum(total_requests)` to expose that denominator; it also is not a directly timed per-attempt latency. Milliseconds are rounded to three decimal places.

Retries are `sum(steps[].retries)` in completed runs and non-200 `POST` attempts in unfinished logs. Availability is `completed_steps_or_turns / total_post_attempts`: the fraction of recorded `POST /chat/completions` attempts that yielded a completed generation step (excluding the initial `GET .../models` check present in the November 26 client runs). It does not require successful tool execution, useful output, or a correct patch. In every completed JSON run, `iterations == len(steps)` and `total_requests == sum(1 + retries)`, and the log HTTP counts independently reconcile with those totals. Because unfinished runs lack `swebench_solution.json`, `request_time_ms` is unavailable for `GPT-OSS-120B`, `GPT-OSS-20B`, `Qwen3.8-27B`, and `Nemotron-3.5-20916` (`Nemotron-3.5` latency averages are computed over its 2 completed runs: `33` steps and `43` requests).

| Model | API provider | Completed steps / turns | Total POST requests | Mean generation cycle (ms) | Amortized per attempt (ms) | Retries / non-200 POSTs | Observed availability |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ERNIE | OpenRouter | 29 | 47 | 11049.783 | 6817.951 | 18 | 29/47 (61.70%) |
| Gemini | Google | 69 | 87 | 13428.021 | 10649.810 | 18 | 69/87 (79.31%) |
| Gemma | Google | 61 | 222 | 31535.385 | 8665.128 | 161 | 61/222 (27.48%) |
| GPT-OSS-120B | Groq | 3 (logged) | 11 | N/A (no JSON) | N/A (no JSON) | 8 | 3/11 (27.27%) |
| GPT-OSS-20B | Groq | 15 (logged) | 52 | N/A (no JSON) | N/A (no JSON) | 37 | 15/52 (28.85%) |
| Ling | OpenRouter | 39 | 155 | 37347.258 | 9397.052 | 116 | 39/155 (25.16%) |
| Nemotron | OpenRouter | 88 | 99 | 4742.524 | 4215.577 | 11 | 88/99 (88.89%) |
| Nemotron-3.5 | OpenRouter | 53 (33 JSON + 20 logged) | 68 (43 JSON + 25 logged) | 2824.020 (33 JSON steps) | 2167.271 (43 JSON reqs) | 15 (10 JSON + 5 logged) | 53/68 (77.94%) [33/43 = 76.74% completed] |
| Qwen3.8-27B | Groq | 7 (logged) | 28 | N/A (no JSON) | N/A (no JSON) | 21 | 7/28 (25.00%) |

### HTTP errors observed in the session logs

Each HTTP attempt is counted once using only the canonical line matching `[INFO] HTTP Request: POST … "HTTP/… STATUS …"` in the sibling `.log` (excluding the initial `GET .../models` capability check in the November 26 runs). Repeated DEBUG response headers, exception messages, and WARNING retry lines are excluded from status counts to prevent double counting. The following error counts sum exactly to the retry/non-200 totals; HTTP 200 counts equal the completed steps/turns.

| Model | HTTP 200 | HTTP 400 | HTTP 401 | HTTP 413 | HTTP 429 | HTTP 503 | All non-200 attempts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ERNIE | 29 | 0 | 3 | 0 | 15 | 0 | 18 |
| Gemini | 69 | 3 | 0 | 0 | 0 | 15 | 18 |
| Gemma | 61 | 0 | 0 | 0 | 131 | 30 | 161 |
| GPT-OSS-120B | 3 | 0 | 0 | 0 | 8 | 0 | 8 |
| GPT-OSS-20B | 15 | 0 | 0 | 0 | 37 | 0 | 37 |
| Ling | 39 | 0 | 3 | 0 | 113 | 0 | 116 |
| Nemotron | 88 | 0 | 3 | 0 | 8 | 0 | 11 |
| Nemotron-3.5 | 53 | 0 | 3 | 0 | 12 | 0 | 15 |
| Qwen3.8-27B | 7 | 0 | 0 | 1 | 20 | 0 | 21 |

The Google Gemini logs show HTTP 400 triggering the native-tool-to-prompt fallback, plus HTTP 503 retries with 20-second waits. Gemma encounters both HTTP 429 and 503 with 10-second waits. The OpenRouter runs (`ERNIE`, `Ling`, `Nemotron`, `Nemotron-3.5`) each start with an HTTP 401 logged as `User not found` and key removal; HTTP 429 then drives waiting and key rotation (`20s` waits for `ERNIE`, `10s` for `Ling`/`Nemotron`, and `6s` for `Nemotron-3.5`, which consistently incurs 1 `401` and 4 `429`s before succeeding across all 3 runs).

The **Groq** runs (`GPT-OSS-120B`, `GPT-OSS-20B`, `Qwen3.8-27B`) expose a structural mismatch between Groq's `on_demand` tier token-per-minute windows and multi-turn SWE-bench trajectories:

- **Groq `on_demand` TPM/ITPM limits:** `openai/gpt-oss-120b` and `openai/gpt-oss-20b` are capped at **8,000 TPM** (total tokens per minute), while `qwen/qwen3.8-27b` is capped at **7,000 ITPM** (input tokens per minute).
- **429 rate-limit exhaustion:** Because each SWE-bench turn sends ~2,687–6,998 input tokens, two turns within a minute exceed the 7,000/8,000 window. Groq's 429 messages ask for `13.1s–30.6s` cooldowns (`Need more tokens? Upgrade to Dev Tier`), which exceeds the client's 6-second retry backoff (`3 × 6s` = 18s) and key rotation (`30s` cooldown), causing `AllKeysExhaustedError` after 2–6 turns in 6 of the 7 Groq runs.
- **413 single-request overflow:** On `Qwen3.8-27B-13480`, turn 3 (`run_tests`) expanded the conversation context so that the next request reached **10,034** input tokens—exceeding the **7,000 ITPM** ceiling in a single call. Groq returned `HTTP 413 Payload Too Large` (`Request too large ... Limit 7000, Requested 10034, please reduce your message size and try again`), which is non-retryable and immediately terminated the run.

Nemotron-3.5 achieves the shortest mean generation cycle among all models (`2,824.020 ms` across its 2 completed runs, amortized `2,167.271 ms`), faster than Nemotron (`4,742.524 ms`), while Nemotron still holds the highest attempt-level availability (`88.89%`). ERNIE completes all tasks with fewer steps than any other 3/3 model (`29`), making its total time lower despite a lower availability ratio than Gemini or Nemotron. No transport timeout or connection-error retry was identified in any run log, and no recorded run exceeds the 900-second task timeout.

## 4. Intermediary metrics

Every saved `steps[]` array in the 17 completed runs was inspected through `sandbox_input` and `sandbox_output`. Step numbers are one-based (`steps[step - 1]`). For the 8 unfinished runs, logged `AgentTurn` and `Sandbox response output` entries in the `.log` file were inspected using one-based turn numbers.

**Exploration:** first step/turn that exposes source text from a file present in the submitted patch, including a search/grep result; first edit is recorded separately. A directory listing or merely executing/importing the module does not count as reading source. For empty submitted patches and unfinished runs, the actual metric is unavailable; candidate-file observations are explicitly marked as proxies.

**Submission discipline:** the first retained, nonempty test-suite summary with no unexpected failures, then the `final_answer` step. Expected failures and skips do not invalidate that summary. Ad hoc reproductions, exit-code-only results, missing pytest, and zero-test runs are excluded. The gap is `final_answer_step - first_passing_suite_step - 1`: cycles strictly between those events, so immediate submission is zero. A first passing subset does not imply that broader tests or later edits are correct. Truncated output means “not observable,” not zero failures.

### Exploration and submission discipline for every run

| Run | First source read in submitted patch | First successful edit in submitted patch | First observable passing suite | `final_answer` step | Cycles between pass and submission |
| --- | --- | --- | --- | --- | --- |
| [ERNIE-13480](#evidence-ernie-13480) | 1 | 2 | 9 | 11 | 1 |
| [ERNIE-18189](#evidence-ernie-18189) | 1 | 2 | 8 | 10 | 1 |
| [ERNIE-20916](#evidence-ernie-20916) | 1 | 3 | 6 | 8 | 1 |
| [Gemini-13480](#evidence-gemini-13480) | 15 | 16 | 23 | 25 | 1 |
| [Gemini-18189](#evidence-gemini-18189) | 5 | 7 | 10 | 14 | 3 |
| [Gemini-20916](#evidence-gemini-20916) | 5 (search); 6 (read_file) | 11 | N/O | 30 | N/A |
| [Gemma-13480](#evidence-gemma-13480) | 2 | 14 | N/O | 18 | N/O |
| [Gemma-18189](#evidence-gemma-18189) | 6 | 9 | N/O | 13 | N/O |
| [Gemma-20916](#evidence-gemma-20916) | N/A; candidate 7 (grep), 9 (read_file) | N/A; candidate 12 | N/O | Absent | N/A |
| [GPT-OSS-120B-13480](#evidence-gpt-oss-120b-13480) | N/A; candidate 3 (search_code) | N/A | N/O | Absent (aborted after turn 3) | N/A |
| [GPT-OSS-20B-13480](#evidence-gpt-oss-20b-13480) | N/A; candidate 4 (read_file) | N/A | N/O | Absent (aborted after turn 6) | N/A |
| [GPT-OSS-20B-18189](#evidence-gpt-oss-20b-18189) | N/A; candidate 2 (read_file) | N/A; candidate 3 | N/O | Absent (aborted after turn 3) | N/A |
| [GPT-OSS-20B-20916](#evidence-gpt-oss-20b-20916) | N/A; candidate 6 (read_file) | N/A | N/O | Absent (aborted after turn 6) | N/A |
| [Ling-13480](#evidence-ling-13480) | 1 | 2 | 10 | 12 | 1 |
| [Ling-18189](#evidence-ling-18189) | 1 | 2 | 9 | 11 | 1 |
| [Ling-20916](#evidence-ling-20916) | 1 | 2 | 6 | 16 | 9 |
| [Nemotron-13480](#evidence-nemotron-13480) | N/A; candidate 1 | N/A; candidate 2 | N/O | Absent | N/A |
| [Nemotron-18189](#evidence-nemotron-18189) | 1 | 9 | N/O | 28 | N/A |
| [Nemotron-20916](#evidence-nemotron-20916) | N/A; candidate 5 | N/A; candidate 19 | 29 | Absent | N/A |
| [Nemotron-3.5-13480](#evidence-nemotron-3.5-13480) | 1 | 2 | N/O | 7 | N/O |
| [Nemotron-3.5-18189](#evidence-nemotron-3.5-18189) | 1 | 4 | N/O | 26 | N/A |
| [Nemotron-3.5-20916](#evidence-nemotron-3.5-20916) | N/A; candidate 4 (read_file) | N/A; candidate 6 | N/O | Absent (aborted at turn 20) | N/A |
| [Qwen3.8-27B-13480](#evidence-qwen3.8-27b-13480) | N/A; candidate 1 (read_file) | N/A; candidate 2 | N/O | Absent (aborted after turn 3) | N/A |
| [Qwen3.8-27B-18189](#evidence-qwen3.8-27b-18189) | N/A; candidate 1 (read_file) | N/A; candidate 2 | N/O | Absent (aborted after turn 2) | N/A |
| [Qwen3.8-27B-20916](#evidence-qwen3.8-27b-20916) | N/A; candidate 1 (read_file) | N/A; candidate 2 (invalid regex) | N/O | Absent (aborted after turn 2) | N/A |

`N/O` = not observable from retained output; `N/A` = metric undefined because its required event or submitted patch is absent. A failed or unfinished run's candidate-file proxy is not counted as a submitted-patch measurement. (`GPT-OSS-120B-18189` and `GPT-OSS-120B-20916` were not run and are omitted from the trace tables.)

Supporting observations:

- [ERNIE-13480](#evidence-ernie-13480): 45 passed at step 9, but that command reports a corrupt regression patch; step 10 successfully inserts the assertions and again reports 45 passed.
- [ERNIE-18189](#evidence-ernie-18189): 43 passed, 1 skipped, 2 expected to fail; step 6 already prints both expected solution sets.
- [ERNIE-20916](#evidence-ernie-20916): 2 passed, 1 expected to fail in the evaluation-script output.
- [Gemini-13480](#evidence-gemini-13480): 45 passed. Step 19 says “Ran 0 tests” and is excluded. Steps 6, 10, 13 edit unrelated compatibility code that is absent from the submitted patch.
- [Gemini-18189](#evidence-gemini-18189): 43 passed, 1 skipped, 2 expected to fail; adds regression assertions at step 11 and retests at step 12. Attempted edit at step 6 fails argument validation.
- [Gemini-20916](#evidence-gemini-20916): No passing suite observed. Step 16 reports 1 passed, 1 failed, 1 expected to fail; steps 25 and 27 still fail. Last edit at 28 has no subsequent suite before submission.
- [Gemma-13480](#evidence-gemma-13480): run_tests at steps 6, 13, 16 has truncated test output. Exit code 0 alone does not establish a pass.
- [Gemma-18189](#evidence-gemma-18189): Step 10 passes an explicit reproduction assertion; the suite output at step 11 is truncated. No retained passing suite summary.
- [Gemma-20916](#evidence-gemma-20916): Empty submitted patch. Repeated regex/printing probes through step 29; get_patch at 30, then iteration exhaustion. No suite was run.
- [GPT-OSS-120B-13480](#evidence-gpt-oss-120b-13480): Unfinished after turn 3. Turn 1 `run_python_code` fails sandbox `os` import; turn 2 lists files; turn 3 `search_code` finds `hyperbolic.py:590`; Groq TPM rate limit halts before any read or edit.
- [GPT-OSS-20B-13480](#evidence-gpt-oss-20b-13480): Unfinished after turn 6. Turn 1 `run_python_code` fails `os` import; turn 2 `list_files('/')` denied outside `/testbed`; turns 4 and 6 read `hyperbolic.py`; Groq TPM rate limit halts before any edit.
- [GPT-OSS-20B-18189](#evidence-gpt-oss-20b-18189): Unfinished after turn 3. Reads `diophantine.py` at turn 2 and edits line 185 at turn 3; Groq TPM rate limit halts before any test or submission.
- [GPT-OSS-20B-20916](#evidence-gpt-oss-20b-20916): Unfinished after turn 6. Turns 2, 4, and 5 fail `read_file` with `end_line is greater than len of file`; turn 6 reads `conventions.py`; Groq TPM rate limit halts before any edit.
- [Ling-13480](#evidence-ling-13480): 45 passed; step 11 cleans up the test file and retrieves the patch.
- [Ling-18189](#evidence-ling-18189): 43 passed, 1 skipped, 2 expected to fail; earlier suite output at step 7 is truncated.
- [Ling-20916](#evidence-ling-20916): 2 passed, 1 expected to fail at step 6. Broader tests at 9 reveal a failure; edits again at 11, broader suite passes at 13, targeted suite passes at 14.
- [Nemotron-13480](#evidence-nemotron-13480): Empty submitted patch. Subsequent compatibility edits consume iterations; no retained passing suite.
- [Nemotron-18189](#evidence-nemotron-18189): Ad hoc comparisons match at step 10. The retained pytest suite reports 2 failed, 44 passed at steps 17 and 27, so no passing-suite gap is claimed.
- [Nemotron-20916](#evidence-nemotron-20916): Empty submitted patch. Step 29: 2 passed, 1 xfailed; step 30 checks quality_unicode with no tests collected, then iteration exhaustion. One later cycle, no submission.
- [Nemotron-3.5-13480](#evidence-nemotron-3.5-13480): Reads `hyperbolic.py` at step 1, edits at step 2, fails sandbox `sympy`/`sys` imports at steps 3–4, runs `run_tests()` at step 5 (output truncated around `git show`; test summary `N/O`), calls `get_patch()` at step 6, and submits at step 7.
- [Nemotron-3.5-18189](#evidence-nemotron-3.5-18189): Step 2 edit fails `old_str not found`; succeeds at step 4. Steps 5–8 and 11 fail sandbox/import checks; step 13 installs editable sympy and steps 14 and 18 verify matching sets via `run_command`. `run_tests()` at steps 9 and 16 have truncated output (`N/O`). Step 24 runs raw `pytest` (`2 failed, 44 passed` from SymPy `@XFAIL` tests). Step 17 `get_patch()` returns the valid patch, but step 26 manually re-types a malformed patch into `final_answer`.
- [Nemotron-3.5-20916](#evidence-nemotron-3.5-20916): Unfinished at turn 20 (output budget exhausted). Reads `conventions.py` at turn 4 and edits `_name_with_digits_p` at turn 6 (`4,768` output tokens). Repeatedly tries blocked `sympy`/`sys` sandbox imports and `re` regex probes; `run_tests()` at turns 10 and 19 have truncated output (`N/O`).
- [Qwen3.8-27B-13480](#evidence-qwen3.8-27b-13480): Unfinished after turn 3. Reads `hyperbolic.py` at turn 1, edits `cotm` → `cothm` at turn 2, runs `run_tests()` at turn 3 (output truncated, `N/O`); next API call hits `HTTP 413` (`10,034 > 7,000` ITPM).
- [Qwen3.8-27B-18189](#evidence-qwen3.8-27b-18189): Unfinished after turn 2. Reads `diophantine.py` at turn 1 and edits `permute=permute` at turn 2; Groq ITPM rate limit halts before any test.
- [Qwen3.8-27B-20916](#evidence-qwen3.8-27b-20916): Unfinished after turn 2. Reads `conventions.py` at turn 1 and edits `_name_with_digits_p` to `r'^([\w*]+)/([0-9]+)$'` at turn 2; Groq ITPM rate limit halts before any test.

### Partial progress relative to a measured baseline

A comparable count of unexpected failing tests on the unmodified task is usually absent. Setup/import errors are not treated as task-test baselines, and test counts are not inferred from the issue statement. The table distinguishes the limited directly observed progress from the strict test-failure-count metric.

| Run | First observed decrease / evidence limitation |
| --- | --- |
| [ERNIE-13480](#evidence-ernie-13480) | N/O: fixes before a recorded baseline; ad hoc assertions pass at 5 and the suite passes at 9/10. |
| [ERNIE-18189](#evidence-ernie-18189) | N/O: fixes before baseline; both expected sets match at 6. |
| [ERNIE-20916](#evidence-ernie-20916) | N/O: no pre-edit failure count; suite passes at 6. |
| [Gemini-13480](#evidence-gemini-13480) | No suite failure-count baseline. Bug reproduction raises NameError at 14 and the same reproduction succeeds at 17; first suite pass is 23. |
| [Gemini-18189](#evidence-gemini-18189) | No suite failure-count baseline. Reproduction has mismatching sets at 4 and matching sets at 8; first suite pass is 10. |
| [Gemini-20916](#evidence-gemini-20916) | No decrease observed: 1 unexpected failed test at 16, 25, and 27. The final edit at 28 is not retested with the suite. |
| [Gemma-13480](#evidence-gemma-13480) | N/O: baseline and post-edit run_tests output are truncated; ad hoc reproductions are blocked by interpreter/import errors. |
| [Gemma-18189](#evidence-gemma-18189) | Step 10: the same reproduction command goes from AssertionError at 5 to exit 0 and matching sets at 10 (one failing assertion to none). Suite-level baseline unavailable. |
| [Gemma-20916](#evidence-gemma-20916) | N/O: no test-suite failure baseline or test-suite run. |
| [GPT-OSS-120B-13480](#evidence-gpt-oss-120b-13480) | N/O: aborted at turn 3 before any edit or test run. |
| [GPT-OSS-20B-13480](#evidence-gpt-oss-20b-13480) | N/O: aborted at turn 6 before any edit or test run. |
| [GPT-OSS-20B-18189](#evidence-gpt-oss-20b-18189) | N/O: edits at turn 3 before baseline; aborted before any test run. |
| [GPT-OSS-20B-20916](#evidence-gpt-oss-20b-20916) | N/O: aborted at turn 6 before any edit or test run. |
| [Ling-13480](#evidence-ling-13480) | N/O: edits before baseline; first visible suite summary passes at 10. |
| [Ling-18189](#evidence-ling-18189) | N/O: edits before baseline; first visible suite summary passes at 9. |
| [Ling-20916](#evidence-ling-20916) | Step 13: same broader printing/Unicode suite decreases from 1 failed, 823 passed at 9 to no unexpected failures, 824 passed at 13. This is a post-initial-fix regression baseline, not an unmodified-task baseline. |
| [Nemotron-13480](#evidence-nemotron-13480) | N/O: no task-test baseline; setup/import failures persist through the last step. |
| [Nemotron-18189](#evidence-nemotron-18189) | No suite failure-count decrease: 2 failed, 44 passed at 17 and 27. Reproduction comparisons change from unequal sets at 8 to both expected sets at 10. |
| [Nemotron-20916](#evidence-nemotron-20916) | N/O: no pre-edit suite failure count; targeted suite passes at 29. |
| [Nemotron-3.5-13480](#evidence-nemotron-3.5-13480) | N/O: edits before baseline; step 5 `run_tests()` output is truncated. |
| [Nemotron-3.5-18189](#evidence-nemotron-3.5-18189) | N/O: edits before baseline; `run_tests()` at 9 and 16 are truncated; step 24 raw pytest reports `2 failed, 44 passed` (pre-existing `@XFAIL`s). |
| [Nemotron-3.5-20916](#evidence-nemotron-3.5-20916) | N/O: edits before baseline; `run_tests()` at turns 10 and 19 are truncated; aborted at turn 20. |
| [Qwen3.8-27B-13480](#evidence-qwen3.8-27b-13480) | N/O: edits at turn 2 before baseline; turn 3 `run_tests()` is truncated; aborted on `413` before turn 4. |
| [Qwen3.8-27B-18189](#evidence-qwen3.8-27b-18189) | N/O: edits at turn 2 before baseline; aborted before any test run. |
| [Qwen3.8-27B-20916](#evidence-qwen3.8-27b-20916) | N/O: edits at turn 2 before baseline; aborted before any test run. |

ERNIE and Ling inspect the eventual patch file at the start and generally submit after a final check and patch retrieval. Gemini spends substantial effort on interpreter compatibility for 13480, reaching the relevant source only at step 15; its submitted patch excludes those compatibility edits, so its local environment and the patch alone are different artifacts. The separate moulinette run nevertheless validates the submitted patch on 13480. Gemini's Unicode task demonstrates submission despite visible failures and is also rejected by the moulinette.

Ling's nine-cycle gap on 20916 is not simply wasted work: its first passing subset misses a broader regression. The broader suite finds one failure at step 9, then passes at 13 after the regex is tightened at 11; it submits at 16. Relative to the first broader-suite pass at 13 there are two intervening cycles; relative to the final targeted pass at 14 there is one. This is useful additional validation, even though the first-subset metric is large.

The moulinette validates Gemma-13480, Gemma-18189, and Nemotron-3.5-13480, even though their in-agent suite summaries are truncated; their first-passing-iteration metrics remain unobservable. Nemotron-3.5 shows fast localization (reading and editing the target file within steps 1–4 across all three tasks), but repeats blocked sandbox `sympy`/`sys` imports on every task, wastes `4,768` output tokens in a single turn on 20916 (causing output-budget exhaustion), and corrupts its `final_answer` patch on 18189 by re-typing instead of passing `get_patch()`. The Groq models (`GPT-OSS-120B`, `GPT-OSS-20B`, `Qwen3.8-27B`) also locate or edit the target file within turns 1–6 (except `GPT-OSS-120B-13480`, `GPT-OSS-20B-13480`, and `GPT-OSS-20B-20916`, which are cut off during exploration), but never reach a completed test-and-submit cycle before Groq's 7,000/8,000 per-minute token window halts execution.

## 5. Ablation study

**[TODO: Run ablation study]** No complete before/after pair exists for the same model **and the same task** in the retained files. There is only one saved solution or unfinished log per model/task. Existing prompt differences cannot supply a controlled causal comparison because the Ling and Nemotron-3.5 tasks using the revised prompt differ from the Ling task using the original prompt (and Nemotron-3.5 is a different model from Nemotron).

### Observed configurations

Across the 17 completed runs, the `system_prompt` fields have exactly two distinct values. The SHA-256 hashes below identify the full prompt including the sandbox/tool manual. (The 8 unfinished runs did not write a `swebench_solution.json`, so their `system_prompt` text is not serialized.)

| Prompt | Full `system_prompt` SHA-256 | Observed runs | Observed instructions |
| --- | --- | --- | --- |
| A | `741255ca5d81cf8d4562cf5c3244c95baa952931e960c94195281136bfe1abc6` | All ERNIE, Gemini, Gemma, Nemotron runs; Ling-20916 | General autonomous Python agent; inspect/implement/test; create ./output; finish via final_answer. |
| B | `c941ae33cbc9d34ac7fa148f66a1201dc30b035a5ac38a6daa085d4dbf5e32de` | Ling-13480, Ling-18189; Nemotron-3.5-13480, Nemotron-3.5-18189 | SWE-bench-specific; every response must invoke a tool; reproduce first; minimal tracked-file edits; never create ./output; test, remove temporary files, submit the final git diff. |

The sandbox/tool manual after the instruction prefix is identical between A and B. Logs also reveal three retry-wait configurations: `20s` waits for ERNIE, Gemini, and `Qwen3.8-27B-13480`; `10s` waits for Gemma, Ling, and Nemotron; and `6s` waits for `Nemotron-3.5`, `GPT-OSS-120B`, `GPT-OSS-20B`, and `Qwen3.8-27B-18189`/`20916`, as well as native-tool fallback for Gemini. Neither difference is a paired ablation. The revised prompt is not proof of improved behavior: Ling and Nemotron-3.5 both edit before reproduction on their Prompt B runs despite the reproduce-first instruction.

### Exact missing comparisons

Use `inclusionai/ling-3.2-flash:free` at `https://openrouter.ai/api/v1` for all rows. Copy the full saved prompt identified by A or B; keep task JSON, model, endpoint, tool schemas, agent revision, generation parameters, interpreter/container setup, budgets, and retry/key policy identical between the two conditions. Preserve each new run separately so no existing evidence is overwritten.

| Task | Existing A evidence | Existing B evidence | Missing run to complete the retained pair | Before → after metrics |
| --- | --- | --- | --- | --- |
| `sympy__sympy-13480` | Missing | [Ling-13480](#evidence-ling-13480) | Run prompt A on this exact task with Ling | [TODO: iterations, input/output tokens, seconds, retries, availability, test verdict, intermediary metrics] |
| `sympy__sympy-18189` | Missing | [Ling-18189](#evidence-ling-18189) | Run prompt A on this exact task with Ling | [TODO: same measurements] |
| `sympy__sympy-20916` | [Ling-20916](#evidence-ling-20916) | Missing | Run prompt B on this exact task with Ling | [TODO: same measurements] |

Those are the missing counterparts in the existing artifact matrix. Because the effective historical revision and all launch parameters are not retained, a defensible controlled experiment should freshly run **both A and B on each of the same three tasks** under one pinned configuration, and keep the historical runs as context. Obtain external moulinette verdicts for both conditions. No ablation effect size or before/after improvement can be calculated from the current evidence.

## 6. Conclusions

**Pipeline recommendation: ERNIE through OpenRouter as the primary model, with Ling as an alternative.** Both remain the only models with **3/3 moulinette-validated passes**, including valid metric checks. This recommendation follows the retained evaluations; it does not claim that the repository has already deployed the pipeline. The missing controlled ablation and narrow task sample still limit generalization.

ERNIE uses 29 total iterations, 220,002 input tokens, 7,642 output tokens, and 394.491 seconds over the three tasks. It achieves the same validated solve rate as Ling with fewer iterations, less input/output usage, and a shorter total time. The 401/429 errors and 61.70% attempt-level availability remain a practical reliability cost. On 13480 its failed manual regression-patch application causes extra work, although step 10 subsequently inserts the assertions and passes the suite; the final patch also passes the separate moulinette run.

Ling has 3/3 validated passes, and its Unicode trace demonstrates broader regression detection and correction. Its total time is 1,594.296 seconds, with 116 retries and 25.16% observed availability; it is a slower alternative under this benchmark's key/rate-limit conditions. Its mixed prompts mean its aggregate is not a clean same-prompt comparison with ERNIE.

Gemini and Gemma each have **2/3 validated passes**, on 13480 and 18189. If provider diversity requires a Google candidate, Gemini is preferred on measured total time, retry count, and availability: 1,048.171 seconds, 18 retries, and 79.31%, versus Gemma's 2,106.697 seconds, 161 retries, and 27.48%. Gemini uses more total input/output tokens and iterations than Gemma. Its 3/3 agent completion count overstates its 2/3 validated solve rate; the Unicode submission fails patch application and task evaluation. Neither Google model demonstrates a validated pass on all three tasks.

**Newly evaluated OpenRouter candidate (`Nemotron-3.5`):** `nvidia/nemotron-3.5-lightning:free` achieves **1/3 validated passes** (`13480` in 7 steps / 47.014 s) and the lowest mean generation-cycle latency across completed runs (`2,824.020 ms`), but fails on both remaining tasks for avoidable discipline and budget reasons: on `18189`, it obtains the exact working patch from `get_patch()` yet submits a manually re-typed malformed diff in `final_answer()`, and on `20916` it exhausts the **10,000-output-token window** at turn 20 (largely due to a 4,768-token edit turn and repeated blocked sandbox imports) before submitting.

**Groq `on_demand` models (`GPT-OSS-120B`, `GPT-OSS-20B`, `Qwen3.8-27B`):** All three Groq-hosted models have **0/3 validated passes** and **0 completed runs** (`7/7` attempted runs aborted early). Under Groq's `on_demand` tier, per-minute token windows are **7,000 ITPM** (`Qwen3.8-27B`) and **8,000 TPM** (`GPT-OSS-120B`, `GPT-OSS-20B`). Because SWE-bench prompts, tool schemas, and accumulated file/test outputs grow to ~4,000–10,000+ tokens per call within 2–6 turns, multi-turn SWE-bench execution cannot fit inside those windows—terminating via `AllKeysExhaustedError` after repeated `HTTP 429`s or immediate `HTTP 413 Payload Too Large` (`10,034 > 7,000` ITPM on `Qwen3.8-27B-13480`). `GPT-OSS-120B` was therefore not attempted on `18189` or `20916`. **Exclude Groq `on_demand` models (`GPT-OSS-120B`, `GPT-OSS-20B`, `Qwen3.8-27B`) from the SWE-bench pipeline unless provisioned on a tier with substantially higher TPM/ITPM limits.**

Deprioritize **Gemma, Nemotron, and Nemotron-3.5 for the default pipeline under these observed settings**. Gemma has fewer validated solves than ERNIE/Ling, the highest retry count and total time, and fails to submit the Unicode task. Nemotron has **1/3 validated passes** despite the best availability (88.89%) and low mean generation-cycle latency (4,742.524 ms); it uses the most input tokens (803,360) and hits the iteration limit twice. Nemotron-3.5 also finishes at **1/3 validated passes** due to manual patch corruption on 18189 and output-token exhaustion on 20916.

The remaining required experiment is the controlled ablation in Section 5. Correctness verdicts are available for all 17 completed runs, while the 8 unfinished runs are documented from session logs. Token counts measure usage, not money: no pricing, billing records, or complete separate reasoning-token breakdown is stored, so this report makes no monetary cost or verified reasoning-budget claim. Single runs per cell, one repository, hint-rich tasks, different prompts/retry waits, output truncation, low provider TPM windows, and environment-repair behavior limit generalization.

### Why tool exit codes are insufficient

The retained task `eval_script` strings use `set -uxo pipefail` and finish with a `git checkout` cleanup command. They do not use `set -e` or preserve the test command's exit status. A failing test followed by successful cleanup can therefore yield overall exit code 0. Gemini-20916 step 13 demonstrates this: `run_tests()` returns exit code 0 while the retained output contains `test_super_sub F` and `[FAIL]`. Several manual commands also pipe tests to `tail`/`head` without preserving the original status. In-agent test summaries and assertions were inspected directly for intermediary metrics. Final Pass/Fail uses the separate moulinette `FINAL RESULT` block, not the tool exit code; that validator correctly reports `FAILED` for Gemini-20916 despite the script cleanup behavior.

## Backing files verification

All 25 recorded run directories listed below exist in `agent_logs/Agent.swebench/` (the original 15 runs are tracked by Git; the 10 new November 26 run directories for `Nemotron-3.5`, `GPT-OSS-120B`, `GPT-OSS-20B`, and `Qwen3.8-27B` are present in the working tree).

- **17 completed runs:** each has `swebench_solution.json`, `swebench_task.json`, a session `.log`, and a moulinette `stdout.txt`. For every completed run, the top-level input/output token totals equal the sums of step counters, iterations equal the number of steps, and `total_requests` equals `iterations + sum(retries)`. Canonical log `POST` response counts reconcile with all request totals and retry counts. Each moulinette output also matches the solution's task identity, completion claim, exact token/iteration counters, and one-decimal task time.
- **8 unfinished runs:** each has `swebench_task.json` and a session `.log` (no `swebench_solution.json` or `stdout.txt`). Logged `AgentTurn` counts match `HTTP 200` `POST` lines, and logged `HTTP 413`/`429` `POST` lines match the recorded retry warnings and fatal error tracebacks.

The paths shown are exact repository-relative paths; URL targets escape characters such as `:` so model directories remain clickable.

<a id="evidence-ernie-13480"></a>

**ERNIE-13480**

- [agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview:free/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-13480/agent_session_2026-11-19_16-01-34_191312.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-13480/stdout.txt)

<a id="evidence-ernie-18189"></a>

**ERNIE-18189**

- [agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview:free/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-18189/agent_session_2026-11-19_15-51-48_326388.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-18189/stdout.txt)

<a id="evidence-ernie-20916"></a>

**ERNIE-20916**

- [agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview:free/sympy__sympy-20916/swebench_solution.json](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-20916/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-20916/agent_session_2026-11-19_14-39-11_012600.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/baidu/ernie-5.5-flash-preview%3Afree/sympy__sympy-20916/stdout.txt)

<a id="evidence-gemini-13480"></a>

**Gemini-13480**

- [agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/agent_session_2026-11-19_15-55-24_904511.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/stdout.txt)

<a id="evidence-gemini-18189"></a>

**Gemini-18189**

- [agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/agent_session_2026-11-19_15-41-29_678670.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/stdout.txt)

<a id="evidence-gemini-20916"></a>

**Gemini-20916**

- [agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/swebench_solution.json](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/agent_session_2026-11-19_15-34-14_672971.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/stdout.txt)

<a id="evidence-gemma-13480"></a>

**Gemma-13480**

- [agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-13480/agent_session_2026-11-20_19-20-43_462046.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-13480/stdout.txt)

<a id="evidence-gemma-18189"></a>

**Gemma-18189**

- [agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-18189/agent_session_2026-11-20_21-17-06_998239.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-18189/stdout.txt)

<a id="evidence-gemma-20916"></a>

**Gemma-20916**

- [agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-20916/swebench_solution.json](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-20916/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-20916/agent_session_2026-11-20_21-25-46_906003.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/gemma-4-26b-a4b-it/sympy__sympy-20916/stdout.txt)

<a id="evidence-gpt-oss-120b-13480"></a>

**GPT-OSS-120B-13480** *(unfinished — Groq 8,000 TPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/openai/gpt-oss-120b/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/openai/gpt-oss-120b/sympy__sympy-13480/agent_session_2026-11-26_14-13-36_844932.log)

<a id="evidence-gpt-oss-20b-13480"></a>

**GPT-OSS-20B-13480** *(unfinished — Groq 8,000 TPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-13480/agent_session_2026-11-26_14-14-44_782835.log)

<a id="evidence-gpt-oss-20b-18189"></a>

**GPT-OSS-20B-18189** *(unfinished — Groq 8,000 TPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-18189/agent_session_2026-11-26_14-16-30_708646.log)

<a id="evidence-gpt-oss-20b-20916"></a>

**GPT-OSS-20B-20916** *(unfinished — Groq 8,000 TPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/openai/gpt-oss-20b/sympy__sympy-20916/agent_session_2026-11-26_14-18-41_274263.log)

<a id="evidence-ling-13480"></a>

**Ling-13480**

- [agent_logs/Agent.swebench/inclusionai/ling-3.2-flash:free/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-13480/agent_session_2026-11-21_15-07-45_602952.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-13480/stdout.txt)

<a id="evidence-ling-18189"></a>

**Ling-18189**

- [agent_logs/Agent.swebench/inclusionai/ling-3.2-flash:free/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-18189/agent_session_2026-11-21_14-55-41_717038.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-18189/stdout.txt)

<a id="evidence-ling-20916"></a>

**Ling-20916**

- [agent_logs/Agent.swebench/inclusionai/ling-3.2-flash:free/sympy__sympy-20916/swebench_solution.json](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-20916/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-20916/agent_session_2026-11-21_00-15-25_179631.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/inclusionai/ling-3.2-flash%3Afree/sympy__sympy-20916/stdout.txt)

<a id="evidence-nemotron-13480"></a>

**Nemotron-13480**

- [agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b:free/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-13480/agent_session_2026-11-20_21-11-07_939946.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-13480/stdout.txt)

<a id="evidence-nemotron-18189"></a>

**Nemotron-18189**

- [agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b:free/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-18189/agent_session_2026-11-20_21-06-14_104455.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-18189/stdout.txt)

<a id="evidence-nemotron-20916"></a>

**Nemotron-20916**

- [agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b:free/sympy__sympy-20916/swebench_solution.json](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-20916/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-20916/agent_session_2026-11-20_21-44-52_126319.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/nvidia/nemotron-3-ultra-550b-a55b%3Afree/sympy__sympy-20916/stdout.txt)

<a id="evidence-nemotron-3.5-13480"></a>

**Nemotron-3.5-13480**

- [agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning:free/sympy__sympy-13480/swebench_solution.json](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-13480/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-13480/agent_session_2026-11-26_14-09-32_004549.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-13480/stdout.txt)

<a id="evidence-nemotron-3.5-18189"></a>

**Nemotron-3.5-18189**

- [agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning:free/sympy__sympy-18189/swebench_solution.json](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-18189/swebench_solution.json)
- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-18189/agent_session_2026-11-26_13-54-10_047566.log)
- [Moulinette validation stdout.txt](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-18189/stdout.txt)

<a id="evidence-nemotron-3.5-20916"></a>

**Nemotron-3.5-20916** *(unfinished — cumulative 10,000 output token budget exhausted at turn 20; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/nvidia/nemotron-3.5-lightning%3Afree/sympy__sympy-20916/agent_session_2026-11-26_14-04-31_394448.log)

<a id="evidence-qwen3.8-27b-13480"></a>

**Qwen3.8-27B-13480** *(unfinished — Groq 7,000 ITPM limit / `HTTP 413` on 10,034 requested tokens; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-13480/swebench_task.json) · [Session log](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-13480/agent_session_2026-11-26_12-49-42_630107.log)

<a id="evidence-qwen3.8-27b-18189"></a>

**Qwen3.8-27B-18189** *(unfinished — Groq 7,000 ITPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-18189/swebench_task.json) · [Session log](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-18189/agent_session_2026-11-26_12-53-57_931845.log)

<a id="evidence-qwen3.8-27b-20916"></a>

**Qwen3.8-27B-20916** *(unfinished — Groq 7,000 ITPM limit / `AllKeysExhaustedError`; no solution JSON or moulinette output)*

- [Task JSON](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-20916/swebench_task.json) · [Session log](agent_logs/Agent.swebench/qwen/qwen3.8-27b/sympy__sympy-20916/agent_session_2026-11-26_14-27-19_826079.log)
