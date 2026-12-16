# Can better feedback improve a travel assistant?

[Original evaluation](benchmarks.md) · [Baseline comparison](controls.md) · [Frozen configurations and outcomes](../experiments/bfcl/review.json) · [Qwen replay](../experiments/travel.py)

**The reviewer changes produced no measurable gain in travel accuracy.** The revised reviewers kept the human baseline, which solved 21/24 attempts. The preceding reviewer selected a memory that also solved 21/24. Showing GLM both versions of the same turn helped it diagnose a failed booking. Its proposed remedy still failed that conversation.

## What changed

All reviewers started from the same 6/12 development run with the same human-written Qwen prompt, simulator, request limits and grader. GLM could suggest up to four changes. The runner kept an edit only if it added a success and preserved all previous successes. A failed review also ended a run.

| Reviewer | Candidate scores out of 12 | Kept | What happened |
|---|---|---:|---|
| Previous reviewer, version 6 | 8 | 8 | Memory fixed two cases. GLM exhausted its proposal retries in the next review. |
| Revised prompt | 7 | 6 | Two gains and a timeout on a previously solved case. GLM stopped after the rejection. |
| Revised prompt and simulator diagnostics | 7, 8 | 6 | Both edits lost the same case. GLM cited a later turn in its stop explanation. |
| Paired turn evidence, exploratory | 7, 8, 6 | 6 | Reused the two batches above. GLM received the first broken turn from both versions and tried one further edit. A third consecutive rejection ended learning. |

The version 6 [prompt history](../experiments/study.json) records the control. The [revised prompt](../rsi/glm.md) asks for evidence of a recurring problem before writing general memory. The [diagnostics](../rsi/diagnostics.py) replay failures in copies of the simulator and report differing fields without supplying reference values. In one development example two reviewers blamed authentication. The mismatch involved the card expiration field. GLM could also call `replay_turn` to test a replacement sequence. It used trace inspection and received automatic diagnostics, but **never called the optional replay tool** during these runs.

