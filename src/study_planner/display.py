"""Shared presentation of offline and live daily decisions and study sessions."""

from rich.console import Console
from rich.rule import Rule
from rich.table import Table

from study_planner.pipeline import DailyPlan
from study_planner.planning import DailyDecision
from study_planner.scenarios import Scenario


def show_scenario(
    console: Console, name: str, scenario: Scenario, decision: DailyDecision
) -> None:
    """Display supplied evidence and decision results without rerunning inference."""
    console.print(Rule(name, style="cyan"))
    days_to_exam_display = "day" if scenario.days_to_exam == 1 else "days"
    console.print(
        f"Exam in {scenario.days_to_exam} {days_to_exam_display}  •  Stress: {scenario.stress}  •  "
        f"Baseline success: {decision.baseline_success_probability:.1%}"
    )
    console.print(f"Difficulties: {', '.join(scenario.concept_difficulties)}")
    console.print(f"Masteries:    {', '.join(scenario.concept_masteries)}")

    table = Table(show_lines=False, header_style="bold")
    table.add_column("Action")
    table.add_column("Hours", justify="right")
    table.add_column("Concept hours (1/2/3)", justify="right")
    table.add_column("Success", justify="right")
    table.add_column("Stress (0–2)", justify="right")
    table.add_column("Utility", justify="right")
    for evaluation in decision.evaluations:
        table.add_row(
            evaluation.action.value.replace("_", " "),
            str(evaluation.study_hours),
            " / ".join(map(str, evaluation.concept_hours)),
            f"{evaluation.expected_success_probability:.1%}",
            f"{evaluation.expected_stress_index:.2f}",
            f"{evaluation.expected_utility:.2f}",
            style="bold green" if evaluation == decision.recommended else None,
        )
    console.print(table)
    limit = decision.max_allowed_study_hours
    if limit is not None and any(
        evaluation.study_hours > limit for evaluation in decision.evaluations
    ):
        console.print(f"Stress-aware study limit: {limit} hours")
    console.print(
        f"[bold green]Recommended:[/bold green] "
        f"{decision.recommended.action.value.replace('_', ' ')}"
    )


def show_daily_plan(console: Console, plan: DailyPlan) -> None:
    """Show one replay date's capacity, recommendation, and assigned sessions."""
    show_scenario(console, plan.date.isoformat(), plan.evidence, plan.decision)
    console.print(f"Available study capacity: {plan.available_study_hours} hours")
    console.print(
        f"Recommended hours: {plan.decision.recommended.study_hours}  •  "
        f"Scheduled hours: {len(plan.schedule.sessions)}"
    )
    if not plan.schedule.sessions:
        console.print("No study sessions assigned.")
        return
    table = Table(title="Assigned study sessions")
    table.add_column("Start")
    table.add_column("End")
    table.add_column("Concept")
    for session in plan.schedule.sessions:
        if session.concept_index is None:
            raise ValueError("assigned study sessions must have a concept index")
        table.add_row(
            session.start.strftime("%H:%M:%S"),
            session.end.strftime("%H:%M:%S"),
            str(session.concept_index + 1),
        )
    console.print(table)
