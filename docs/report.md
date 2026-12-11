# Project Report

## Features and Testing

The study planner combines Bayesian inference, expected-utility decision making,
and calendar scheduling to recommend a daily study commitment for a student
preparing for an exam. Its ten-variable Bayesian network represents the
difficulty and mastery of three concepts, overall readiness, stress, time until
the exam, and exam success. It uses pgmpy's variable elimination algorithm to
estimate exam success from the supplied evidence.

The decision layer evaluates six actions, ranging from rest to five hours of
study. It computes each action's expected utility using assumed mastery and
stress changes, balancing predicted exam success against stress, study burden,
and last-minute cramming. It then selects the highest-utility action permitted
by the stress-based study limit and available calendar capacity. Study hours
are allocated among concepts and scheduled as one-hour sessions around existing
commitments. The system supports contrasting single-day scenarios, a daily
replay using updated observations, and Google Calendar commands for reading
availability, previewing plans, and synchronizing planner events. The
[requirement coverage index](../README.md#documentation-and-requirement-coverage)
links these features to their technical documentation and implementation.

No model training was involved. The conditional probability tables (CPTs),
action-effect probabilities, and utility weights are handcrafted assumptions,
rather than parameters learned from student data. Daily planning uses supplied
mastery and stress observations; it does not learn these states from completed
sessions.

Automated testing covers the network structure and probability distributions,
inference behavior, expected-utility calculations, action selection, stress and
capacity constraints, concept allocation, scheduling, scenario validation, and
command-line workflows. Google Calendar tests use mocked responses to check
authentication, availability handling, and event synchronization without
contacting Google. The [testing evidence](testing.md) records 166 passing tests
on December 4, 2026, with test inputs, acceptance criteria, and links to the test
files. It also records the maintainer's confirmation of successful real-account
integration testing and links a [live demonstration](google_calendar_live.mp4).
The automated results establish consistency with the implemented rules; they do
not establish predictive accuracy or educational effectiveness.

## Discussion

### Results

The results are best interpreted through example decisions and checks of the
system's intended behavior. No measured exam outcomes or student study trials
were collected. Consequently, the examples demonstrate how the model's
assumptions and decision rules interact, rather than whether the recommendations
improve real students' performance or reduce their stress.

#### Adaptation to student needs

The committed single-day scenarios produce the following recommendations,
documented in the [verified example results](project-status.md#verified-example-results):

| Scenario | Concept difficulties | Concept masteries | Stress | Days to exam | Recommended action | Study hours |
| --- | --- | --- | --- | ---: | --- | ---: |
| Advanced | medium, medium, medium | high, high, high | low | 10 | Rest | 0 |
| Mixed | hard, medium, medium | medium, high, low | low | 6 | Extended study | 4 |
| Stressed | hard, medium, medium | medium, high, low | high | 6 | Focused study | 3 |
| Struggling | easy, easy, easy | low, low, low | low | 5 | Extended study | 4 |

Difficulty and mastery values are listed in concept order (1, 2, 3).

These decisions broadly match the intended behavior. The advanced student's
concepts are already at high mastery, so additional study cannot improve mastery
under the action model. Rest therefore avoids study costs without sacrificing
modeled mastery gains. The struggling student has scope for improvement and
receives four hours of study. Selecting four hours rather than the maximum of
five illustrates the trade-off between modeled gains and the costs of a longer
commitment. These two scenarios differ in several inputs, so they do not isolate
the effect of difficulty. Separate [decision tests](../tests/unit/test_decision.py)
hold the other evidence fixed and confirm that harder concepts can change the
recommendation from two to three hours.

#### Unexpected stress behavior and the resulting policy

During initial development, higher stress sometimes led to more recommended
study hours. This was unexpected because the intended policy was to avoid
increasing the workload of an otherwise identical student who was already more
stressed. Stress lowers predicted exam success, but that relationship alone
does not ensure a lighter study recommendation: the utility calculation can
still favor additional study to pursue predicted mastery gains. Furthermore,
the three-level stress model cannot represent further stress increases once a
student is already in the highest state, limiting the modeled cost of intensive
study at that boundary.

This behavior motivated two changes. First, the utility function includes an
additional cost of `0.03 × starting stress index × h²`, where `h` is total study
hours and stress is encoded as low = 0, medium = 1, and high = 2. This penalizes
longer commitments more heavily when starting stress is higher, including at
the highest stress state. The term is zero for low stress, but the other stress
and study-burden costs still apply.

Second, a stress-aware selection rule makes recommended hours nonincreasing
as stress rises. With difficulties, masteries, days remaining, and calendar
capacity held fixed, the low-stress recommendation caps the medium-stress
recommendation, which in turn caps the high-stress recommendation. All six
actions retain their utility scores, but selection considers only actions
within the applicable limits. This is an explicit policy constraint and can
exclude the action with the highest unconstrained utility.

For difficulties `(hard, medium, medium)`, masteries `(medium, high, low)`, and
six days remaining, the current recommendations are four, three, and three
hours for low, medium, and high stress, respectively. The mixed and stressed
examples demonstrate the four-to-three-hour change while holding the other
evidence fixed. Regression tests check both this pattern and the stress rule
under different calendar capacities. The result meets the intended workload
policy; it does not guarantee that a student's actual stress will decrease.

#### Concept allocation and calendar feasibility

The planner also distributes study time according to current concept needs.
For the same evidence at high stress, it recommends three hours of focused
study with concept allocations `(1, 0, 2)`. The medium-difficulty concept with
low mastery receives two hours, the hard concept with medium mastery receives
one, and the concept already at high mastery receives none. The allocation
rule prioritizes lower mastery, breaks mastery ties by difficulty, and rotates
hours among eligible concepts. This makes the allocation understandable and
directs time toward concepts that can improve under the model. It is a
heuristic allocation, not an exhaustive search for the optimal distribution.

Calendar constraints make these recommendations practical. In the six-day
[progressing replay](../scenarios/comprehensive/progressing.json), recommended
and scheduled hours are `2, 3, 3, 3, 3, 2`. The first day has capacity for only
two hours, so the planner selects an action that fits rather than recommending
an infeasible workload. Pipeline tests confirm that sessions respect busy
intervals and match the selected concept allocations; a fully busy day selects
rest. Each day is recalculated from its supplied observations. Changes in
mastery across this replay therefore illustrate adaptation to new evidence,
not learning caused by earlier scheduled sessions.

### Potential Improvements

One improvement would be to estimate and validate model parameters using student
data. The handcrafted CPTs make the current network transparent and manageable,
but their numerical predictions have not been validated against actual exam
outcomes. Concept assessments, reported stress, exam timing, and exam results
could support parameter estimation while retaining the existing network
structure. Where data are limited, handcrafted estimates could provide initial
values that are refined as evidence becomes available. The separate assumptions
about mastery gains and stress changes following study would also require
evaluation: learning predictive relationships alone would not establish that a
study action causes those changes. Evaluating fitted parameters on held-out
students or outcomes would help determine whether they improve predictive
accuracy. This would give the probabilities a stronger empirical basis and
identify assumptions that do not adequately represent student behavior.

A second improvement would be to examine how sensitive recommendations are to
the utility weights and assumed action effects. The unexpected stress behavior
showed that plausible modeling choices can produce decisions that conflict with
the intended policy. Although the revised utility and stress-aware constraint
address that behavior, the weights remain chosen preferences. Experiments could
vary the stress penalty, quadratic study cost, cramming penalty, and mastery-gain
probabilities while holding scenario evidence fixed. For example, the mixed
scenario's three- and four-hour actions have relatively close utility scores,
so modest parameter changes could alter its recommendation. Recording when
recommendations change would distinguish robust decisions from those that
depend heavily on particular values. This would extend the existing scenario
analysis without changing the network architecture. The stress constraint would
remain an explicit workload policy; satisfying it would still not demonstrate
that the selected workload improves performance or reduces actual stress.

A further extension would be to coordinate study commitments across multiple
exams. Each current planning run considers one exam. Separate exams can be
processed sequentially using distinct plan identifiers, with previously
synchronized study sessions treated as calendar commitments for later runs.
This can avoid scheduling conflicts, but it does not jointly balance competing
study needs. The exam processed first has access to more available time, making
the resulting allocation dependent on processing order. Furthermore, individually
acceptable recommendations can accumulate into an excessive total daily
workload because the stress-aware limit applies separately to each exam. A
future coordinator could compare study opportunities across exams using their
deadlines, current mastery, and expected benefit, subject to a shared daily
workload and stress constraint. This would address both competition for time and
cumulative study burden. It would extend the current single-exam design by
distinguishing a calendar-feasible schedule from one that balances preparation
across all upcoming exams.
