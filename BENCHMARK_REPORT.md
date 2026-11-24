# SWE-bench benchmark report

[Project README](README.md) · [Benchmark methodology](docs/evaluation/README.md#model-comparison-protocol)

This report uses the **15 saved runs: five models, two API providers, and the same three tasks** under `agent_logs/Agent.swebench/`. Recorded solution timestamps span November 19–21, 2026. Every measurement below comes from the retained JSON files, sibling session logs, or moulinette validation outputs in `stdout.txt`; aggregates are calculated from those measurements. No new benchmark was run to write this report.

**Correctness evidence:** each of the 15 runs has a retained moulinette `stdout.txt`. Its `FINAL RESULT` block provides separate `Correctness`, `Metrics`, and `Overall` verdicts. The moulinette validates **11/15 solutions** and reports **15/15 metric checks VALID**. The JSON `success` field remains the agent's completion claim, recorded separately from the evaluator verdict. The controlled ablation is still missing; Section 5 specifies the remaining runs.

The format follows the six required sections in subject V.7. The model/provider/task coverage and backing files are present, but **the benchmark requirement is not fully satisfied until a controlled ablation has been run**. Moulinette verdicts are now included for every run; unobservable intermediary measurements remain stated explicitly.

- [1. Setup](#1-setup)
- [2. Results table](#2-results-table)
- [3. Provider reliability](#3-provider-reliability)
- [4. Intermediary metrics](#4-intermediary-metrics)
- [5. Ablation study](#5-ablation-study)
- [6. Conclusions](#6-conclusions)
- [Backing files verification](#backing-files-verification)

## 1. Setup

### Models and providers

The following are the exact `model_name` and `api_url` strings found in `steps[]` of each `swebench_solution.json` (these fields are not top-level solution fields). Every step within each model's runs has the same identifier and endpoint. “Provider” here means the API service receiving the requests; OpenRouter's downstream inference provider is not identified by these fields.

| Report alias | Exact `model_name` | API provider | Exact `api_url` |
| --- | --- | --- | --- |
| ERNIE | `baidu/ernie-5.5-flash-preview:free` | OpenRouter | `https://openrouter.ai/api/v1` |
| Gemini | `gemini-3.1-flash-lite` | Google | `https://generativelanguage.googleapis.com/v1beta/openai` |
| Gemma | `gemma-4-26b-a4b-it` | Google | `https://generativelanguage.googleapis.com/v1beta/openai` |
| Ling | `inclusionai/ling-3.2-flash:free` | OpenRouter | `https://openrouter.ai/api/v1` |
| Nemotron | `nvidia/nemotron-3-ultra-550b-a55b:free` | OpenRouter | `https://openrouter.ai/api/v1` |

### Tasks and selection rationale

Each instance has five `swebench_task.json` copies, one for each model; the parsed task objects are identical across those copies, including the problem, hints, Docker image, and evaluation script. All runs therefore use the same task inputs. The titles below are extracted verbatim from the first line of `problem_statement`; the explanations summarize that field.

| Exact `instance_id` | Exact `repo` | Problem title and summary | Task input |
| --- | --- | --- | --- |
| `sympy__sympy-13480` | `sympy/sympy` | .subs on coth(log(tan(x))) errors for certain integral values. Substituting certain integers into `coth(log(tan(x)))` raises `NameError` because the implementation references `cotm` instead of `cothm`. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-13480/swebench_task.json) |
| `sympy__sympy-18189` | `sympy/sympy` | diophantine: incomplete results depending on syms order with permute=True. Changing the order of `syms` with `permute=True` changes the returned solutions: the issue shows the full set for `(m,n)` but only `{(3, 2)}` for `(n,m)`. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-18189/swebench_task.json) |
| `sympy__sympy-20916` | `sympy/sympy` | pprint unicode does not format subscripts on Greek letters. Unicode pretty printing renders numeric subscripts for Latin symbol names but leaves digits unsubscripted on Greek names such as omega. | [JSON](agent_logs/Agent.swebench/gemini-3.1-flash-lite/sympy__sympy-20916/swebench_task.json) |

The original task-selection decision is not recorded. A retrospective justification for this set is that it holds the repository constant while covering a name-resolution typo, recursive argument propagation, and Unicode parsing/printing. These are bounded fixes with concrete reproductions and task-specific evaluation scripts. This gives a useful comparison of tool use and execution discipline, but not broad SWE-bench coverage: all tasks come from SymPy, and `hints_text` includes substantial guidance (including the typo correction and a suggested patch). These runs must not be described as a random or representative SWE-bench sample.

The task files specify these Docker images:

| Task | Exact `docker_image` |
| --- | --- |
| sympy__sympy-13480 | `swebench/sweb.eval.x86_64.sympy_1776_sympy-13480:latest` |
| sympy__sympy-18189 | `swebench/sweb.eval.x86_64.sympy_1776_sympy-18189:latest` |
| sympy__sympy-20916 | `swebench/sweb.eval.x86_64.sympy_1776_sympy-20916:latest` |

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

These are the evaluation contract, not budgets that reset at each request. All saved aggregate counters satisfy the numeric limits, and all 15 moulinette outputs independently report `Metrics: VALID` against these same limits. Three errors explicitly confirm termination at 30 iterations; Gemini-20916 submits at iteration 30 without an iteration-limit error. The solution files do not store the full launch command, effective token-budget parameters, a run-specific source revision, or a separate reasoning-token ledger. Thus the artifacts support a check of recorded usage, not independent certification of all enforcement or complete reasoning-token accounting. No reasoning-token amount or monetary price is inferred.

The recorded prompts describe a Python sandbox with a 30-second code timeout and 512 MiB virtual memory, and MCP calls with a separate 120-second timeout. These tool limits are distinct from the 900-second task budget. Runs also encounter different interpreter/dependency problems and API retry waits. Prompt differences and observed retry policy changes are documented in Section 5; this is not a perfectly controlled comparison.

## 2. Results table

Pass/Fail is taken from the moulinette's final `Overall` verdict in each sibling `stdout.txt`. In these artifacts, `Overall` agrees with `Correctness` because every run has `Metrics: VALID`. The agent's top-level JSON `success` is a separate column. `iterations`, token totals, elapsed time, and `error` are copied from the solution JSON; wall-clock values retain the stored numeric precision. `null` means JSON null.

| Run / evidence | Moulinette Pass/Fail | Agent `success` | Iterations | Input tokens | Output tokens | Wall-clock (s) | Exact `error` | Budget observation |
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
| [Ling-13480](#evidence-ling-13480) | Pass | `true` | 12 | 113547 | 2339 | 422.64265173299987 | `null` | Within recorded limits |
| [Ling-18189](#evidence-ling-18189) | Pass | `true` | 11 | 82652 | 1637 | 613.270102769 | `null` | Within recorded limits |
| [Ling-20916](#evidence-ling-20916) | Pass | `true` | 16 | 170540 | 6968 | 558.3834469150006 | `null` | Within recorded limits |
| [Nemotron-13480](#evidence-nemotron-13480) | Fail | `false` | 30 | 234006 | 2912 | 196.71068257299976 | `Max iter reached (30). Partial solution outputted.` | Max iter reached |
| [Nemotron-18189](#evidence-nemotron-18189) | Pass | `true` | 28 | 281349 | 4824 | 212.1817275149997 | `null` | Within recorded limits |
| [Nemotron-20916](#evidence-nemotron-20916) | Fail | `false` | 30 | 288005 | 9538 | 215.96035276400016 | `Max iter reached (30). Partial solution outputted.` | Max iter reached |

### Aggregates over the same three tasks

Totals include failed runs. Validated solve rate is `count(moulinette Overall == PASSED) / 3`; agent completion is `count(success == true) / 3`. Derived percentages are rounded to two decimal places and total times to three.

| Model | Moulinette solve rate | Agent completion | Iterations total | Input tokens total | Output tokens total | Wall-clock total (s) |
| --- | --- | --- | --- | --- | --- | --- |
| ERNIE | 3/3 (100.00%) | 3/3 (100.00%) | 29 | 220002 | 7642 | 394.491 |
| Gemini | 2/3 (66.67%) | 3/3 (100.00%) | 69 | 617988 | 7784 | 1048.171 |
| Gemma | 2/3 (66.67%) | 2/3 (66.67%) | 61 | 521496 | 4439 | 2106.697 |
| Ling | 3/3 (100.00%) | 3/3 (100.00%) | 39 | 366739 | 10944 | 1594.296 |
| Nemotron | 1/3 (33.33%) | 1/3 (33.33%) | 88 | 803360 | 17274 | 624.853 |

Gemini-20916 is the only run whose `success=true` claim disagrees with the moulinette verdict. Its validation output reports a failed patch application (`Hunk #1 FAILED at 20`), a failing `test_super_sub` assertion for `w𝟙`, `RESOLVED_NO`, and `Overall: FAILED`. The failed application means the evaluator's test failure cannot be attributed solely to the intended regex change. Gemma-20916, Nemotron-13480, and Nemotron-20916 have empty submitted patches; the validator reports `Solution doesn't look like a git patch` and fails correctness. These are task failures even though their metric checks are valid.

Nemotron-18189 illustrates the opposite distinction: its local pytest runs contain failures, but the moulinette's task evaluation reports 43 passed, 1 skipped, 2 expected to fail, `RESOLVED_FULL`, and `Overall: PASSED`. Its task verdict is therefore Pass. Nemotron-20916 reaches passing targeted local tests but never submits a patch, and is correctly counted as Fail.

### Moulinette validation details

Each `stdout.txt` is paired with the solution in the same directory. Its `Task ID`, `Benchmark`, `Success claimed`, iteration count, and input/output totals match the solution JSON; its displayed task time matches `total_time_seconds` rounded to one decimal place. This verifies the available identity and counter correspondence. All final metric verdicts are `VALID`; the final correctness and overall verdicts agree for all runs.

The evaluator's `Runtime` below is the separately recorded validation duration, **not the agent's wall-clock time** in the results table. `N/A` means the evaluator rejected the empty/non-patch solution before a test run and did not emit a runtime, resolution status, or test summary. Test summaries are copied from the evaluator output, preserving its expected failures and skips.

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
| [Ling-13480](#evidence-ling-13480) | `RESOLVED_FULL` | 7.3 | 45 passed, in 4.96 seconds |
| [Ling-18189](#evidence-ling-18189) | `RESOLVED_FULL` | 19.8 | 43 passed, 1 skipped, 2 expected to fail, in 17.57 seconds |
| [Ling-20916](#evidence-ling-20916) | `RESOLVED_FULL` | 2.0 | 2 passed, 1 expected to fail, in 0.07 seconds |
| [Nemotron-13480](#evidence-nemotron-13480) | N/A | N/A | N/A — rejected before tests |
| [Nemotron-18189](#evidence-nemotron-18189) | `RESOLVED_FULL` | 18.2 | 43 passed, 1 skipped, 2 expected to fail, in 15.74 seconds |
| [Nemotron-20916](#evidence-nemotron-20916) | N/A | N/A | N/A — rejected before tests |

These final validation summaries cannot identify the iteration at which the agent first passed tests. In particular, they do not fill gaps caused by truncated in-agent outputs in Section 4. They validate the submitted patch in a separate evaluation run.

## 3. Provider reliability

For each model/provider, the primary latency is `sum(steps[].request_time_ms) / count(steps)`. It measures a completed generation cycle, including retries, waiting, fallback, and key rotation inside that cycle. It is **not** the mean latency of an individual HTTP attempt. The amortized column divides the same summed duration by `sum(total_requests)` to expose that denominator; it also is not a directly timed per-attempt latency. Milliseconds are rounded to three decimal places.

Retries are `sum(steps[].retries)`. Availability is `sum(iterations) / sum(total_requests)`: the fraction of recorded API attempts that yielded a completed generation step. It does not require successful tool execution, useful output, or a correct patch. Here `iterations == len(steps)` and `total_requests == sum(1 + retries)` in every solution; the log HTTP counts independently reconcile with those totals.

| Model | API provider | Completed steps | Total requests | Mean generation cycle (ms) | Amortized per attempt (ms) | Retries | Observed availability |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ERNIE | OpenRouter | 29 | 47 | 11049.783 | 6817.951 | 18 | 29/47 (61.70%) |
| Gemini | Google | 69 | 87 | 13428.021 | 10649.810 | 18 | 69/87 (79.31%) |
| Gemma | Google | 61 | 222 | 31535.385 | 8665.128 | 161 | 61/222 (27.48%) |
| Ling | OpenRouter | 39 | 155 | 37347.258 | 9397.052 | 116 | 39/155 (25.16%) |
| Nemotron | OpenRouter | 88 | 99 | 4742.524 | 4215.577 | 11 | 88/99 (88.89%) |

### HTTP errors observed in the session logs

Each HTTP attempt is counted once using only the canonical line matching `[INFO] HTTP Request: POST … "HTTP/… STATUS …"` in the sibling `.log`. Repeated DEBUG response headers, exception messages, and WARNING retry lines are excluded from status counts to prevent double counting. The following error counts sum exactly to the JSON retry totals; HTTP 200 counts equal the completed steps.

| Model | HTTP 200 | HTTP 400 | HTTP 401 | HTTP 429 | HTTP 503 | All non-200 attempts |
| --- | --- | --- | --- | --- | --- | --- |
| ERNIE | 29 | 0 | 3 | 15 | 0 | 18 |
| Gemini | 69 | 3 | 0 | 0 | 15 | 18 |
| Gemma | 61 | 0 | 0 | 131 | 30 | 161 |
| Ling | 39 | 0 | 3 | 113 | 0 | 116 |
| Nemotron | 88 | 0 | 3 | 8 | 0 | 11 |

The Google Gemini logs show HTTP 400 triggering the native-tool-to-prompt fallback, plus HTTP 503 retries with 20-second waits. Gemma encounters both HTTP 429 and 503 with 10-second waits. The OpenRouter runs each start with an HTTP 401 logged as `User not found` and key removal; HTTP 429 then drives waiting and key rotation. ERNIE's warnings use 20-second waits, while Ling's and Nemotron's use 10-second waits. These are observations of this client/key configuration during these runs, not a provider-wide uptime estimate.

Nemotron has the highest attempt-level availability and shortest mean generation cycle but completes only one task. Ling completes all tasks yet incurs the most time per generation cycle and the lowest attempt-level availability. ERNIE completes all tasks with fewer steps, making its total time lower despite a lower availability ratio than Gemini or Nemotron. All retained generation cycles eventually return; the agent-level failures in the saved JSON are iteration exhaustion. No transport timeout or connection-error retry was identified in the run logs, and no recorded run exceeds the task timeout.

## 4. Intermediary metrics

Every saved `steps[]` array was inspected through `sandbox_input` and `sandbox_output`. Step numbers are one-based (`steps[step - 1]`). The tables link to the exact run, and the step references locate the supporting tool call/output within that file.

**Exploration:** first step that exposes source text from a file present in the submitted patch, including a search/grep result; first edit is recorded separately. A directory listing or merely executing/importing the module does not count as reading source. For empty submitted patches, the actual metric is unavailable; candidate-file observations are explicitly marked as proxies.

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
| [Ling-13480](#evidence-ling-13480) | 1 | 2 | 10 | 12 | 1 |
| [Ling-18189](#evidence-ling-18189) | 1 | 2 | 9 | 11 | 1 |
| [Ling-20916](#evidence-ling-20916) | 1 | 2 | 6 | 16 | 9 |
| [Nemotron-13480](#evidence-nemotron-13480) | N/A; candidate 1 | N/A; candidate 2 | N/O | Absent | N/A |
| [Nemotron-18189](#evidence-nemotron-18189) | 1 | 9 | N/O | 28 | N/A |
| [Nemotron-20916](#evidence-nemotron-20916) | N/A; candidate 5 | N/A; candidate 19 | 29 | Absent | N/A |

`N/O` = not observable from retained output; `N/A` = metric undefined because its required event or submitted patch is absent. A failed run's candidate-file proxy is not counted as a submitted-patch measurement.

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

- [Ling-13480](#evidence-ling-13480): 45 passed; step 11 cleans up the test file and retrieves the patch.

- [Ling-18189](#evidence-ling-18189): 43 passed, 1 skipped, 2 expected to fail; earlier suite output at step 7 is truncated.

- [Ling-20916](#evidence-ling-20916): 2 passed, 1 expected to fail at step 6. Broader tests at 9 reveal a failure; edits again at 11, broader suite passes at 13, targeted suite passes at 14.

- [Nemotron-13480](#evidence-nemotron-13480): Empty submitted patch. Subsequent compatibility edits consume iterations; no retained passing suite.

- [Nemotron-18189](#evidence-nemotron-18189): Ad hoc comparisons match at step 10. The retained pytest suite reports 2 failed, 44 passed at steps 17 and 27, so no passing-suite gap is claimed.

- [Nemotron-20916](#evidence-nemotron-20916): Empty submitted patch. Step 29: 2 passed, 1 xfailed; step 30 checks quality_unicode with no tests collected, then iteration exhaustion. One later cycle, no submission.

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
| [Ling-13480](#evidence-ling-13480) | N/O: edits before baseline; first visible suite summary passes at 10. |
| [Ling-18189](#evidence-ling-18189) | N/O: edits before baseline; first visible suite summary passes at 9. |
| [Ling-20916](#evidence-ling-20916) | Step 13: same broader printing/Unicode suite decreases from 1 failed, 823 passed at 9 to no unexpected failures, 824 passed at 13. This is a post-initial-fix regression baseline, not an unmodified-task baseline. |
| [Nemotron-13480](#evidence-nemotron-13480) | N/O: no task-test baseline; setup/import failures persist through the last step. |
| [Nemotron-18189](#evidence-nemotron-18189) | No suite failure-count decrease: 2 failed, 44 passed at 17 and 27. Reproduction comparisons change from unequal sets at 8 to both expected sets at 10. |
| [Nemotron-20916](#evidence-nemotron-20916) | N/O: no pre-edit suite failure count; targeted suite passes at 29. |

ERNIE and Ling inspect the eventual patch file at the start and generally submit after a final check and patch retrieval. Gemini spends substantial effort on interpreter compatibility for 13480, reaching the relevant source only at step 15; its submitted patch excludes those compatibility edits, so its local environment and the patch alone are different artifacts. The separate moulinette run nevertheless validates the submitted patch on 13480. Gemini's Unicode task demonstrates submission despite visible failures and is also rejected by the moulinette.

Ling's nine-cycle gap on 20916 is not simply wasted work: its first passing subset misses a broader regression. The broader suite finds one failure at step 9, then passes at 13 after the regex is tightened at 11; it submits at 16. Relative to the first broader-suite pass at 13 there are two intervening cycles; relative to the final targeted pass at 14 there is one. This is useful additional validation, even though the first-subset metric is large.

The moulinette validates Gemma-13480 and Gemma-18189, even though their in-agent suite summaries are truncated; their first-passing-iteration metrics remain unobservable. Gemma's 20916 trace repeats successful regex/printing probes without running a suite or submitting. Nemotron spends many iterations repairing its execution environment on 13480 and analyzing Unicode cases on 20916; on the latter it reaches passing targeted tests but fails to submit. Fast API responses alone therefore do not ensure efficient end-to-end task completion.

## 5. Ablation study

**[TODO: Run ablation study]** No complete before/after pair exists for the same model **and the same task** in the retained files. There is only one saved solution per model/task. Existing prompt differences cannot supply a controlled causal comparison because the Ling tasks using the revised prompt differ from the task using the original prompt.

### Observed configurations

The `system_prompt` fields have exactly two distinct values. The SHA-256 hashes below identify the full prompt including the sandbox/tool manual.

| Prompt | Full `system_prompt` SHA-256 | Observed runs | Observed instructions |
| --- | --- | --- | --- |
| A | `741255ca5d81cf8d4562cf5c3244c95baa952931e960c94195281136bfe1abc6` | All ERNIE, Gemini, Gemma, Nemotron runs; Ling-20916 | General autonomous Python agent; inspect/implement/test; create ./output; finish via final_answer. |
| B | `c941ae33cbc9d34ac7fa148f66a1201dc30b035a5ac38a6daa085d4dbf5e32de` | Ling-13480 and Ling-18189 | SWE-bench-specific; every response must invoke a tool; reproduce first; minimal tracked-file edits; never create ./output; test, remove temporary files, submit the final git diff. |

The sandbox/tool manual after the instruction prefix is identical between A and B. Logs also reveal 20-second retry waits for ERNIE/Gemini versus 10 seconds for Gemma/Ling/Nemotron, as well as native-tool fallback for Gemini. Neither difference is a paired ablation. The revised prompt is not proof of improved behavior: Ling edits before reproduction on both B runs despite its reproduce-first instruction.

### Exact missing comparisons

Use `inclusionai/ling-3.2-flash:free` at `https://openrouter.ai/api/v1` for all rows. Copy the full saved prompt identified by A or B; keep task JSON, model, endpoint, tool schemas, agent revision, generation parameters, interpreter/container setup, budgets, and retry/key policy identical between the two conditions. Preserve each new run separately so no existing evidence is overwritten.

| Task | Existing A evidence | Existing B evidence | Missing run to complete the retained pair | Before → after metrics |
| --- | --- | --- | --- | --- |
| `sympy__sympy-13480` | Missing | [Ling-13480](#evidence-ling-13480) | Run prompt A on this exact task with Ling | [TODO: iterations, input/output tokens, seconds, retries, availability, test verdict, intermediary metrics] |
| `sympy__sympy-18189` | Missing | [Ling-18189](#evidence-ling-18189) | Run prompt A on this exact task with Ling | [TODO: same measurements] |
| `sympy__sympy-20916` | [Ling-20916](#evidence-ling-20916) | Missing | Run prompt B on this exact task with Ling | [TODO: same measurements] |

Those are the missing counterparts in the existing artifact matrix. Because the effective historical revision and all launch parameters are not retained, a defensible controlled experiment should freshly run **both A and B on each of the same three tasks** under one pinned configuration, and keep the historical runs as context. Obtain external moulinette verdicts for both conditions. No ablation effect size or before/after improvement can be calculated from the current evidence.

## 6. Conclusions

**Pipeline recommendation: ERNIE through OpenRouter as the primary model, with Ling as an alternative.** Both have **3/3 moulinette-validated passes**, including valid metric checks. This recommendation follows the retained evaluations; it does not claim that the repository has already deployed the pipeline. The missing controlled ablation and narrow task sample still limit generalization.

ERNIE uses 29 total iterations, 220,002 input tokens, 7,642 output tokens, and 394.491 seconds over the three tasks. It achieves the same validated solve rate as Ling with fewer iterations, less input/output usage, and a shorter total time. The 401/429 errors and 61.70% attempt-level availability remain a practical reliability cost. On 13480 its failed manual regression-patch application causes extra work, although step 10 subsequently inserts the assertions and passes the suite; the final patch also passes the separate moulinette run.

Ling has 3/3 validated passes, and its Unicode trace demonstrates broader regression detection and correction. Its total time is 1,594.296 seconds, with 116 retries and 25.16% observed availability; it is a slower alternative under this benchmark's key/rate-limit conditions. Its mixed prompts mean its aggregate is not a clean same-prompt comparison with ERNIE.

Gemini and Gemma each have **2/3 validated passes**, on 13480 and 18189. If provider diversity requires a Google candidate, Gemini is preferred on measured total time, retry count, and availability: 1,048.171 seconds, 18 retries, and 79.31%, versus Gemma's 2,106.697 seconds, 161 retries, and 27.48%. Gemini uses more total input/output tokens and iterations than Gemma. Its 3/3 agent completion count overstates its 2/3 validated solve rate; the Unicode submission fails patch application and task evaluation. Neither Google model demonstrates a validated pass on all three tasks.

Deprioritize **Gemma and Nemotron for the default pipeline under these observed settings**. Gemma has fewer validated solves than ERNIE/Ling, the highest retry count and total time, and fails to submit the Unicode task. Nemotron has **1/3 validated passes** despite the best availability (88.89%) and lowest mean generation-cycle latency (4,742.524 ms); it uses the most input tokens (803,360) and hits the iteration limit twice. Its Diophantine patch is validated successfully by the moulinette despite local pytest failures, so those local failures are not grounds to reject that particular solution. The reason to deprioritize it is the lower validated solve rate and poor submission discipline across this set.

The remaining required experiment is the controlled ablation in Section 5. Correctness verdicts are available for all 15 historical runs. Token counts measure usage, not money: no pricing, billing records, or complete separate reasoning-token breakdown is stored, so this report makes no monetary cost or verified reasoning-budget claim. Single runs per cell, one repository, hint-rich tasks, different prompts/retry waits, output truncation, and environment-repair behavior limit generalization.

### Why tool exit codes are insufficient

The retained task `eval_script` strings use `set -uxo pipefail` and finish with a `git checkout` cleanup command. They do not use `set -e` or preserve the test command's exit status. A failing test followed by successful cleanup can therefore yield overall exit code 0. Gemini-20916 step 13 demonstrates this: `run_tests()` returns exit code 0 while the retained output contains `test_super_sub F` and `[FAIL]`. Several manual commands also pipe tests to `tail`/`head` without preserving the original status. In-agent test summaries and assertions were inspected directly for intermediary metrics. Final Pass/Fail uses the separate moulinette `FINAL RESULT` block, not the tool exit code; that validator correctly reports `FAILED` for Gemini-20916 despite the script cleanup behavior.

## Backing files verification

All 15 solution files listed below exist in the repository and are tracked by Git. Each has a sibling task JSON, session log, and moulinette `stdout.txt`, linked alongside it; all 15 validation outputs are also tracked by Git. For every run, the top-level input/output token totals equal the sums of step counters, iterations equal the number of steps, and `total_requests` equals `iterations + sum(retries)`. Canonical log HTTP response counts reconcile with all request totals and retry counts. Each moulinette output also matches the solution's task identity, completion claim, exact token/iteration counters, and one-decimal task time. The two additional `.log` files directly under `agent_logs/` are empty and provide no additional runs or ablation evidence.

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
