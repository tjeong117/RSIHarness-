# A harness that learns between batches

[System guide and source reader](docs/system.html) · [Original results](docs/benchmarks.md) · [Regular baselines](docs/controls.md) · [Travel follow-up](docs/travel.md) · [Round history](walkthrough.html)

Qwen executes tasks. GLM proposes changes to Qwen’s harness during development. The runner decides which changes to keep. Both agents use Pydantic AI. Neither model’s weights change.

**Download the [system guide](docs/system.html) and open it in a browser.** Click through the loop, inspect a rejected proposal and compare Qwen with and without the learned tools. The guide includes a searchable copy of the relevant code and evidence. It works offline. Use the Print button to save a PDF.

The original study compared a **human-written starting configuration** with the version selected by GLM experiments. The [follow-up comparison](docs/controls.md) adds **regular Qwen** with native tools and only the task format in its instructions. It also tests minimal tools and a general JavaScript tool. All configurations use the same executor and graders. The follow-up ran on the existing test cases with no further learning.

In the follow-up, even when prompted to write JavaScript, Qwen solved 26/60 Jugs attempts and 10/72 Dyck attempts. Reusing GLM’s frozen tools and instructions yielded 52/60 and 60/72. Travel memory showed no reliable improvement. Each benchmark learned its own artifacts.

