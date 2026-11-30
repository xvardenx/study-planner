"""Command-line access to the repository's example study scenarios."""

from datetime import datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.rule import Rule
from rich.table import Table

from study_planner.pipeline import DailyPlan, run_comprehensive_scenario
from study_planner.planning import DailyDecision
from study_planner.scenarios import (
    Scenario,
    evaluate_scenario,
    load_all_scenarios,
    load_comprehensive_scenario,
)

app = typer.Typer(help="Evaluate example study-planning scenarios.")


@app.command(name="calendar-auth")
def calendar_auth(
    credentials: Annotated[Path, typer.Option("--credentials")] = Path(
        "credentials.json"
    ),
    token: Annotated[Path, typer.Option("--token")] = Path("token.json"),
    start: Annotated[
        datetime | None, typer.Option("--start", help="Timezone-aware window start.")
    ] = None,
    end: Annotated[
        datetime | None, typer.Option("--end", help="Timezone-aware window end.")
    ] = None,
) -> None:
    """Authorize and print busy times; default to today, 09–18 in Vancouver."""
    from google.auth.exceptions import GoogleAuthError
    from googleapiclient.errors import HttpError, UnknownApiNameOrVersion

    from study_planner.calendar.auth import CalendarAuthError, load_credentials
    from study_planner.calendar.google import (
        CalendarReadError,
        build_calendar_service,
        get_busy_times,
    )

    if (start is None) != (end is None):
        raise typer.BadParameter("Provide both --start and --end, or neither.")
    if start is None or end is None:
        today = datetime.now(ZoneInfo("America/Vancouver"))
        start = today.replace(hour=9, minute=0, second=0, microsecond=0)
        end = today.replace(hour=18, minute=0, second=0, microsecond=0)
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or start.timestamp() >= end.timestamp()
    ):
        raise typer.BadParameter(
            "Window endpoints must include UTC offsets and start must precede end."
        )

    try:
        authorized = load_credentials(credentials, token, interactive=True)
    except CalendarAuthError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1) from None
    try:
        service = build_calendar_service(authorized)
        busy_times = get_busy_times(service, window_start=start, window_end=end)
        typer.echo(
            f"Busy intervals (UTC) for {start.isoformat()} to {end.isoformat()}:"
        )
        for busy_block in busy_times:
            typer.echo(f"Start: {busy_block.start!s}, end: {busy_block.end!s}")
        if not busy_times:
            typer.echo("No busy intervals in the requested window.")
    except HttpError as error:
        if error.resp.status == 403:
            typer.echo(
                "Calendar access denied (403). Grant calendar.calendarlist.readonly "
                "and calendar.events.freebusy by running calendar-auth again. "
                "Also check Calendar API enablement and calendar sharing permissions.",
                err=True,
            )
        else:
            typer.echo(
                f"Calendar read failed (HTTP {error.resp.status}); retry.", err=True
            )
        raise typer.Exit(code=1) from None
    except CalendarReadError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1) from None
    except (
        GoogleAuthError,
        UnknownApiNameOrVersion,
        OSError,
        ValueError,
    ):
        typer.echo(
            "Authorization succeeded, but Calendar setup or availability reading failed; "
            "check your installation and network access, then retry.",
            err=True,
        )
        raise typer.Exit(code=1) from None
    typer.echo(
        "Calendar authorization and client setup succeeded; availability was read. "
        "No calendars or events were changed."
    )


def _show_scenario(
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


@app.command(name="all")
def run_all_scenarios() -> None:
    """Evaluate and display every built-in scenario."""
    scenarios = load_all_scenarios()
    console = Console()
    for name, scenario in scenarios.items():
        _show_scenario(console, name, scenario, evaluate_scenario(scenario))


@app.command()
def run(name: str) -> None:
    """Evaluate a built-in scenario by name (for example, mixed)."""
    scenarios = load_all_scenarios()
    if name not in scenarios:
        available = ", ".join(scenarios)
        raise typer.BadParameter(
            f"Unknown scenario '{name}'. Available scenarios: {available}",
            param_hint="NAME",
        )
    _show_scenario(Console(), name, scenarios[name], evaluate_scenario(scenarios[name]))


def _show_daily_plan(console: Console, plan: DailyPlan) -> None:
    """Show one replay date's capacity, recommendation, and assigned sessions."""
    _show_scenario(console, plan.date.isoformat(), plan.evidence, plan.decision)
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


@app.command(name="run-comp")
def run_comprehensive(name: str) -> None:
    """Replay each pre-exam day through inference, selection, and scheduling."""
    try:
        scenario = load_comprehensive_scenario(name)
    except FileNotFoundError as error:
        raise typer.BadParameter(
            f"Unknown comprehensive scenario '{name}'.", param_hint="NAME"
        ) from error
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="NAME") from error
    results = run_comprehensive_scenario(scenario)
    console = Console()
    for plan in results:
        _show_daily_plan(console, plan)


if __name__ == "__main__":
    app()