The [paired evidence](../rsi/reviewer.py#L32) came from an engineering change after observing the diagnostic run. It shows up to three losses from the last rejected batch. Each pair includes the previous observation and bounded tool arguments from both attempts at the first failed turn. This follow-up shares two earlier batches and is not an independent learning run.

### A concrete failure on development case 165

1. The previous turn identified the departure airport as CRH. The passing run used it. With a rejected edit, Qwen tried SFO and LAX instead.
2. The reviewer originally received a summary of the winner's last turn and only the ID of the lost case in the rejection record. Its explanation referred to turn index 4, the fifth turn. The original log contains tool names only, so we cannot verify which arguments GLM provided when inspecting traces. The second rejected run ended at turn three.
3. When shown both runs at turn three, GLM proposed reusing the airport returned by the lookup. Qwen still failed to book the flight. The runner rejected the change.
4. In a separate local check, replacing the first attempted origin with the preceding observation made that turn pass for both first-round failures. A live retry of the entire case gave the human baseline 1/3 and the prompt-only candidate 0/3. These checks did not change the promotion decisions.

This simulator can reward a guessed default or an exact reference action. One rejected memory even advised acting on a booking match despite conflicting details. Keep these learned policies confined to simulation.

## Evaluation on eight additional conversations

We used all eight supported scenarios outside the original 12 development and 18 test cases. Four involve tickets, three use travel alone and one also uses messaging. Each configuration ran three times with Qwen alone. An entire conversation must pass. Each scenario contributes three correlated observations. The starting configuration, the originally published memory and the new selections were fixed before the first test call.

| Configuration | Passed by repeat | Total | Mean ± SD | Requests | Input / output tokens | Mean seconds | Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| Regular Qwen | 6 / 6 / 6 | 18/24 | 75.0% ± 0.0 pp | 254 | 1,243,213 / 70,995 | 15.1 | $0.2043 |
| Human baseline and all revised selections | 7 / 7 / 7 | 21/24 | 87.5% ± 0.0 pp | 260 | 1,273,268 / 65,872 | 14.5 | $0.2026 |
| Published travel memory (v2) | 7 / 7 / 6 | 20/24 | 83.3% ± 7.2 pp | 262 | 1,339,337 / 66,921 | 14.4 | $0.2104 |
| Previous reviewer control (v6) | 8 / 6 / 7 | 21/24 | 87.5% ± 12.5 pp | 275 | 1,429,628 / 75,741 | 19.3 | $0.2351 |

The prompt-only, diagnostic and paired reviewers all returned the **same human baseline**. Their identical configurations share one measurement. The published memory came from an earlier version 2 review. The version 6 reviewer was the control immediately before this experiment. Scores from the [earlier 18 scenarios](controls.md) describe different questions.

Against version 6, the revised selection gained one attempt on case 177 and lost one on case 168. The change was zero percentage points, with an approximate 95% paired bootstrap interval from −12.5 to +12.5 points. The [estimator](../rsi/report.py) resamples scenarios, keeping repeats together. All three wins over regular Qwen came from the same scenario, case 180. That difference was already present with the human prompt. Eight scenarios give a limited estimate of generalization.

### What changed the verdict?

In repeat one of case 168, the human baseline and version 6 memory sent the same simulated message. Both received a successful send result. Only the memory run first called `message_login`. In an offline replay, adding that login to the human trace made the turn pass. Removing it from the other trace produced the missing-response error. The [grader](../rsi/benchmarks/bfcl.py#L154) checks required API results as well as final state. This example measures compliance with the reference procedure.

### Rejected edits, measured separately

All four rejected edits were frozen for a diagnostic comparison before testing. None qualified for promotion. These observations never fed back into learning or model selection.

| Configuration | Passed by repeat | Total | Mean ± SD | Requests | Input / output tokens | Mean seconds | Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| Prompt only, round 1 | 7 / 7 / 7 | 21/24 | 87.5% ± 0.0 pp | 273 | 1,399,190 / 72,433 | 17.4 | $0.2228 |
| Diagnostics, round 1 | 7 / 6 / 7 | 20/24 | 83.3% ± 7.2 pp | 265 | 1,350,812 / 67,899 | 15.8 | $0.2125 |
| Diagnostics, round 2 | 7 / 7 / 7 | 21/24 | 87.5% ± 0.0 pp | 260 | 1,300,271 / 61,933 | 13.5 | $0.2016 |
| Paired evidence, round 3 | 7 / 7 / 7 | 21/24 | 87.5% ± 0.0 pp | 263 | 1,334,365 / 64,770 | 13.6 | $0.2080 |

## Cost and reproducibility

The following costs count each new call once. The previous reviewer row includes the shared 12-case baseline ($0.0918). Branch times overlap and should not be added to estimate elapsed time.

| Phase | Requests | Input / output tokens | Wall / CPU seconds | GLM share | Total API cost |
|---|---:|---:|---:|---:|---:|
| Previous reviewer including baseline | 247 | 1,244,215 / 65,509 | 345.3 / 2.9 | $0.0280 | $0.2177 |
| Prompt, additional | 129 | 650,059 / 30,436 | 290.6 / 1.4 | $0.0265 | $0.1232 |
| Diagnostics, additional | 241 | 1,222,233 / 63,675 | 368.1 / 2.6 | $0.0465 | $0.2452 |
| Paired evidence, additional | 117 | 593,452 / 30,261 | 41.7 / 1.2 | $0.0022 | $0.0947 |
| Single-case retry | 64 | 345,915 / 22,652 | 187.9 / 0.8 | $0.0000 | $0.0631 |
| Frozen comparison | 2,112 | 10,670,084 / 546,564 | 581.4 / 24.2 | $0.0000 | $1.6972 |

Development and the retry cost $0.7439, including $0.1031 for GLM. All eight Qwen configurations together cost $1.6972 to evaluate. Running the selected configuration alone cost $0.2026 of that amount. The total of $2.4411 excludes $0.0678 reserved for one timed-out request with no returned price.

The development conditions shared one baseline, and the exploratory branch reused two batches. Costs count each live call once. The original reviewer allowed eight concurrent cases and the follow-ups allowed four. Evaluation allowed eight concurrent cases. All conditions used the same limits per Qwen turn. CPU time covers the parent process. GPU time was unavailable.

The [record](../experiments/bfcl/review.json) includes the source hashes, hypotheses, outcomes, accepted and rejected configurations, and three pass bits per test case. A bookkeeping correction filled in the subtotal for the shared baseline, already counted in the total. The [offline audit](../tests/test_controls.py) reconstructs the pre-evaluation hash with the former subtotal to check that all other fields match.

The following command makes paid requests. Use a fresh output path and the [project setup](../README.md#run-it). It replays every distinct configuration, including the four diagnostics. It never calls GLM.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m experiments.travel --out runs/travel-replay --budget 3.10
```
