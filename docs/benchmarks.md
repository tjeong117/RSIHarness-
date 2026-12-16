# Benchmark results

[System guide](system.html) · [Code map](../README.md) · [Interactive walkthrough](../walkthrough.html)

This page covers the original frozen evaluation. The [follow-up on regular baselines](controls.md) reran the frozen configurations alongside simpler versions on the same local questions. The two sets of scores are reported separately.

GLM beat the human-designed baseline on two of the four frozen benchmark subsets. The largest gains came from generated algorithms. Revised memory tied on new travel conversations. SQL kept the human-designed harness after [earlier pilots](#sql-development-pilots) showed large gains over a bare starting point.

**Baseline** means Qwen using the human-designed starting configuration. Qwen answered the questions in both arms. The frozen version uses the same Qwen model with the artifacts selected on development cases. The reviewer is absent during the test.

## Frozen results

There were 90 distinct held-out cases. Scores list correct answers in three runs on the same cases. The percentages give the mean and sample standard deviation across runs. Every live arm had the same Qwen model, native tools and limits.

| Local evaluation | Questions | Human baseline | Frozen selection | Change in percentage points | Paired wins / losses |
|---|---:|---|---|---:|---:|
| [Reasoning Gym Jugs](../experiments/jugs/results.json) | 20 | 7, 8, 5 · 33.3% ± 7.6 | 19, 18, 19 · 93.3% ± 2.9 | **+60.0** | 39 / 3 |
| [BBH Dyck languages](../experiments/dyck/results.json) | 24 | 0, 0, 0 · 0.0% ± 0.0 | 19, 21, 21 · 84.7% ± 4.8 | **+84.7** | 61 / 0 |
| [BFCL travel](../experiments/bfcl/results.json) | 18 | 10, 9, 9 · 51.9% ± 3.2 | 10, 9, 9 · 51.9% ± 3.2 | 0.0 | 3 / 3 |
| [BIRD Mini-Dev](../experiments/bird/results.json) | 28 | 17, 15, 17 · 58.3% ± 4.1 | Same harness | No edit promoted | One shared run per repeat |

The approximate 95% intervals for the paired changes were +36.7 to +78.3 points for Jugs, +73.6 to +94.4 for Dyck and −11.1 to +14.8 for BFCL. [The estimator](../rsi/report.py) resamples questions 10,000 times with their repeats together. It measures variation across these questions, excluding variation in training the harness, related questions in the same domain and future provider changes. These are small, adapted subsets. A win here says little about arbitrary agent tasks or any private evaluation set.

## Development decisions

All scores in the next table are numbers of cases solved on the same development batch. Round 0 is the baseline. A later candidate must gain at least one case and lose none against the current winner. A high score can therefore be rejected.

| Benchmark | Cases | Baseline | Candidates in order | Selected round | Final |
|---|---:|---:|---:|---:|---:|
| [Jugs](../experiments/jugs/results.json) | 20 | 10 | 20 | 1 | 20/20 |
| [Dyck](../experiments/dyck/results.json) | 16 | 0 | 0, 0, 4, 10, 5, 11 | 6 | 11/16 |
| [BFCL](../experiments/bfcl/results.json) | 12 | 5 | 6, 5, 8 | 3 | 8/12 |
| [BIRD](../experiments/bird/results.json) | 16 | 8 | 7, 7, 7 | 0 | 8/16 |

For example, in Dyck, round 4 scored 10/16 but lost one case that round 3 had solved. Round 5 scored 5/16 and also lost one. Round 6 combined both rejected edits, gained seven cases over round 3 and preserved all four earlier wins.

## What changed during development

- **Jugs** went from 10/20 to 20/20. GLM wrote [a breadth-first search tool](../experiments/jugs/freeze.json). Its raw plans verified on 20/20 new puzzles. Qwen called the tool in 57/60 attempts and completed 56. All three losses were the same puzzle, `new00`, where Qwen skipped the helper and ran out of output tokens.
- **Dyck** went from 0/16 to 11/16. A helper was available but rarely called. Automatic delivery exposed another fault. The helper counted braces in a serialized object. The corrected helper and a direct submission prompt each lost a previous success in isolation. GLM combined the exact edits in round six and gained seven without losing any. Its raw outputs passed all 24 longer test cases. Eleven end-to-end attempts exhausted the output budget.
- **BFCL** moved from 5/12 to 8/12 with revised memory. A ticket skill lost an earlier success and was reverted. Frozen memory reduced budget-limit state mismatches from five to two, while ticket queue failures remained at nine in each arm. Its suggestion to act on a plausible booking match is unsafe outside the simulator. No real accounts or services were involved.
- **BIRD** started at 8/16 with schema inspection and read-only SQL. Memory, schema prefetch and a targeted skill each scored 7/16. The last fixed three and broke four. The runner retained the human-designed baseline.

Engineering changes between development phases focused on the **reviewer**. GLM authored the candidate edits. The runner retained scored attempts and retried two failed GLM reviews, one each in SQL and Dyck. The changes gave GLM earlier access to answers in long traces, preview verdicts, prefetch on tool creation and the option to combine prior edits. [Study history](../experiments/study.json) records the prompt versions, costs and provider counts. Each benchmark’s selection was fixed before its local test. Each learned its own artifacts. The reusable component is the learning loop.

A separate [uninterrupted replication](../experiments/dyck/replication.json) started with the final reviewer and an empty harness history. Across six automatic rounds the candidate scores were 1, 8, 10, 13, 12 and 7 out of 16 from an initial zero. The guard kept 10/16 because the 13/16 candidate dropped one success. It cost $0.219. This development-only check did not select the tested snapshot.

## SQL development pilots

On the same 100 development questions, Qwen solved **0/100** with only an answer submission channel. GLM enabled two existing tools for schema inspection and read-only queries. Qwen then solved **44/100**, a gain of 44 percentage points over the bare harness. The human-designed reference solved **50/100**. It used a different prompt and SQL validation retries. Each configuration ran once in this comparison.

A separate pilot disabled both built-in database tools. A shorter prompt left the score at 0/30. GLM then wrote a schema lookup tool over SQLite’s `sqlite_master` table and Qwen solved **7/30**. These pilots used development questions and are excluded from the frozen evaluation scores and costs.

In the [later comparison](controls.md#which-failures-mattered), Qwen had schema access from the start. It solved 10/84 attempts with schema inspection alone and 43/84 with read-only execution added under the same prompt. The human configuration and frozen selection were identical and shared a score of 47/84 across 28 questions repeated three times.

## Held-out execution costs

The figures below cover all three repeats. Mean time is elapsed seconds per attempt. All model calls in this table went to Qwen.

| Arm | Passed | API calls | Input tokens | Output tokens | Mean seconds | Cost |
|---|---:|---:|---:|---:|---:|---:|
| Jugs baseline | 20/60 | 88 | 107,251 | 127,734 | 4.89 | $0.1277 |
| Jugs selected | 56/60 | 163 | 173,605 | 61,296 | 3.97 | $0.0761 |
| Dyck baseline | 0/72 | 72 | 36,993 | 147,456 | 3.84 | $0.1371 |
| Dyck selected | 61/72 | 108 | 87,848 | 55,648 | 2.26 | $0.0606 |
| BFCL baseline | 28/54 | 496 | 2,428,008 | 142,948 | 10.71 | $0.4017 |
| BFCL selected | 28/54 | 497 | 2,517,676 | 116,141 | 9.73 | $0.3872 |
| BIRD shared | 49/84 | 509 | 1,149,943 | 150,964 | 15.72 | $0.2707 |

## Development and test resources

The GLM share is included in development cost. CPU and wall times are seconds for each phase. CPU covers the local parent process and excludes helper subprocesses. Remote GPU time was unavailable.

| Benchmark | Development | GLM share | Dev tokens | Dev wall / CPU | All test arms | Test wall / CPU |
|---|---:|---:|---:|---:|---:|---:|
| Jugs | $0.1006 | $0.0283 | 205,526 | 44.9 / 1.1 | $0.2038 | 91.4 / 3.2 |
| Dyck | $0.2554 | $0.0425 | 460,113 | 271.3 / 2.7 | $0.1978 | 60.7 / 2.9 |
| BFCL | $0.4068 | $0.0403 | 2,508,396 | 130.1 / 5.6 | $0.7889 | 173.7 / 13.3 |
| BIRD | $0.3330 | $0.1339 | 1,109,719 | 301.2 / 14.7 | $0.2707 | 199.7 / 53.7 |

## Efficiency and scope

| Phase | API spend | Included work |
|---|---:|---|
| Main development | $1.096 | 264 Qwen attempts plus GLM reviews, including $0.245 for GLM |
| Held-out experiment | $1.461 | 456 Qwen attempts across the compared arms and shared SQL baseline |
| Frozen execution alone | $0.795 | Subset of the previous row, all 270 selected attempts |
| Startup checks and development replication | $0.232 | Three smoke cases and one additional learning run |
| **Total for this study** | **$2.789** | 3,235 priced requests and 12,017,989 input plus output tokens |

Each benchmark folder contains `split.json` for case membership, `freeze.json` for the exact starting and selected configurations and `results.json` for decisions and receipts. In the development outcome strings, each bit represents one round starting with the baseline. In the test outcomes, each bit represents one repeat, with one string per evaluated arm. See the [cost and prompt history](../experiments/study.json) for the full study.

## Task sources and splits

- [Jugs](https://github.com/open-thought/reasoning-gym/blob/1ac2f636792062624fcaa3a65dcf03772f79ca33/reasoning_gym/algorithmic/jugs.py) uses neutral wording, a typed plan and binary success from the published simulator. New capacity sets include ten with repeated capacities and ten with distinct capacities.
- [BIG-Bench Hard](https://github.com/suzgunmirac/BIG-Bench-Hard/blob/9ee07bd481feebf959a6b59d61ea57bdcf30964d/bbh/dyck_languages.json) uses the published inputs and [exact match](https://arxiv.org/abs/2210.09261) on space-separated closing symbols. Development had 20–49 symbols, test had 51–97. This deliberately stresses longer inputs.
- [BFCL v4](https://github.com/ShishirPatil/gorilla/blob/6ea57973c7a6097fd7c5915698c54c17c5b1b6c8/berkeley-function-call-leaderboard/bfcl_eval/eval_checker/multi_turn_eval/multi_turn_checker.py#L87-L112) uses the base travel, messaging and ticket simulators and upstream state and response checks. An entire conversation must pass.
- [BIRD Mini-Dev](https://huggingface.co/datasets/birdsql/bird_mini_dev/tree/5b256b5a9c17478f06ed6912612e9a14d17065c8) uses SQLite and [the published execution comparison](https://github.com/bird-bench/mini_dev/blob/main/evaluation/evaluation_ex.py#L18-L22). Four development databases and seven test databases are disjoint in this study. Earlier pilots used some of these domains. Previously used SQL questions were excluded.

The supplied project brief also lists SWE-Efficiency. The project discussion selected SQL in its place. No SWE-Efficiency or private evaluation score is claimed.
