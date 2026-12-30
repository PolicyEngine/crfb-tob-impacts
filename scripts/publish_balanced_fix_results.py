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
import re
from pathlib import Path
from typing import Any

import pandas as pd

from src.balanced_fix import (
    BALANCED_FIX_ANCHOR_YEARS,
    BALANCED_FIX_PUBLISH_ANCHOR_YEARS,
    BALANCED_FIX_REFORMS,
    BALANCED_FIX_SPOT_CHECK_YEARS,
)
from src.tax_assumption_loader import TRUSTEES_2025_CORE_THRESHOLDS_ASSUMPTION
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
SOLVENT_MANIFESTS = (
    "baseline-dataset-manifest-v2pop.json",
    "baseline-dataset-manifest-v2pop-noclone.json",
)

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


def _validate_stack(frame: pd.DataFrame, meta: dict, run_prefix: str) -> None:
    year = meta.get("year")
    state = meta.get("balanced_fix_state") or {}
    assumption = TRUSTEES_2025_CORE_THRESHOLDS_ASSUMPTION
    if (
        meta.get("schema") != "crfb_balanced_fix_year_result/v1"
        or year not in BALANCED_FIX_PUBLISH_ANCHOR_YEARS
        or state.get("year") != year
        or not run_prefix.strip()
        or "adhoc" in run_prefix.lower().replace("-", "").replace("_", "")
        or meta.get("run_prefix") != run_prefix
        or state.get("tax_assumption_name") != assumption
        or state.get("tax_assumption_active") is not True
        or state.get("tax_assumption_start_year") != 2035
        or state.get("tax_assumption_end_year") != 2100
    ):
        raise ValueError(f"Invalid solvent year metadata for {year}")
    expected = {
        "year": year,
        "run_prefix": run_prefix,
        "solvent_baseline": "ss_solvent",
        "scoring_type": "static",
        "baseline_tax_assumption_name": assumption,
        "baseline_tax_assumption_active": True,
    }
    for column, value in expected.items():
        if column not in frame or not frame[column].eq(value).all():
            raise ValueError(f"Invalid {column} for solvent anchor {year}")
    for column in ("baseline_ss_benefits", "reform_ss_benefits"):
        if column not in frame:
            raise ValueError(f"Missing {column} for solvent anchor {year}")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        if not frame[column].map(math.isfinite).all():
            raise ValueError(f"Missing {column} for solvent anchor {year}")
    delta = frame["baseline_ss_benefits"] - frame["reform_ss_benefits"]
    if delta.abs().gt(1e6).any():
        raise ValueError(f"Solvent benefit difference exceeds $1 million in {year}")
    for field in ("tax_assumption_start_year", "tax_assumption_end_year"):
        frame[field] = state[field]


def _artifact(meta: dict, reform: str) -> tuple[str, str]:
    year, prefix = meta["year"], meta["run_prefix"]
    artifact = (meta.get("h5_artifacts") or {}).get(reform) or {}
    digest = artifact.get("output_h5_sha256")
    store = artifact.get("object_store") or {}
    verified = artifact.get("object_store_post_upload_validation") or {}
    key = store.get("scenario_key", "")
    suffix = f"{prefix}/balanced_fix_full_h5/year={year}/reform={reform}/scenario.h5"
    if (
        artifact.get("year") != year
        or artifact.get("reform_id") != reform
        or artifact.get("run_prefix") != prefix
        or artifact.get("balanced_fix_state") != meta["balanced_fix_state"]
        or artifact.get("full_reform_output_h5_saved") is not True
        or not re.fullmatch("[0-9a-f]{64}", digest or "")
        or (artifact.get("scenario_h5") or {}).get("sha256") != digest
        or not store.get("bucket")
        or not f"/{key}".endswith(f"/{suffix}")
        or verified.get("validated") is not True
        or verified.get("scenario_sha256") != digest
        or verified.get("bucket") != store["bucket"]
        or verified.get("scenario_key") != key
        or verified.get("completion_key") != str(Path(key).with_name("complete.json"))
    ):
        raise ValueError(f"Invalid solvent H5 evidence for {reform} in {year}")
    return f"r2://{store['bucket']}/{key}", digest


