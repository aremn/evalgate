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

> Pass rate change: **-50.0%** (95% interval -80.0% to -20.0%, p = 0.031, 10 cases)
>
> | Case | Baseline | Candidate | Example failure |
> | --- | --- | --- | --- |
> | refund-1 | 100% | 0% | get_order was not called with {'id': '201'} |
> | refund-2 | 100% | 0% | get_order was not called with {'id': '202'} |
> | ... | | | |

The example agent is scripted, so it needs no API key.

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

## How it decides

Five trials of one case are not five independent facts: a hard case tends to fail every time. So
the case is the unit, and each case is compared with itself.

- **Is it worse?** A one-sided sign-flip test. If both versions were equal, swapping them within a
  case would only change the sign of its difference.
- **How much worse could it be?** A bootstrap interval over cases, compared with `--max-drop`.

I measured the error rates on simulated agents with a known quality: 300 comparisons per row, an
average pass rate of 80%, five trials per case. "Naive" fails whenever the pass rate is lower.

| Cases | Trials | True drop | Regression | Inconclusive | Pass | Naive rule |
| --- | --- | --- | --- | --- | --- | --- |
| 20 | 5 | 0% | 3% | 74% | 23% | 47% |
| 20 | 5 | 5% | 20% | 77% | 4% | 82% |
| 20 | 5 | 10% | 45% | 55% | 0% | 94% |
| 20 | 5 | 20% | 92% | 8% | 0% | 100% |
| 50 | 5 | 0% | 4% | 62% | 34% | 53% |
| 50 | 5 | 5% | 32% | 64% | 4% | 90% |
| 50 | 5 | 10% | 81% | 19% | 0% | 100% |
| 50 | 5 | 20% | 100% | 0% | 0% | 100% |
| 100 | 5 | 0% | 3% | 36% | 61% | 43% |
| 100 | 5 | 5% | 60% | 37% | 3% | 98% |
| 100 | 5 | 10% | 97% | 3% | 0% | 100% |
| 100 | 5 | 20% | 100% | 0% | 0% | 100% |

False alarms were 3-4%, under the 5% the test is set to. The price is visible too: 20 cases cannot
reliably detect a 10-point drop. Reproduce the table with `uv run python scripts/calibrate.py`.

## Limits

- The interval is approximate for small suites. The table shows verdicts, not interval coverage.
- Comparing many candidates with one baseline raises the chance of a false alarm.
- There is no LLM judge. A judge makes its own errors, which these statistics would not show.
- A timeout stops the agent process, not processes it started itself.
