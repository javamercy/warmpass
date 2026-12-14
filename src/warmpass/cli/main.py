"""Root Typer application assembling the warmup, schedule, and handoff commands."""

import typer

from .handoff import app as handoff_app
from .schedule import app as schedule_app
from .warmup import app as warmup_app

app = typer.Typer()

app.add_typer(handoff_app, name="handoff")
app.add_typer(schedule_app, name="schedule")
app.add_typer(warmup_app)


@app.callback()
def main() -> None:
    """Run and schedule coding agent warmups."""


if __name__ == "__main__":
    app()