def _attach_lineage(frame: pd.DataFrame, meta: dict) -> None:
    record = meta.get("baseline_record") or {}
    name = Path(record.get("baseline_manifest") or "").name
    manifest = REPO / "docs/current/manifests" / name
    year = meta["year"]
    digest = meta.get("dataset_h5_sha256")
    if (
        name not in SOLVENT_MANIFESTS
        or record.get("baseline_manifest_sha256") != file_sha256(manifest)
        or record.get("year") != year
        or record.get("expected_h5_sha256") != digest
        or not any(
            item["year"] == year and item["h5_sha256"] == digest
            for item in json.loads(manifest.read_text())["datasets"]
        )
    ):
        raise ValueError(f"Solvent dataset manifest mismatch in {year}")
    frame["dataset_h5_sha256"] = digest
    frame["baseline_manifest_sha256"] = record["baseline_manifest_sha256"]
    frame["baseline_manifest"] = name
    frame["baseline_h5_uri"], frame["baseline_h5_sha256"] = _artifact(
        meta, "solvent_baseline"
    )
    for reform in frame["reform_name"].unique():
        uri, sha = _artifact(meta, reform)
        mask = frame["reform_name"].eq(reform)
        frame.loc[mask, "scenario_h5_uri"] = uri
        frame.loc[mask, "output_h5_sha256"] = sha


def load_anchor_rows(
    anchor_paths: list[Path], run_prefix: str = DEFAULT_RUN_PREFIX
) -> pd.DataFrame:
    if not anchor_paths:
        raise FileNotFoundError("No balanced-fix anchor CSVs found.")

    frames = []
    for path in anchor_paths:
        frame = pd.read_csv(path)
        meta = json.loads(path.with_suffix(".metadata.json").read_text())
        if meta.get("rows_csv_sha256") != file_sha256(path):
            raise ValueError(f"Anchor CSV digest mismatch: {path}")
        _validate_stack(frame, meta, run_prefix)
        _attach_lineage(frame, meta)
        frame["anchor_source_path"] = str(
            path.relative_to(REPO) if path.is_relative_to(REPO) else path
        )
        frame["anchor_source_sha256"] = file_sha256(path)
        frames.append(frame)

    anchors = pd.concat(frames, ignore_index=True)
    anchors["year"] = anchors["year"].astype(int)
    anchors["reform_name"] = anchors["reform_name"].astype(str)
    anchors = anchors[anchors["year"].isin(BALANCED_FIX_PUBLISH_ANCHOR_YEARS)].copy()
    keys = ["reform_name", "year"]
    content = anchors.drop(columns=["anchor_source_path", "anchor_source_sha256"])
    if content.drop_duplicates().duplicated(keys).any():
        raise ValueError("Conflicting balanced-fix anchors for the same reform/year")
    anchors = anchors.drop_duplicates(keys)

    required = {
        (reform, year)
        for reform in BALANCED_FIX_REFORMS
        for year in BALANCED_FIX_PUBLISH_ANCHOR_YEARS
    }
    present = set(zip(anchors["reform_name"], anchors["year"], strict=False))
    missing = sorted(required - present)
    if missing:
        raise RuntimeError(f"Missing balanced-fix anchor rows: {missing}")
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
            row = {
                "year": year,
                "reform_name": reform,
                "scoring_type": "static",
                "left_anchor_sha256": left_row["output_h5_sha256"],
                "right_anchor_sha256": right_row["output_h5_sha256"],
            }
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
        row["full_h5_result_type"] = row["balanced_fix_result_type"]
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
    return result


def metadata_for(
    result: pd.DataFrame,
    anchor_paths: list[Path],
    run_prefix: str,
    current_law_results: Path,
) -> dict[str, Any]:
    return {
        "schema": "crfb_balanced_fix_public_results/v1",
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
