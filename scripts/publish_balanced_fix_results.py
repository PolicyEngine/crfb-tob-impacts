"""Publish additive balanced-fix results for the dashboard.

The canonical current-law panel remains ``results.csv``. This script consumes
exact balanced-fix anchor rows recovered from Modal, linearly interpolates the
real solvent anchor rows between the five exact anchors, and writes a separate
public file for the "SS solvent" baseline scenario.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import glob
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from scripts.publication_checks import check_run, number, validate_cells
from src.balanced_fix import (
    BALANCED_FIX_ANCHOR_YEARS,
    BALANCED_FIX_PUBLISH_ANCHOR_YEARS,
    BALANCED_FIX_REFORMS,
    BALANCED_FIX_SPOT_CHECK_YEARS,
    PAYROLL_RATE_PARAMETER_PATHS,
    TrustFundGap,
    validate_gap_closed,
)
from src.hi_expenditures import hi_expenditures_for_year
from src.trust_fund_allocation import split_revenue_impacts


REPO = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS = REPO / "results.csv"
DEFAULT_ANCHOR_GLOBS = (
    "tmp/balanced_fix_r2fix_*/[0-9][0-9][0-9][0-9].csv",
    "tmp/balanced_fix_recovered/[0-9][0-9][0-9][0-9].csv",
)
DEFAULT_OUTPUTS = (
    REPO / "results" / "modal_runs_production" / "balanced_fix_results.csv",
    REPO / "dashboard" / "public" / "data" / "balanced_fix_results.csv",
)
DEFAULT_METADATA_OUTPUTS = (
    REPO / "results" / "modal_runs_production" / "balanced_fix_results_metadata.json",
    REPO / "dashboard" / "public" / "data" / "balanced_fix_results_metadata.json",
)
DEFAULT_RUN_PREFIX = "balanced_fix_v2pop_tr2026_endpoints_first_20260619_hi2100fix"

# Provenance tags written into balanced_fix_result_type / source. Defined once so
# the build step and the metadata counter can never drift apart (they did once:
# the metadata counted a stale interpolation tag and reported 0 interpolated rows).
EXACT_RESULT_TYPE = "exact_solvent_baseline_full_h5"
INTERPOLATED_RESULT_TYPE = "linear_interpolation_between_solvent_baseline_anchors"

VALUE_COLUMNS = (
    "baseline_revenue",
    "reform_revenue",
    "revenue_impact",
    "baseline_tob_medicare_hi",
    "reform_tob_medicare_hi",
    "tob_medicare_hi_impact",
    "baseline_tob_oasdi",
    "reform_tob_oasdi",
    "tob_oasdi_impact",
    "baseline_tob_total",
    "reform_tob_total",
    "tob_total_impact",
    "employer_ss_tax_revenue",
    "employer_medicare_tax_revenue",
    "oasdi_gain",
    "hi_gain",
    "oasdi_loss",
    "hi_loss",
    "oasdi_net_impact",
    "hi_net_impact",
    "solvent_oasdi_impact",
    "solvent_medicare_hi_impact",
    "solvent_general_fund_impact",
)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Publish additive balanced-fix dashboard rows."
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=DEFAULT_RESULTS,
        help="Current-law dashboard results.csv used as the ratio base.",
    )
    parser.add_argument(
        "--anchor-csv",
        type=Path,
        action="append",
        default=[],
        help="Exact balanced-fix year CSV recovered from Modal. Repeatable.",
    )
    parser.add_argument(
        "--anchor-glob",
        action="append",
        default=[],
        help="Glob for exact balanced-fix year CSVs. Defaults to known tmp paths.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        action="append",
        default=[],
        help="CSV output path. Repeatable.",
    )
    parser.add_argument(
        "--metadata-output",
        type=Path,
        action="append",
        default=[],
        help="Metadata JSON output path. Repeatable.",
    )
    parser.add_argument("--run-prefix", default=DEFAULT_RUN_PREFIX)
    return parser.parse_args()


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _interpolate(
    left: float, right: float, year: int, left_year: int, right_year: int
) -> float:
    if left_year == right_year:
        return left
    weight = (year - left_year) / (right_year - left_year)
    return left * (1 - weight) + right * weight


def discover_anchor_paths(
    anchor_csvs: list[Path], anchor_globs: list[str]
) -> list[Path]:
    paths = {path.resolve() for path in anchor_csvs}
    globs = anchor_globs or list(DEFAULT_ANCHOR_GLOBS)
    for pattern in globs:
        paths.update(Path(path).resolve() for path in glob.glob(str(REPO / pattern)))
    return sorted(paths)


def _anchor_metadata(path: Path, frame: pd.DataFrame, run_prefix: str) -> dict:
    year = int(path.stem)
    context = f"ss_solvent {list(BALANCED_FIX_REFORMS)} {year}"
    sidecar = path.with_suffix(".metadata.json")
    if not sidecar.is_file():
        raise ValueError(f"{context} metadata missing: {sidecar}")
    try:
        metadata = json.loads(sidecar.read_text())
    except json.JSONDecodeError as error:
        raise ValueError(f"{context} metadata={sidecar}: {error}") from error
    if not isinstance(metadata, dict):
        raise ValueError(f"{context} metadata={metadata!r}")
    expected = {
        "schema": "crfb_balanced_fix_year_result/v1",
        "year": year,
        "run_prefix": run_prefix,
        "rows_csv": f"/results/{run_prefix}/balanced_fix_results/{year}.csv",
        "rows_csv_sha256": file_sha256(path),
    }
    for field, value in expected.items():
        if metadata.get(field) != value:
            raise ValueError(f"{context} {field}={metadata.get(field)!r}")
    if not frame["year"].eq(year).all():
        raise ValueError(f"{context} CSV year={frame['year'].unique()}")
    state = metadata.get("balanced_fix_state") or {}
    if not isinstance(state, dict):
        raise ValueError(f"{context} balanced_fix_state={state!r}")
    if state.get("year") != year:
        raise ValueError(f"{context} balanced_fix_state.year={state.get('year')}")
    rates = state.get("final_rates") or {}
    if not isinstance(rates, dict):
        raise ValueError(f"{context} final_rates={rates!r}")
    for field in PAYROLL_RATE_PARAMETER_PATHS:
        rate = rates.get(field)
        if type(rate) not in (int, float) or not math.isfinite(rate) or rate < 0:
            raise ValueError(f"{context} final_rates.{field}={rate!r}")
    return metadata


def _verify_state(metadata: dict, expected: dict) -> dict:
    year = metadata["year"]
    context = f"ss_solvent {list(BALANCED_FIX_REFORMS)} {year}"
    record = metadata.get("baseline_record") or {}
    for field in (
        "year",
        "baseline_manifest_sha256",
        "baseline_run_id",
        "live_static_run_prefix",
        "expected_h5_sha256",
        "dataset_path",
    ):
        if record.get(field) != expected[field]:
            raise ValueError(f"{context} baseline_record.{field}={record.get(field)!r}")
    state = metadata["balanced_fix_state"]
    hi = hi_expenditures_for_year(year)["hi_expenditures"]
    for obj, field, value in (
        (metadata, "dataset_h5_sha256", expected["expected_h5_sha256"]),
        (metadata, "dataset_path", expected["dataset_path"]),
        (state, "dataset_path", expected["dataset_path"]),
        (state, "hi_expenditures", hi),
    ):
        if obj.get(field) != value:
            raise ValueError(f"{context} {field}={obj.get(field)!r}")
    raw = state.get("gap_after_final") or {}
    try:
        gap = TrustFundGap(**raw)
        if not all(math.isfinite(v) for v in raw.values()):
            raise ValueError("nonfinite gap data")
        if (
            gap.hi_expenditures != hi
            or gap.hi_income - hi != gap.hi_gap
            or gap.ss_income - gap.ss_benefits != gap.ss_gap
        ):
            raise ValueError("inconsistent gap data")
        validate_gap_closed(gap)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{context} gap_after_final={raw}: {error}") from error
    return {
        "dataset_h5_sha256": metadata["dataset_h5_sha256"],
        "baseline_manifest_sha256": record["baseline_manifest_sha256"],
        "final_rates": state["final_rates"],
        **gap.to_dict(),
    }


def _verify_stack(frame: pd.DataFrame, metadata: dict) -> dict:
    year = metadata["year"]
    state = metadata["balanced_fix_state"]
    validate_cells(frame, "ss_solvent")
    differences = {}
    for row in frame.to_dict("records"):
        reform = row["reform_name"]
        context = f"ss_solvent {reform} {year}"
        if reform not in BALANCED_FIX_REFORMS:
            raise ValueError(f"{context} unexpected reform_name={reform}")
        check_run(row.get("run_prefix"), context)
        if "run_id" in row:
            check_run(row["run_id"], context)
        for field in PAYROLL_RATE_PARAMETER_PATHS:
            column = f"final_{field}"
            if column in row and row[column] != state["final_rates"][field]:
                raise ValueError(f"{context} {column}={row[column]!r}")
        for field, expected in (
            ("run_prefix", metadata["run_prefix"]),
            ("solvent_baseline", "ss_solvent"),
            ("scoring_type", "static"),
            ("baseline_tax_assumption_name", "trustees-2025-core-thresholds-v1"),
            ("baseline_tax_assumption_active", True),
        ):
            if row.get(field) != expected:
                raise ValueError(f"{context} {field}={row.get(field)!r}")
        for field in ("name", "active"):
            key = f"tax_assumption_{field}"
            if state.get(key) != row[f"baseline_{key}"]:
                raise ValueError(f"{context} {key}={state.get(key)!r}")
        for field in VALUE_COLUMNS:
            number(row, field, context)
            if field.startswith("baseline_") and row[field] != frame[field].iloc[0]:
                raise ValueError(f"{context} {field}={row[field]}")
        split = sum(row[f] for f in VALUE_COLUMNS if f.startswith("solvent_"))
        if abs(split - row["revenue_impact"]) > 1e-8:
            raise ValueError(f"{context} solvent split={split}")
        base = number(row, "baseline_social_security", context)
        changed = number(row, "reform_social_security", context)
        if not math.isclose(
            base, state["gap_after_final"]["ss_benefits"], rel_tol=1e-14
        ):
            raise ValueError(f"{context} baseline_social_security={base}")
        differences[reform] = changed - base
        if abs(changed - base) > 1_000_000:
            raise ValueError(f"{context} social_security difference={changed - base}")
    return differences


def load_anchor_rows(
    anchor_paths: list[Path], run_prefix: str = DEFAULT_RUN_PREFIX
) -> pd.DataFrame:
    if not anchor_paths:
        raise FileNotFoundError("No balanced-fix anchor CSVs found.")

    from modal_batch.balanced_fix import _baseline_records_for_years

    records = _baseline_records_for_years(list(BALANCED_FIX_PUBLISH_ANCHOR_YEARS))
    verification = {}
    frames = []
    for path in anchor_paths:
        frame = pd.read_csv(path)
        metadata = _anchor_metadata(path, frame, run_prefix)
        year = metadata["year"]
        if year not in records or str(year) in verification:
            raise ValueError(f"ss_solvent duplicate or unexpected anchor year={year}")
        verification[str(year)] = {
            **_verify_state(metadata, records[year]),
            "benefit_differences_dollars": _verify_stack(frame, metadata),
            "metadata_sha256": file_sha256(path.with_suffix(".metadata.json")),
        }
        frame = frame.drop(
            columns=["baseline_social_security", "reform_social_security", "run_prefix"]
        )
        frame["anchor_source_path"] = str(
            path.relative_to(REPO) if path.is_relative_to(REPO) else path
        )
        frame["anchor_source_sha256"] = metadata["rows_csv_sha256"]
        frames.append(frame)

    anchors = pd.concat(frames, ignore_index=True)
    anchors["year"] = anchors["year"].astype(int)
    anchors["reform_name"] = anchors["reform_name"].astype(str)

    required = {
        (reform, year)
        for reform in BALANCED_FIX_REFORMS
        for year in BALANCED_FIX_PUBLISH_ANCHOR_YEARS
    }
    present = set(zip(anchors["reform_name"], anchors["year"], strict=False))
    missing = sorted(required - present)
    if missing:
        raise ValueError(f"ss_solvent missing anchor rows: {missing}")
    anchors.attrs["anchor_verification"] = verification
    return anchors


def current_law_default_rows(results: pd.DataFrame) -> pd.DataFrame:
    rows = results[
        results["scoring_type"].astype(str).eq("static")
        & results["reform_name"].astype(str).isin(BALANCED_FIX_REFORMS)
        & results["year"]
        .astype(int)
        .between(
            min(BALANCED_FIX_ANCHOR_YEARS),
            max(BALANCED_FIX_ANCHOR_YEARS),
        )
    ].copy()
    if rows.empty:
        raise RuntimeError("No current-law static rows found for balanced-fix reforms.")

    split_values = rows.apply(
        lambda row: split_revenue_impacts(row, allocation_mode="baselineShares"),
        axis=1,
        result_type="expand",
    )
    rows["solvent_oasdi_impact"] = split_values[1]
    rows["solvent_medicare_hi_impact"] = split_values[2]
    rows["solvent_general_fund_impact"] = (
        rows["revenue_impact"] - split_values[1] - split_values[2]
    )
    return rows


def surrounding_anchor_years(year: int) -> tuple[int, int]:
    anchors = tuple(BALANCED_FIX_PUBLISH_ANCHOR_YEARS)
    if year in anchors:
        return year, year
    for left, right in zip(anchors, anchors[1:], strict=False):
        if left < year < right:
            return left, right
    raise ValueError(f"Year {year} is outside balanced-fix anchor range.")


def build_balanced_fix_results(
    anchors: pd.DataFrame, current_law: pd.DataFrame
) -> pd.DataFrame:
    anchor_lookup = anchors.set_index(["reform_name", "year"])
    rows: list[dict[str, Any]] = []

    for current in current_law.sort_values(["reform_name", "year"]).to_dict("records"):
        reform = str(current["reform_name"])
        year = int(current["year"])
        left_year, right_year = surrounding_anchor_years(year)
        exact_key = (reform, year)

        if exact_key in anchor_lookup.index:
            row = dict(anchor_lookup.loc[exact_key])
            row["reform_name"] = reform
            row["year"] = year
            row["balanced_fix_result_type"] = EXACT_RESULT_TYPE
            row["interpolation_left_year"] = year
            row["interpolation_right_year"] = year
        else:
            # Linearly interpolate the real solvent anchor rows directly. The
            # earlier method scaled the current-law row by an interpolated
            # solvent/current-law ratio; that ratio divides by the current-law
            # value, so it exploded wherever current law crosses zero (option12's
            # phased-out benefit tax produced a spurious crater at 2055/2060) and
            # broke the revenue_impact = reform - baseline identity. Interpolating
            # the anchors directly is artifact-free and internally consistent.
            left_row = anchor_lookup.loc[(reform, left_year)]
            right_row = anchor_lookup.loc[(reform, right_year)]
            row = dict(current)
            row["solvent_baseline"] = "ss_solvent"
            for column in VALUE_COLUMNS:
                row[column] = _interpolate(
                    _as_float(left_row.get(column)),
                    _as_float(right_row.get(column)),
                    year,
                    left_year,
                    right_year,
                )
            row["anchor_source_path"] = ""
            row["anchor_source_sha256"] = ""
            row["balanced_fix_result_type"] = INTERPOLATED_RESULT_TYPE
            row["interpolation_left_year"] = left_year
            row["interpolation_right_year"] = right_year

        row["baseline_scenario"] = "ss_solvent"
        row["source"] = row["balanced_fix_result_type"]
        rows.append(row)

    result = pd.DataFrame(rows)
    result["year"] = result["year"].astype(int)
    result = result.sort_values(["reform_name", "year"]).reset_index(drop=True)

    split_total = (
        result["solvent_oasdi_impact"]
        + result["solvent_medicare_hi_impact"]
        + result["solvent_general_fund_impact"]
    )
    drift = (split_total - result["revenue_impact"]).abs().max()
    if drift > 1e-8:
        raise AssertionError(f"Balanced-fix split drift exceeds tolerance: {drift}")
    result.attrs.update(anchors.attrs)
    return result


def metadata_for(
    result: pd.DataFrame,
    anchor_paths: list[Path],
    run_prefix: str,
    current_law_results: Path,
) -> dict[str, Any]:
    return {
        "schema": "crfb_balanced_fix_public_results/v1",
        "anchor_verification": result.attrs["anchor_verification"],
        "generated_at": datetime.now(UTC).isoformat(),
        "run_prefix": run_prefix,
        "baseline_scenario": "ss_solvent",
        "current_law_results": str(
            current_law_results.relative_to(REPO)
            if current_law_results.is_relative_to(REPO)
            else current_law_results
        ),
        "planned_anchor_years": list(BALANCED_FIX_ANCHOR_YEARS),
        "promoted_spot_check_years": list(BALANCED_FIX_SPOT_CHECK_YEARS),
        "anchor_years": list(BALANCED_FIX_PUBLISH_ANCHOR_YEARS),
        "reforms": list(BALANCED_FIX_REFORMS),
        "year_start": int(result["year"].min()),
        "year_end": int(result["year"].max()),
        "rows": int(len(result)),
        "exact_rows": int(
            result["balanced_fix_result_type"].eq(EXACT_RESULT_TYPE).sum()
        ),
        "interpolated_rows": int(
            result["balanced_fix_result_type"].eq(INTERPOLATED_RESULT_TYPE).sum()
        ),
        "interpolation_method": (
            "For each reform and metric, linearly interpolate the real solvent "
            "anchor rows by year between the exact anchor years 2035, 2050, "
            "2065, 2075, and 2100. 2065 was promoted from validation spot-check "
            "to exact anchor because the direct option12 split materially "
            "differed from the 2035/2050/2075/2100-only interpolation."
        ),
        "split_contract": (
            "solvent_oasdi_impact + solvent_medicare_hi_impact + "
            "solvent_general_fund_impact equals revenue_impact for every row."
        ),
        "anchor_sources": [
            {
                "path": str(
                    path.relative_to(REPO) if path.is_relative_to(REPO) else path
                ),
                "sha256": file_sha256(path),
            }
            for path in anchor_paths
        ],
    }


def write_outputs(
    result: pd.DataFrame,
    metadata: dict[str, Any],
    outputs: list[Path],
    metadata_outputs: list[Path],
) -> None:
    for output in outputs:
        output.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(output, index=False, float_format="%.10f")
    for output in metadata_outputs:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


def main() -> int:
    args = parse_args()
    anchor_paths = discover_anchor_paths(args.anchor_csv, args.anchor_glob)
    anchors = load_anchor_rows(anchor_paths, args.run_prefix)
    current_law = current_law_default_rows(pd.read_csv(args.results))
    result = build_balanced_fix_results(anchors, current_law)
    validate_cells(result, "ss_solvent")
    expected = {
        (reform, year)
        for reform in BALANCED_FIX_REFORMS
        for year in range(
            min(BALANCED_FIX_ANCHOR_YEARS), max(BALANCED_FIX_ANCHOR_YEARS) + 1
        )
    }
    missing = expected - set(zip(result.reform_name, result.year, strict=True))
    if missing:
        raise ValueError(f"ss_solvent missing display rows={sorted(missing)}")
    metadata = metadata_for(
        result, anchor_paths, args.run_prefix, args.results.resolve()
    )
    outputs = args.output or list(DEFAULT_OUTPUTS)
    metadata_outputs = args.metadata_output or list(DEFAULT_METADATA_OUTPUTS)
    write_outputs(result, metadata, outputs, metadata_outputs)
    print(
        "Published balanced-fix results: "
        f"{len(result)} rows, {metadata['exact_rows']} exact, "
        f"{metadata['interpolated_rows']} interpolated."
    )
    for output in outputs:
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
