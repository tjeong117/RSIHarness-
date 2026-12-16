# How much does the starting harness matter?

[Open the system guide](system.html#comparison) · [Original held-out study](benchmarks.md) · [Implementation](../experiments/controls.py)

The frozen harness solved 52 of 60 water-jug attempts and 60 of 72 bracket attempts. Regular Qwen led on travel. SQL kept the human starting point after three rejected edits.

This is an exploratory rerun on the original 90 local test cases, repeated three times per setup. The human and frozen configurations were loaded from the original snapshots and run again. Their new scores can differ from the [first study](benchmarks.md). No model weights, snapshots or verifiers changed. GLM was off. These questions have already been evaluated, so this comparison adds no independent test cases.

## Paired results

Qwen was the executor in every setup. “Human” describes who wrote the starting prompt. “Frozen” describes the version that survived development. Change is measured in percentage points (pp).

| Benchmark | Minimal | Regular | Human | Frozen | Change from regular | Change from human |
|---|---:|---:|---:|---:|---:|---:|
| [Water jugs](../experiments/jugs/freeze.json) | 0/60 · 0.0% | 0/60 · 0.0% | 20/60 · 33.3% | 52/60 · 86.7% | +86.7 pp | +53.3 pp |
| [Bracket completion](../experiments/dyck/freeze.json) | 0/72 · 0.0% | 1/72 · 1.4% | 0/72 · 0.0% | 60/72 · 83.3% | +81.9 pp | +83.3 pp |
| [Travel assistant](../experiments/bfcl/freeze.json) | Same as regular | 33/54 · 61.1% | 30/54 · 55.6% | 29/54 · 53.7% | -7.4 pp | -1.9 pp |
| [Text to SQL](../experiments/bird/freeze.json) | 10/84 · 11.9% | 43/84 · 51.2% | 47/84 · 56.0% | 47/84 · 56.0% | +4.8 pp | Shared |

Compare **regular against human** for the effect of the human-written task guidance. Compare **human against frozen** for what the improvement loop added. Both comparisons include run-to-run variation.

The SQL selection and the human starting point are identical. Their shared result was measured once per repeat. Any SQL difference from regular Qwen reflects the starting prompt and run variation. GLM did not earn that difference.

| Frozen compared with regular | Paired wins | Paired losses | Approx. 95% interval in pp |
|---|---:|---:|---:|
| Water jugs | 52 | 0 | +76.7 to +95.0 |
| Bracket completion | 59 | 0 | +73.6 to +90.3 |
| Travel assistant | 2 | 6 | -20.4 to +1.9 |
| Text to SQL | 13 | 9 | -9.5 to +17.9 |

A win means frozen passed a question that regular missed on the same repeat. Losses reverse that direction. [The paired bootstrap](../rsi/report.py) resamples questions 10,000 times, keeping all three repeats together. The intervals describe variation across these local questions. They omit uncertainty from learning again, changes in providers and correlations between tasks in one domain.

## What changed between setups

| Setup | What Qwen receives |
|---|---|
| **Minimal** | Output instructions and the benchmark task. No optional puzzle tools. SQL keeps schema inspection because the question omits the schema. Travel requires simulator APIs, so it shares the regular run. |
| **Regular** | The format instructions and all native benchmark tools. The executor still provides the budget contract, typed submission where applicable, a retry and a final request reserved for submission. |
| **JavaScript** | Regular plus a general `run_javascript(code)` tool on Jugs and Dyck. Qwen has to decide whether to use it and write the code. |
| **Guided JS** | A separate follow-up with the same JavaScript setup and one explicit instruction to use it. |
| **Human** | The original benchmark-specific starting prompt and native tools. No artifacts learned by GLM. |
| **Frozen** | The original selected prompt, memory, tool or workflow on top of the native tools. Live Qwen still has to submit an answer. |

The [main runner](../experiments/controls.py) rotated arm order across questions and repeats. The [guided follow-up](../experiments/guided.py) ran separately after low tool use in the first comparison. It is a descriptive sensitivity check. It did not select or replace the original harness.

### Did Qwen use a general coding tool?

Qwen saw the same public input fields and the same QuickJS worker limits as the reusable helpers. The guided follow-up added this instruction to both puzzle prompts.

> Use run_javascript to compute your answer before submitting. Write the code yourself using the input fields in the tool description.

| Puzzle | Setup | Attempts calling JavaScript | Passed among callers | Passed overall | Cost |
|---|---|---:|---:|---:|---:|
| Jugs | JavaScript | 7/60 | 6/7 | 10/60 · 16.7% | $0.1391 |
| Jugs | Guided JS | 26/60 | 22/26 | 26/60 · 43.3% | $0.1917 |
| Dyck | JavaScript | 16/72 | 4/16 | 4/72 · 5.6% | $0.1928 |
| Dyck | Guided JS | 45/72 | 10/45 | 10/72 · 13.9% | $0.2486 |

An explicit instruction increased JavaScript use from 7 to 26 attempts on Jugs and from 16 to 45 on Dyck. It still required Qwen to write code for each problem. On Jugs, guided Qwen solved 26/60 for $0.1917. The frozen harness reused one solver and solved 52/60 for $0.0835. On Dyck the corresponding scores were 10/72 and 60/72. These costs cover execution. Developing the frozen tools incurred a separate [up-front cost](benchmarks.md#development-and-test-resources).

## Which failures mattered?

**Water jugs.** Native simulation checks a proposed plan. It cannot search for one. On the 60 regular attempts Qwen never called the simulator. The human prompt asked Qwen to check a plan and it called the simulator in 21 attempts. Frozen Qwen called the reusable search tool in 52 attempts and passed all 52. The remaining eight exhausted the output budget before calling the solver.

**Bracket completion.** The runner supplied the result of the learned parser before Qwen began. Qwen still had to submit that value. The 12 remaining frozen failures exhausted the output limit. Across all 660 puzzle attempts in the main comparison, 510 failures produced no submission. Just three returned an incorrect answer. The output cap limits what these results say about a model with a larger budget.

**Travel.** The edited memory gained three attempts and lost four versus the human configuration. Three losses came from the same scenario, `multi_turn_base_154`. On turn two, all three frozen attempts found the nearest airport but omitted `get_flight_cost`. Both starting configurations made that call in every repeat. The [response check](../rsi/benchmarks/bfcl.py) requires the simulated tool results. A text reply alone cannot fill the gap. All activity was simulated. The memory’s advice about acting on a plausible match would be inappropriate in a real booking system.

**SQL.** Adding read-only execution to schema inspection moved the score from 10/84 to 43/84 with the same output instruction. On case 54, the schema-only agent used a full deck name in its first query. The regular agent inspected distinct values and discovered that the field contained a single-letter code. These are baseline tools. The original learning loop rejected every SQL edit.

The read-only SQL tool gained 34 attempts and lost one against schema inspection alone. The estimated change was +39.3 pp with an approximate 95% interval of +26.2 to +53.6 pp. All 84 regular attempts called both schema inspection and SQL execution. The human prompt added 13 wins and nine losses over regular, a much smaller difference with an interval that crosses zero.

Two human SQL attempts reached the 120-second limit. Question 234 timed out in repeat 1, and question 198 timed out in repeat 3. They count as failures. Their final requests had no returned usage records. The spending guard reserved a combined $0.1104 for those two requests. Reported charges below include only prices returned by the API.

## Score, variance and resources

Run columns give the number correct on each repeat. Mean accuracy and sample SD are computed across three repeats. SD is in percentage points. Counts, token use and API spend are totals for those repeats. Seconds are elapsed time per attempt, including tool use and grading. The human and frozen SQL entries share one bill.

| Task | Setup | Runs 1 / 2 / 3 | Mean ± SD | Requests | Input tokens | Output tokens | Mean sec | USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Jugs | Minimal | 0 / 0 / 0 | 0.0% ± 0.0 | 60 | 26,732 | 122,880 | 7.17 | $0.1149 |
| Jugs | Regular | 0 / 0 / 0 | 0.0% ± 0.0 | 60 | 31,896 | 122,880 | 5.79 | $0.1144 |
| Jugs | JavaScript | 2 / 4 / 4 | 16.7% ± 5.8 | 85 | 114,331 | 137,104 | 9.05 | $0.1391 |
| Jugs | Guided JS | 11 / 8 / 7 | 43.3% ± 10.4 | 150 | 354,700 | 166,187 | 11.17 | $0.1917 |
| Jugs | Human | 6 / 6 / 8 | 33.3% ± 5.8 | 83 | 82,970 | 117,549 | 5.94 | $0.1157 |
| Jugs | Frozen | 17 / 17 / 18 | 86.7% ± 2.9 | 158 | 170,864 | 69,953 | 4.71 | $0.0835 |
| Dyck | Minimal | 0 / 0 / 0 | 0.0% ± 0.0 | 72 | 32,169 | 147,456 | 5.95 | $0.1366 |
| Dyck | Regular | 0 / 0 / 1 | 1.4% ± 2.4 | 73 | 37,775 | 149,237 | 6.15 | $0.1388 |
| Dyck | JavaScript | 1 / 0 / 3 | 5.6% ± 6.4 | 144 | 200,185 | 187,804 | 8.90 | $0.1928 |
| Dyck | Guided JS | 3 / 4 / 3 | 13.9% ± 2.4 | 241 | 397,558 | 219,096 | 15.55 | $0.2486 |
| Dyck | Human | 0 / 0 / 0 | 0.0% ± 0.0 | 72 | 36,993 | 147,456 | 6.04 | $0.1371 |
| Dyck | Frozen | 18 / 19 / 23 | 83.3% ± 11.0 | 116 | 94,479 | 49,087 | 3.54 | $0.0555 |
| BFCL | Regular | 11 / 11 / 11 | 61.1% ± 0.0 | 496 | 2,465,205 | 141,783 | 17.59 | $0.4016 |
| BFCL | Human | 11 / 9 / 10 | 55.6% ± 5.6 | 502 | 2,480,909 | 136,462 | 14.00 | $0.3998 |
| BFCL | Frozen | 9 / 10 / 10 | 53.7% ± 3.2 | 496 | 2,551,829 | 115,742 | 19.04 | $0.3875 |
| BIRD | Minimal | 3 / 3 / 4 | 11.9% ± 2.1 | 168 | 184,885 | 132,307 | 15.78 | $0.1413 |
| BIRD | Regular | 16 / 14 / 13 | 51.2% ± 5.5 | 514 | 1,199,538 | 152,178 | 21.03 | $0.2778 |
| BIRD | Human / frozen | 14 / 18 / 15 | 56.0% ± 7.4 | 516 | 1,221,306 | 156,707 | 28.57 | $0.2846 |

| Phase | Attempts | Requests | Tokens | Wall sec | Parent CPU sec | API spend |
|---|---:|---:|---:|---:|---:|---:|
| Rotated comparison | 1,074 | 3,615 | 13,018,651 | 2,071.5 | 111.7 | $3.1210 |
| Guided JS | 132 | 391 | 1,137,541 | 385.4 | 5.7 | $0.4403 |

OpenRouter returned prices for 4,004 of 4,006 Qwen calls, totaling **$3.5613**. Cost and token totals exclude missing receipts. The ledger still held **$0.1104** against the spending cap. The [original study](benchmarks.md#efficiency-and-scope) cost $2.789 separately. CPU covers the runner and excludes helper subprocesses. Remote GPU time was unavailable. Every turn used the [same settings](../rsi/ledger.py) and [executor](../rsi/executor.py), with a maximum of seven requests, a 2,048-token output limit per request including reasoning, a 48,000-token usage limit and a 120-second turn timeout. Up to eight cases ran concurrently.

## Reproduce or audit

The [main evidence](../experiments/controls.json) and [guided evidence](../experiments/guided.json) include per-question pass bits in repeat order, tool-use counts, error types, billing totals and snapshot identifiers. Each three-character string is one case. For example, `101` means pass, fail, pass. A tool counts once per attempt where it was explicitly called. Automatic prefetch is excluded.

Run this offline after installing the locked dependencies. It verifies the comparisons without an API key or benchmark data.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m unittest tests.test_controls
```

For a new paid run, follow the [setup instructions](../README.md#run-it) and choose empty output folders. Reusing a folder resumes completed attempts and retains its spending cap. The score command reads saved results locally. The two paid commands have separate budgets.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m experiments.controls --out runs/new-controls --budget 4
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m experiments.score runs/new-controls
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m experiments.guided --out runs/new-guided --budget 1
```

Outputs are `runs/new-controls/controls.json` and `runs/new-guided/guided.json`. A paid replay can yield different results because model responses and providers vary. The original learn and replay commands do not depend on these extras.
