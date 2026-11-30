# Project and bug status

[README](../README.md#documentation-and-requirement-coverage) ·
[Architecture and file structure](architecture.md)

Last verified: 2026-11-30 (automated checks); offline example results below were
recorded on 2026-11-26. This report describes the repository's current
implementation against the [original requirements](../README.md#requirements).
Live daily Calendar integration is implemented with mocked integration coverage.
Real-account verification and a recorded demonstration remain outstanding.

## Requirement status

| Original requirement | Status | Explanation and implementation evidence |
| --- | --- | --- |
| Model difficulty of at least three concepts with roughly ten variables | Implemented | [Bayesian specification](bayesian-model.md); [network](../src/study_planner/inference/network.py); [BN tests](../tests/unit/test_bayesian_network.py) |
| Handcraft variables and CPTs and explain parameters | Implemented and documented | [States and evidence](bayesian-model.md#state-definitions-and-evidence), [CPT formulas](bayesian-model.md#handcrafted-cpts), and [network](../src/study_planner/inference/network.py) |
| Identify the inference query and use a built-in algorithm | Implemented | [Inference task](bayesian-model.md#inference-task); [engine](../src/study_planner/inference/engine.py) uses pgmpy variable elimination to query exam success |
| Define at least three actions | Implemented | [Six actions](decision-model.md); [decision layer](../src/study_planner/planning/decision.py) |
| Define utility balancing exam success and stress using query results | Implemented | [Expected utility](decision-model.md#expected-utility); [decision tests](../tests/unit/test_decision.py) |
| Compute each action's expected utility and choose the best action | Implemented with constraints | All six actions are scored; selection maximizes utility subject to the documented stress limit and optional calendar capacity, with ties favoring fewer hours; [decision layer](../src/study_planner/planning/decision.py) |
| Incorporate the chosen action into a calendar API | Implemented; live verification pending | `calendar-plan` reads availability and runs shared daily planning; `calendar-sync` writes and reconciles tagged study blocks on an existing owned School calendar; [workflow](google-calendar-setup.md) |
| Demonstrate different student scenarios and adaptive actions | Implemented offline | [Verified examples](#verified-example-results); [CLI integration tests](../tests/test_scenario_cli.py); [decision tests](../tests/unit/test_decision.py) also isolate difficulty changes |
| Dynamically schedule using current mastery and exam dates | Implemented offline and live daily | [Replay](decision-model.md#comprehensive-scenario-replay) recalculates each day from supplied observations; [pipeline](../src/study_planner/pipeline.py) and [tests](../tests/unit/test_pipeline.py) |
| Provide requested documentation, project/bug status, and feature-to-file explanation | Documented | [README documentation index](../README.md#documentation-and-requirement-coverage), this report, and [architecture](architecture.md) |

## Verified example results

The following commands completed successfully on 2026-11-26:

| Command | Observed behavior |
| --- | --- |
| `uv run study-planner all` | `advanced`: rest (0 hours); `mixed`: extended study (4 hours); `stressed`: focused study (3 hours); `struggling`: extended study (4 hours) |
| `uv run study-planner run mixed` | Displays only the mixed scenario, its baseline success probability, all six action scores, and a four-hour recommendation |
| `uv run study-planner run-comp progressing` | Replays November 16–21, 2026, before the November 22 exam; recommended and scheduled hours are 2, 3, 3, 3, 3, 2 |

The advanced and struggling examples establish contrasting student behavior;
they differ in more than concept difficulty. The decision unit tests separately
check that changing difficulty while holding other evidence fixed can change the
recommended action. The mixed/stressed pair holds other evidence fixed to
demonstrate a stress-dependent recommendation.

The replay's first day has two hours of capacity and receives two sessions.
Later days display session times and concept assignments. Changes in supplied
mastery must not be interpreted as measured learning caused by these sessions.

## Known bugs and limitations

No confirmed bugs documented as of the verification date. This is not a claim
that the software is bug-free. Record newly confirmed bugs here with reproduction
steps, affected behavior, and resolution status.

- Live Google requests have not been verified against a real account during this
  implementation. Mocked tests do not establish API enablement or consent.
- Google Tasks are excluded. Use ordinary Busy Calendar events as commitments.
- Live planning covers one day and one owned target calendar; it does not create
  calendars or infer mastery/stress from completed study. Once a plan/day's block
  has started, further synchronization for it is refused.
- Publication is not atomic. Concurrent sync commands are unsupported; an event
  can still change during writes. Partial failures require inspection/retry.
  See [workflow and recovery](google-calendar-setup.md).
- CPTs, action effects, and utility weights are handcrafted assumptions, not
  fitted or empirically validated predictions of student outcomes.
- The ten-variable network is a repeated static model for three concepts and one
  exam. It does not learn or link student states across days.
- Replay uses supplied daily mastery, stress, study windows, and busy blocks.
  It does not simulate later evidence from previously scheduled sessions.
- Replay uses local same-day times and one-hour sessions, excludes exam day,
  and does not perform timezone conversion or optimize a multi-day policy.
- A stress-based limit can exclude the action with the highest raw utility.
  This constraint is part of the [selection policy](decision-model.md#expected-utility).

## Remaining deliverables

1. Verify the full inference → decision → Calendar flow with a real account and
   contrasting observations. Follow the [manual checklist](google-calendar-setup.md#verification-and-video).
2. Record and link a demonstration showing setup, contrasting decisions, actual
   events on School, and duplicate-free repeat runs. Hide credentials and tokens.
3. Record the actual verification date/results here; preserve the distinction
   between mocked integration coverage and live Google behavior.

Documentation is organized around linked repository documents so the README
remains concise. The supplied deliverable does not explicitly specify whether
all explanatory text must appear inline; this organization assumes reviewers
can follow repository links.

## Verification

On 2026-11-30, all 166 tests passed, including mocked calendar discovery, event
reads, shared daily planning, preview/sync commands, repeat-run reconciliation,
ownership isolation, rest cleanup, started-block protection, recurrence guards,
ETags, and partial-failure recovery. Ruff and commit-stage hooks also passed.
The three offline example commands above were rerun successfully with unchanged
recommendations and replay session counts.

The two live JSON fixtures were also validated through the daily pipeline using
empty offline availability on 2030-01-10: advanced selected rest (zero sessions),
and struggling selected focused study (three sessions). These are not results
from a real Google account. No live API reads/writes or video were performed.

On 2026-11-28, the suite passed all 106 tests, including 29 new mocked checks of
credential loading, refresh, browser authorization options, failure handling,
private token storage, service construction, and CLI results. These tests do not
contact Google or open a browser. A real-account OAuth smoke test has not been
performed; API enablement and Calendar operations remain unverified.

On 2026-11-26, the test suite passed all 77 tests. The three example commands
listed above also completed successfully. These checks cover the offline model,
decisions, scheduling, validation, and CLI; they do not exercise a calendar API.

Run the [README checks](../README.md#setup-and-verification) and example commands
when updating this report. Record their date and actual outcome; passing offline
tests does not establish calendar API completion.
