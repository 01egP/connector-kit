"""engine: runs a recipe from the registry. Knows no concrete recipe (it never imports `scenarios`)."""

from connector_kit.engine.report import render_report
from connector_kit.engine.runner import REPORT_FILE, run_recipe, step_key

__all__ = ["REPORT_FILE", "render_report", "run_recipe", "step_key"]
