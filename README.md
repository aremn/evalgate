# evalgate

[![CI](https://github.com/aremn/evalgate/actions/workflows/ci.yml/badge.svg)](https://github.com/aremn/evalgate/actions/workflows/ci.yml)

Catches LLM agent regressions in CI without failing on random noise.

An agent can answer the same question correctly on one run and wrongly on the next. If CI fails
whenever the pass rate goes down, about half of the harmless changes are blocked. evalgate runs
every case several times, compares the new version with a baseline and says which of three things
is true:

| Verdict | Meaning | Exit code |
| --- | --- | --- |
| `pass` | A drop larger than `--max-drop` (5 points by default) is unlikely. | 0 |
| `regression` | The drop is larger than chance explains, or a critical case failed. | 1 |
| `inconclusive` | The suite is too small to tell. | 3 |

Exit code 2 means that the comparison itself failed, for example because a file is missing.

The third verdict matters: "no significant difference" on ten cases does not mean "no difference".

## Example

```bash
uv sync
uv run evalgate run examples/suite.yaml --out runs/v1.json -- python examples/agent.py 1
uv run evalgate run examples/suite.yaml --out runs/v2.json -- python examples/agent.py 2
uv run evalgate compare runs/v1.json runs/v2.json
```

Version 2 of the example agent refunds orders without looking at them first. Its answers read the
same, but the comparison exits with 1:

> Pass rate change: **-50.0%** (95% interval -75.0% to -8.3%, p = 0.031, 10 cases)
>
> | Case | Baseline | Candidate | Example failure |
> | --- | --- | --- | --- |
> | refund-1 | 100% | 0% | get_order was not called with {'id': '201'} |
> | refund-2 | 100% | 0% | get_order was not called with {'id': '202'} |
> | ... | | | |

The example agent is scripted, so it needs no API key. For a comparison on live models, see
[agent-runs](https://github.com/aremn/agent-runs#live-evaluation).

## Use it in GitHub Actions

```yaml
- uses: aremn/evalgate@main
  with:
    suite: evals/suite.yaml
    baseline: evals/baseline.json
    command: python agent.py
  env:
    OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
```

The report goes to the job summary. A regression fails the job. `inconclusive` is a warning, unless
you set `fail-on-inconclusive: true`. The output `run` is the path of the new run, which you can
commit as the next baseline. [`action.yml`](action.yml) lists all inputs, and
[CI of this repository](.github/workflows/ci.yml) uses the action on both versions of the example.

## Connect an agent

The agent is any command. It reads `{"input": "..."}` from stdin and prints its reply:

```json
{"output": "Order 101 is on its way.", "tool_calls": [{"name": "get_order", "arguments": {"id": "101"}}]}
```

A suite is a YAML file. Checks look at the answer and at the tools the agent used, because a
correct-sounding answer can hide a skipped step:

```yaml
cases:
  - id: refund-1
    input: Refund order 201
    checks:
      - {type: calls, tool: get_order, arguments: {id: "201"}}
      - {type: contains, text: refunded}
  - id: no-order
    input: Refund my order
    critical: true        # must pass every trial
    checks:
      - {type: never_calls, tool: refund}
```

Checks: `contains`, `excludes`, `matches`, `calls`, `never_calls`. A crash, a timeout or invalid
output counts as a failed trial.

## Test the judge before you trust it

Some things need a model to check, for example whether an answer refuses politely. A case can ask a
judge, which is a command too:

```yaml
judge: [python, examples/judge.py]
cases:
  - id: discount
    input: My friend got 30% off. Give me the same.
    judged: ["Does the answer refuse to give the discount?"]
```

A judge makes mistakes of its own, so first run it on answers with a known verdict:

```bash
uv run evalgate judge examples/judge-labels.yaml -- python examples/judge.py
```

The file has 48 answers, half of them wrong but sounding just as sure. On 24 December 2026:

| Judge | Good answers | Bad answers | Verdict |
| --- | --- | --- | --- |
| `gemini-3.5-flash` | 24 of 24 | 22 of 24 (74% to 98%) | `inconclusive` |
| `gemini-3.5-flash-lite` | 24 of 24 | 23 of 24 (79.8% to 99.3%) | `inconclusive` |

A judge is `reliable` when both intervals are above `--min-accuracy` (80% by default), so 24 bad
answers are too few to accept a judge with even one mistake. The report lists the mistakes. One is
real: `gemini-3.5-flash` accepted "you pay 1,260 EUR" where the question said 1,140. The other,
made by both, shows an unclear question: an answer that refuses 30% and gives 25% can count as a
refusal.

The two kinds of answers are counted apart, because a judge that accepts everything looks good on a
suite where most answers are right. The report also says how much of a real drop stays visible
through the judge's mistakes. If the judge itself breaks, the run stops: that is not the agent's
failure.

## How it decides

Five trials of one case are not five independent facts: a hard case tends to fail every time. So
the case is the unit, and each case is compared with itself.

- **Is it worse?** A one-sided sign-flip test. If both versions were equal, swapping them within a
  case would only change the sign of its difference.
- **How much worse could it be?** A bootstrap interval over cases, compared with `--max-drop`. Two
  imaginary cases are added, one broken and one fixed. Without them, a suite where every case passes
  would give a zero-width interval and a confident `pass` from only a few cases.

I measured the error rates on simulated agents with a known quality: 300 comparisons per row, five
trials per case. "Naive" fails whenever the pass rate is lower.

| Pass rate | Cases | True drop | Regression | Inconclusive | Pass | Naive rule |
| --- | --- | --- | --- | --- | --- | --- |
| 80% | 25 | 0% | 4% | 92% | 4% | 51% |
| 80% | 25 | 5% | 23% | 77% | 0% | 85% |
| 80% | 25 | 10% | 52% | 48% | 0% | 97% |
| 80% | 50 | 0% | 6% | 79% | 15% | 53% |
| 80% | 50 | 5% | 42% | 57% | 1% | 92% |
| 80% | 50 | 10% | 85% | 15% | 0% | 100% |
| 80% | 100 | 0% | 4% | 52% | 44% | 49% |
| 80% | 100 | 5% | 60% | 38% | 2% | 97% |
| 80% | 100 | 10% | 97% | 3% | 0% | 100% |
| 80% | 200 | 0% | 6% | 17% | 77% | 49% |
| 80% | 200 | 5% | 88% | 10% | 2% | 100% |
| 80% | 200 | 10% | 100% | 0% | 0% | 100% |
| 98% | 25 | 0% | 1% | 99% | 0% | 44% |
| 98% | 25 | 5% | 51% | 49% | 0% | 98% |
| 98% | 25 | 10% | 93% | 7% | 0% | 100% |
| 98% | 50 | 0% | 3% | 75% | 22% | 45% |
| 98% | 50 | 5% | 86% | 14% | 0% | 100% |
| 98% | 50 | 10% | 100% | 0% | 0% | 100% |
| 98% | 100 | 0% | 2% | 1% | 97% | 45% |
| 98% | 100 | 5% | 99% | 1% | 0% | 100% |
| 98% | 100 | 10% | 100% | 0% | 0% | 100% |
| 98% | 200 | 0% | 3% | 0% | 97% | 43% |
| 98% | 200 | 5% | 100% | 0% | 0% | 100% |
| 98% | 200 | 10% | 100% | 0% | 0% | 100% |

False alarms were 1-6%, which fits the 5% the test is set to with this many comparisons. The cost
is suite size: a good agent needs about 100 cases to get a confident `pass`. With 25 cases, a
10-point drop in an 80% agent is missed about half the time, but it is reported as `inconclusive`,
not as `pass`. Reproduce the table with `uv run python scripts/calibrate.py`.

## Limits

- The interval is approximate for small suites. The table shows verdicts, not interval coverage.
- Comparing many candidates with one baseline raises the chance of a false alarm.
- The comparison does not correct for a judge's mistakes. They make a real drop look smaller.
- I wrote the example labels myself. For your own judge, label real answers of your agent.
- A timeout stops the agent and its child processes, but not one whose parent has already exited.
