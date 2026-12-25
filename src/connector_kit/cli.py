"""Command line. Thin: parses arguments, calls `Kit`, prints summaries. Exit codes: 0 ok, 1 config, 2 run."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from connector_kit import __version__
from connector_kit.core import ConnectorKitError, RunReport
from connector_kit.core.registry import ALL
from connector_kit.kit import Kit
from connector_kit.wiring import wire

app = typer.Typer(
    help="Build connectors from their data format to yours: recipe in code, parameters in YAML.",
    no_args_is_help=True,
    add_completion=False,
)

ConfigOption = Annotated[Path, typer.Option("--config", "-c", help="Connector spec (YAML).")]


def _fail(e: ConnectorKitError) -> typer.Exit:
    typer.secho(f"Error: {e}", fg=typer.colors.RED, err=True)
    return typer.Exit(e.exit_code)


def _done(report: RunReport) -> None:
    typer.echo(report.summary())


@app.command()
def check(config: ConfigOption = Path("connector.yaml")) -> None:
    """Validate the spec and the files it points to. No network."""
    try:
        notes = Kit.from_file(config).check()
    except ConnectorKitError as e:
        raise _fail(e) from None
    typer.echo(f"{config}: spec is valid")
    for note in notes:
        typer.echo(f"note: {note}")


@app.command()
def run(
    config: ConfigOption = Path("connector.yaml"),
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Prepare and estimate cost; call no model.")] = False,
) -> None:
    """Run the connector on the whole input."""
    try:
        kit = Kit.from_file(config)
        report = kit.dry_run() if dry_run else kit.run()
    except ConnectorKitError as e:
        raise _fail(e) from None
    _done(report)


@app.command()
def sample(
    config: ConfigOption = Path("connector.yaml"),
    n: Annotated[int, typer.Option("--n", help="How many records to take.")] = 20,
) -> None:
    """Run on a sample and project the cost for the whole input."""
    try:
        report = Kit.from_file(config).sample(n)
    except ConnectorKitError as e:
        raise _fail(e) from None
    _done(report)


@app.command()
def apply(
    config: ConfigOption = Path("connector.yaml"),
    review: Annotated[Path, typer.Option("--review", help="The worked review sheet.")] = Path("out/review.csv"),
) -> None:
    """Move a worked review sheet into the final output."""
    try:
        result = Kit.from_file(config).apply(review)
    except ConnectorKitError as e:
        raise _fail(e) from None
    typer.echo(", ".join(f"{k}: {v}" for k, v in result.counts.items()) or "applied")
    for note in result.notes:
        typer.echo(f"warning: {note}; an overwrite import clears the stored values of blank cells")


@app.command()
def scenarios() -> None:
    """List recipes and parts with their state: ready, or planned with a version."""
    wire()
    for title, registry in ALL.items():
        typer.echo(f"{title}:")
        for entry in registry.entries():
            state = "ready" if entry.ready else f"planned for {entry.version}"
            partial = getattr(registry.get(entry.name), "planned_for", None) if entry.ready else None
            if partial:
                state = f"spec ready, run {partial}"
            desc = f"  {entry.description}" if entry.description else ""
            typer.echo(f"  {entry.name:<20} {state:<28}{desc}".rstrip())


def _version(value: bool) -> None:
    if value:
        typer.echo(f"connector-kit {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version and exit.")
    ] = False,
) -> None:
    pass


def main() -> None:
    app()
