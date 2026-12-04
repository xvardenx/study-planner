# Testing evidence

[README](../README.md#documentation-and-requirement-coverage) ·
[Project status](project-status.md) · [Architecture](architecture.md)

## Criteria and reproduction

Verification on 2026-12-04: **166 tests passed** using the checkout's uv-managed
Python 3.14.6 environment and locked dependencies. From the repository root, follow the
[setup instructions](../README.md#setup-and-verification), then run:

```bash
uv run python --version
uv run pytest -v
uv run study-planner all
uv run study-planner run mixed
uv run study-planner run-comp progressing
```

Acceptance requires every automated assertion to pass and the example results
below to match. `pytest -v` enumerates individual cases, including parameterized
inputs. Tests require no Google credentials and do not contact Google.

| Feature | Test cases and data | Passing criteria |
| --- | --- | --- |
| Bayesian network and inference | [Network tests](../tests/unit/test_bayesian_network.py) | Ten variables, normalized CPTs, expected directional and monotonic effects, valid day buckets, invalid evidence rejected |
| Utility and action selection | [Decision tests](../tests/unit/test_decision.py) | Six actions, independently checked expected utilities, difficulty/mastery adaptation, stress/capacity constraints, fewer-hour tie breaking |
| Session scheduling | [Schedule tests](../tests/unit/test_schedule.py) | Busy intervals respected, whole-hour capacity, priority allocation, breaks and tight windows handled |
| Scenario validation and daily pipeline | [Scenario tests](../tests/unit/test_scenarios.py), [pipeline tests](../tests/unit/test_pipeline.py) | Valid records ordered, invalid records rejected, feasible hours scheduled, fully busy days rest, shortfalls detected |
| Offline CLI and contrasting students | [CLI tests](../tests/test_scenario_cli.py) | Expected recommendations and replay output; missing/malformed inputs and rest handled |
| OAuth | [Authentication tests](../tests/unit/test_calendar_auth.py) | Cache/refresh/authorization behavior, private atomic token storage, sanitized errors; browser and network mocked |
| Calendar availability | [Adapter tests](../tests/unit/test_google_calendar.py) | Pagination, batching, timezone conversion and busy intervals correct; errors never treated as free time |
| Live command orchestration and synchronization | [Live tests](../tests/unit/test_calendar_live.py) | Shared pipeline, duplicate-free reconciliation, ownership isolation, rest cleanup, snapshot/started-block/recurrence guards, ETags and partial-failure recovery |
| Runtime dependencies | [Environment tests](../tests/test_environment.py) | Required packages import successfully; this is not an external connectivity test |

## Inputs and observed examples

All test cases and their data are available through the test-module links above.
Parameterized values, inline fixtures, mocked API responses, and temporary JSON
inputs are defined in those modules; there is no external test dataset to download.

The committed [single-day inputs](../scenarios/) cover advanced, mixed, stressed,
and struggling students. On 2026-12-04, `all` selected rest (0 hours), extended
study (4), focused study (3), and extended study (4), respectively. `run mixed`
also selected extended study and displayed all six action scores.

The [progressing replay](../scenarios/comprehensive/progressing.json) supplies
six days of observations, windows, and busy blocks. `run-comp progressing`
recommended and scheduled 2, 3, 3, 3, 3, and 2 hours, matching the recorded
[example results](project-status.md#verified-example-results).

The [advanced live input](../scenarios/live/advanced.json) and
[struggling live input](../scenarios/live/struggling.json) support live reproduction.
Their fixed dates must be adjusted for the actual demonstration; actual capacity
can change the recommendation. See the [Calendar guide](google-calendar-setup.md).

## Real-account verification

The maintainer confirms that Google Calendar live integration was tested with a
real account and worked as expected. This is separate from the automated mocked
coverage above. The test date, exact inputs/calendar state, and individual manual
checklist outcomes were not supplied, so this record makes no more specific claim.

The [live demonstration](google_calendar_live.mp4) shows initial browser
authorization, the JSON planning input, a live plan based on existing Calendar
events, synchronization, and the written study events. It starts after acquisition
of `credentials.json`, omitting credential acquisition and file contents to avoid
exposing secrets. The [setup guide](google-calendar-setup.md) documents those
prerequisites. The recording illustrates this workflow; it does not establish
that every item in the [manual checklist](google-calendar-setup.md#verification-and-video)
was exercised.

## Interpretation and limits

No model training occurred. CPTs, action effects, and utility weights are
handcrafted; tests check mathematical consistency and specified behavior, not
predictive accuracy against measured exam outcomes. Supplied mastery changes in
the replay are observations, not evidence of learning caused by scheduled sessions.

The separate report should interpret the contrasting decisions and constraints,
discuss unexpected results and limitations, and suggest parameter or modeling
improvements. It can cite this document rather than repeat the test inventory.
