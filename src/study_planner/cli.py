"""Command-line access to the repository's example study scenarios."""

import typer
from rich.console import Console

from study_planner.calendar.commands import register_commands
from study_planner.display import show_daily_plan, show_scenario
from study_planner.pipeline import run_comprehensive_scenario
from study_planner.scenarios import (
    evaluate_scenario,
    load_all_scenarios,
    load_comprehensive_scenario,
)

app = typer.Typer(help="Evaluate study plans and manage Google Calendar study blocks.")
register_commands(app)


@app.command(name="all")
def run_all_scenarios() -> None:
    """Evaluate and display every built-in scenario."""
    scenarios = load_all_scenarios()
    console = Console()
    for name, scenario in scenarios.items():
        show_scenario(console, name, scenario, evaluate_scenario(scenario))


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
    show_scenario(Console(), name, scenarios[name], evaluate_scenario(scenarios[name]))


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
        show_daily_plan(console, plan)


if __name__ == "__main__":
    app()
