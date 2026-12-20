"""Call a connector from Python. Experimental until 1.0: the signature may change; the CLI is the stable way."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from connector_kit.core import RunReport
from connector_kit.kit import Kit


def run_connector(
    spec_path: Path | str,
    *,
    mode: Literal["run", "sample", "dry-run"] = "run",
    n: int = 20,
    **overrides: Any,
) -> RunReport:
    """Run the connector described by `spec_path`.

    Keyword overrides replace spec keys (nested mappings are merged), e.g.
    `run_connector("connector.yaml", input="today.csv", cut={"min_votes": 3})`.
    """
    kit = Kit.from_file(spec_path, overrides)
    if mode == "sample":
        return kit.sample(n)
    if mode == "dry-run":
        return kit.dry_run()
    return kit.run()