In an [earlier SQL development pilot](docs/benchmarks.md#sql-development-pilots), GLM enabled schema inspection and read-only queries, raising Qwen from **0/100 to 44/100**. The human-designed harness solved **50/100**. In the main study, Qwen started with those tools and no GLM edit qualified for promotion.

## Follow one iteration

1. **Run Qwen.** [Study.learn](rsi/loop.py#L85) starts with the benchmark’s prompt and tools. [Study.batch](rsi/loop.py#L53) runs each task in a fresh environment with one harness version.
2. **Review the batch.** [reviewer.py](rsi/reviewer.py) gives GLM a compact record for every task, prior edits and results. It highlights the first failing turn. After a regression the reviewer compares that same turn in the passing and failing runs for up to three lost cases.
3. **Try one candidate.** GLM returns a structured proposal. The runner validates the edit and reruns the same development questions. It compares against the saved outcomes of the current winner. It retains each proposal and its gains and losses, including rejections.
4. **Promote or revert.** [compare](rsi/loop.py#L23) requires at least one new success and zero lost successes. The next review starts with the last accepted version. When development ends, the runner freezes it.

**After the loop**, measure transfer on a separate set. [Study.evaluate](rsi/loop.py#L163) tests the baseline and frozen selection on unseen cases with Qwen alone. It alternates arm order and repeats three times. Identical configurations share a single arm.

## Code map

| Responsibility | Open this file | Look for |
|---|---|---|
| Command and freeze checks | [rsi/__main__.py](rsi/__main__.py) | `run`, `fingerprint`, `open_frozen` |
| Batch scheduling, acceptance and rollback | [rsi/loop.py](rsi/loop.py) | `Study.learn`, `compare`, `Study.evaluate` |
| GLM instructions | [rsi/glm.md](rsi/glm.md) | Exact current prompt, loaded at startup |
| Information sent to GLM | [rsi/reviewer.py](rsi/reviewer.py#L17) | `card`, `regressions`, `review`, agent registration and limits |
| Travel development replay | [rsi/diagnostics.py](rsi/diagnostics.py) | `replay`, `changed_fields`, `simulator_tool` |
| GLM tools and proposed operations | [rsi/glm_tools.py](rsi/glm_tools.py) | `development_tools`, `preview`, `Proposal.apply` |
| Editable Qwen configuration | [rsi/artifacts.py](rsi/artifacts.py) | `Harness.instructions`, `Change.apply`, `Program.bind` |
| Qwen execution and generated tools | [rsi/executor.py](rsi/executor.py) and [rsi/worker.py](rsi/worker.py) | `make_agent`, `attempt`, isolated QuickJS execution |
| Tasks, native tools and grading | [Jugs](rsi/benchmarks/jugs.py), [Dyck](rsi/benchmarks/dyck.py), [BFCL](rsi/benchmarks/bfcl.py), [BIRD](rsi/benchmarks/bird.py) | `prompt`, `public`, `tools`, `grade` in each adapter |
| Cost and statistics | [rsi/ledger.py](rsi/ledger.py) and [rsi/report.py](rsi/report.py) | `Ledger.reserve`, `Ledger.settle`, `summary`, `paired` |
| Optional baseline experiments | [experiments/controls.py](experiments/controls.py), [guided.py](experiments/guided.py) and [score.py](experiments/score.py) | `arms_for`, `ControlTask.tools`, `GUIDANCE`, `arm_stats` |

## What GLM can call

GLM gets two general investigation tools, one additional tool for travel simulations and one structured output. The first two requests can use investigation tools. The runner reserves the remaining requests for a proposal and corrections.

| Interface | What it does |
|---|---|
| [`inspect_trace(task_id, round_number=-1, turn=0)`](rsi/glm_tools.py#L68) | Returns a recorded development turn, including the submitted answer, error and tool trace. The default selects the current winner. Round 0 selects the baseline. |
| [`try_tool(task_id, code, data="")`](rsi/glm_tools.py#L85) | Runs a JavaScript helper on public development input. A typed, single-turn answer can receive a verifier verdict. A preview never changes a score. |
| [`replay_turn(task_id, turn, calls)`](rsi/diagnostics.py#L85) | On BFCL only, replay completed turns in a private simulator copy and replace one turn with up to six native calls. Return a turn verdict, field paths and simulated tool outputs. |
| [`propose`](rsi/glm_tools.py#L9) | Returns evidence, a hypothesis and one operation. The runner validates the resulting candidate and owns promotion. |

GLM can replace the base prompt, write always-on memory, install a keyword-triggered skill, generate one callable tool or change the workflow. It can also combine two rejected edits of different kinds or stop. The full instructions live in [glm.md](rsi/glm.md). [Study history](experiments/study.json) preserves the original prompts and source hashes. The [travel study](docs/travel.md) explains the later changes to the reviewer. The original frozen Qwen code and benchmark records are unchanged.

Qwen gets its native benchmark tools plus the selected artifacts. For example, GLM used `try_tool` to test code and Qwen could later call [`solve_jugs`](experiments/jugs/freeze.json). The helper runs in a separate QuickJS process with a 16 MiB limit, 250 ms of JS time, a two-second process timeout and no host callbacks. Qwen must still submit its answer.

**Two kinds of memory serve different purposes.** GLM sees previous experiments in `lessons.json`, including failed ideas. Qwen sees only the current harness’s `memory` field rendered as a MEMORY.md section. See the [travel memory](experiments/bfcl/freeze.json) and the [six-round Dyck history](experiments/dyck/results.json).

## Run it

Use macOS or Linux with `uv` and `curl`. The frozen run pins Python 3.11.15 via the command below, SQLite 3.53.1 via the runtime check, package versions via [requirements.lock](requirements.lock), and the evaluation sources and splits via SHA-256. Use the uv-managed Python build if the system SQLite differs.

**Free audit.** After installing the packages, this checks all four snapshots, the promotion history, three-repeat calculations, costs and mock agent loops offline. No API key or benchmark files are needed.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m unittest tests.test_results tests.test_loop tests.test_receipts tests.test_controls
```

**One-command live replay.** Set `OPENROUTER_API_KEY` in the environment or a local `.env` first. This costs money. It loads the supplied snapshots and reruns the held-out comparisons. No GLM client is created. A clean run originally cost $1.46 across all arms. Use a new output path for a new experiment.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m rsi replay --out runs/replay --budget 6
```

Pass a benchmark name after `replay` to run just one. To supply new cases, use `replay jugs --cases unseen.json --out runs/unseen`. The file is a JSON list such as `[{"jug_capacities":[3,5,7],"target":2}]`. For the other adapters, supply a list of unused BIRD question IDs, BFCL scenario IDs or zero-based Dyck indices supported by the pinned datasets. [Case validation](rsi/benchmarks/heldout.py) excludes the packaged development and test cases. External cases are accepted only for frozen replay.

**Fresh learning.** Use the same output path for both commands below. Omit the benchmark name to cover every benchmark. Reusing a path resumes completed work and shares one spending cap. The first run downloads pinned public assets. BIRD alone needs a 764 MiB archive and roughly 1.4 GiB of extracted databases. For full integration tests, including all upstream checkers and the two generated helpers, use `python -m unittest discover -s tests` in the locked environment.

```sh
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m rsi learn dyck --rounds 6 --out runs/fresh --budget 1
uv run --no-project --python 3.11.15 --with-requirements requirements.lock python -m rsi evaluate dyck --out runs/fresh --budget 1
```

The OpenRouter IDs are `qwen/qwen3.6-35b-a3b` and `z-ai/glm-5.3`. The endpoint is configured in [ledger.py](rsi/ledger.py). Providers can vary even at temperature zero. Replaying a frozen comparison reproduces the protocol. Fresh learning can produce different artifacts.

## Limits and saved records

Each Qwen turn has seven requests including a reserved final request, up to 2,048 output tokens per request including reasoning, a 48,000-token usage limit and 120 seconds. GLM gets five requests, a 70,000-token usage limit and 160 seconds per review. Up to eight independent cases run concurrently. Cost reservations persist across restarts in `calls.jsonl`. The budget applies to the output directory, up to $6.

Learning stops on a solved batch, a GLM stop, a review failure, three consecutive rejections or the round limit. The default is four rounds and the maximum is six. Use a fresh directory for a new learning run after changing reviewer code. The development configuration fingerprints the reviewer files. Frozen replay checks the executor, benchmark, package versions, runtime settings and split separately.

The [packaged evidence](experiments/) includes the splits, frozen configurations and summaries for each benchmark. Raw conversations and private run receipts stay under the local output directory. See [benchmark results](docs/benchmarks.md) for the score tables, experiment history, limitations and upstream sources.
