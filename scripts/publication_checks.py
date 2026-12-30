"""Validate aggregate release cells before interpolation or public writes."""

import math
import re

import pandas as pd


def number(row, field, context):
    value = row.get(field)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{context} {field}={value!r}")
    return value


def check_run(run, context):
    if (
        not isinstance(run, str)
        or not run.strip()
        or re.search(r"ad[\W_]*hoc", run, re.I)
    ):
        raise ValueError(f"{context} run_prefix={run!r}")


def validate_cells(frame: pd.DataFrame, scenario: str, *, raw_dollars=False):
    """Check identities in the input units, allowing for CSV rounding."""
    seen = set()
    for row in frame.to_dict("records"):
        reform, year = row.get("reform_name"), row.get("year")
        context = f"{scenario} {reform} {year}"
        if (reform, year) in seen:
            raise ValueError(f"{context} duplicate cell")
        seen.add((reform, year))
        for metric in ("revenue", "tob_oasdi", "tob_medicare_hi", "tob_total"):
            baseline = number(row, f"baseline_{metric}", context)
            level = number(row, f"reform_{metric}", context)
            impact = number(row, f"{metric}_impact", context)
            # Aggregates use 12 significant digits. Subtracting large
            # levels can lose precision relative to a much smaller impact.
            tolerance = max(abs(level), abs(baseline)) * 1e-11
            if abs(level - baseline - impact) > max(tolerance, 1e-8):
                raise ValueError(
                    f"{context} reform_{metric}={level} baseline_{metric}={baseline} "
                    f"{metric}_impact={impact}"
                )
        if not raw_dollars:
            continue
        run = row.get("run_prefix")
        check_run(run, context)
        suffix = f"/{run}/reform_full_h5/year={year}/reform={reform}/"
        for field, name in (
            ("metadata_uri", "metadata.json"),
            ("scenario_h5_uri", "scenario.h5"),
        ):
            if not str(row.get(field)).endswith(suffix + name):
                raise ValueError(f"{context} {field}={row.get(field)!r}")
        if not re.fullmatch("[a-fA-F0-9]{64}", str(row.get("output_h5_sha256"))):
            raise ValueError(
                f"{context} output_h5_sha256={row.get('output_h5_sha256')}"
            )
        for field, expected in (
            ("scoring_type", scenario),
            ("baseline_tax_assumption_name", "trustees-2025-core-thresholds-v1"),
            ("baseline_tax_assumption_active", year >= 2035),
        ):
            if row.get(field) != expected:
                raise ValueError(f"{context} {field}={row.get(field)!r}")
