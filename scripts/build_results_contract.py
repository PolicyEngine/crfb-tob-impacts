"""Emit the canonical results contract: every published number with lineage.

One JSON artifact carries the full static panel (exact anchors and
interpolated display rows) where each value chains back to its origins:
the Microcosm base release, the calibrated baseline year H5 (by SHA-256),
the Modal reform run and scenario H5 (by SHA-256), and the Trustees
targets expressed in Microcosm Target grammar (name / entity / measure /
aggregation / period / value / source).

Usage:
    uv run python scripts/build_results_contract.py \
        --display results.csv \
        --output dashboard/public/data/results_contract.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from src.tob_baseline import file_sha256  # noqa: E402

BASE_DATASET = {
    "name": "populace-us-2024-9f1260b-20260611",
    "huggingface_repo": "policyengine/populace-us",
}
DEFAULT_BASELINE_MANIFEST = (
    REPO
    / "docs"
    / "current"
    / "manifests"
    / "baseline-dataset-manifest-v2pop-noclone.json"
)
DEFAULT_SUPPLEMENTAL_BASELINE_MANIFESTS = (
    REPO
    / "docs"
    / "current"
    / "manifests"
    / "baseline-dataset-manifest-9f1260b-certinfill.json",
    REPO
    / "docs"
    / "current"
    / "manifests"
    / "baseline-dataset-manifest-anchor2032-2033.json",
)
DEFAULT_DISPLAY = REPO / "results.csv"
DEFAULT_LIVE_STATUS = REPO / "dashboard" / "public" / "data" / "live_reform_status.csv"

# Exact cells scored on the certified-reproduction dataset family carry that
# family's baseline H5, not the published-family dataset the primary manifest
# records for the same year (audit M-05: magi100/tax_panel_2005@2035). Resolve
# each exact row's baseline sha from the manifest matching its run prefix;
# rows without a mapped prefix fall back to the merged primary-first map.
MANIFEST_NAME_BY_RUN_PREFIX = (
    ("certinfill_9f1260b_", "baseline-dataset-manifest-9f1260b-certinfill.json"),
    ("magi100_certrepro_", "baseline-dataset-manifest-anchor2032-2033.json"),
    ("tax_panel_2005_certrepro_", "baseline-dataset-manifest-anchor2032-2033.json"),
    ("anchor2062_", "baseline-dataset-manifest-anchor2032-2033.json"),
    ("option6_bracketfix_", "baseline-dataset-manifest-anchor2032-2033.json"),
    ("anchor_behavioral_", "baseline-dataset-manifest-anchor2032-2033.json"),
)

EXACT_RESULT_TYPES = {
    "static": "exact_full_h5",
    "behavioral": "exact_behavioral_endpoint_full_h5",
}
DEFAULT_OUTPUT = REPO / "dashboard" / "public" / "data" / "results_contract.json"
TR2026_AUX = REPO / "data" / "social_security_aux_tr2026.csv"

TARGET_SPECS = (
    (
        "oasdi_cost",
        "oasdi_cost_in_billion_nominal_usd",
        "social_security",
        "2026 Trustees Report IV.B1 cost rate x VI.G1 taxable payroll, intermediate assumptions",
    ),
    (
        "ssa_taxable_payroll",
        "taxable_payroll_in_billion_nominal_usd",
        "taxable_earnings_for_social_security",
        "2026 Trustees Report VI.G1, intermediate assumptions",
    ),
    (
        "oasdi_tob_revenue",
        "oasdi_tob_billions_nominal_usd",
        "tob_revenue_oasdi",
        "2026 Trustees Report IV.B2 income rate share x VI.G1 payroll",
    ),
    (
        "hi_tob_revenue",
        "hi_tob_billions_nominal_usd",
        "tob_revenue_medicare_hi",
        "CMS 2026 Medicare Trustees expanded tables, annual through 2100",
    ),
)


def targets_in_microcosm_grammar(anchor_years: list[int]) -> list[dict]:
    aux = pd.read_csv(TR2026_AUX).set_index("year")
    targets: list[dict] = []
    for year in anchor_years:
        if year not in aux.index:
            continue
        row = aux.loc[year]
        for name, column, measure, source in TARGET_SPECS:
            value = row.get(column)
            if pd.isna(value):
                continue
            targets.append(
                {
                    "name": f"{name}_{year}",
                    "entity": "household",
                    "measure": measure,
                    "aggregation": "sum",
                    "period": int(year),
                    "value": float(value) * 1e9,
                    "source": source,
                }
            )
    return targets


def _year_sha_from_manifest(path: Path) -> dict[int, str]:
    manifest = json.loads(path.read_text())
    year_records = manifest.get("years") or manifest.get("datasets") or {}
    if isinstance(year_records, list):
        year_records = {str(r["year"]): r for r in year_records}
    return {
        int(y): r["h5_sha256"] for y, r in year_records.items() if r.get("h5_sha256")
    }


def _resolve_repo_path(path: Path) -> Path:
    path = Path(path)
    if path.is_absolute():
        return path.resolve()
    return (REPO / path).resolve()


def _default_supplemental_baseline_manifest_paths(
    baseline_manifest_path: Path,
) -> tuple[Path, ...]:
    if baseline_manifest_path.resolve() == DEFAULT_BASELINE_MANIFEST.resolve():
        return DEFAULT_SUPPLEMENTAL_BASELINE_MANIFESTS
    return ()


def _supplemental_baseline_manifest_paths(
    baseline_manifest_path: Path,
    supplemental_baseline_manifest_paths: Iterable[Path] | None,
) -> tuple[Path, ...]:
    default_paths = _default_supplemental_baseline_manifest_paths(
        baseline_manifest_path
    )
    if supplemental_baseline_manifest_paths is None:
        return default_paths
    paths = [*default_paths]
    seen = {path.resolve() for path in paths}
    for path in supplemental_baseline_manifest_paths:
        resolved = _resolve_repo_path(path)
        if resolved not in seen:
            paths.append(resolved)
            seen.add(resolved)
    return tuple(paths)


def _solvent_results(path: Path) -> list[dict]:
    from scripts.publish_balanced_fix_results import (
        BALANCED_FIX_PUBLISH_ANCHOR_YEARS,
        BALANCED_FIX_REFORMS,
        EXACT_RESULT_TYPE,
        INTERPOLATED_RESULT_TYPE,
        SOLVENT_MANIFESTS,
        surrounding_anchor_years,
    )

    frame = pd.read_csv(path)
    if not frame["baseline_scenario"].eq("ss_solvent").all():
        raise ValueError("Unexpected solvent scenario")
    rows = frame.set_index(["reform_name", "year"], verify_integrity=True)
    years = BALANCED_FIX_PUBLISH_ANCHOR_YEARS
    required = {
        (r, y) for r in BALANCED_FIX_REFORMS for y in range(min(years), max(years) + 1)
    }
    if set(rows.index) != required:
        raise ValueError("Incomplete solvent panel")
    manifests = {
        name: _year_sha_from_manifest(REPO / "docs/current/manifests" / name)
        for name in SOLVENT_MANIFESTS
    }
    for (reform, year), row in rows.iterrows():
        left, right = surrounding_anchor_years(year)
        if left == right:
            expected = manifests.get(row.get("baseline_manifest"), {}).get(year)
            root = f"/{row.get('run_prefix')}/balanced_fix_full_h5/year={year}/reform="
            if (
                not expected
                or row.get("dataset_h5_sha256") != expected
                or row["balanced_fix_result_type"] != EXACT_RESULT_TYPE
                or not str(row.get("scenario_h5_uri")).endswith(
                    f"{root}{reform}/scenario.h5"
                )
                or not str(row.get("baseline_h5_uri")).endswith(
                    f"{root}solvent_baseline/scenario.h5"
                )
            ):
                raise ValueError(f"Invalid solvent baseline for {reform} {year}")
        elif (
            row["balanced_fix_result_type"] != INTERPOLATED_RESULT_TYPE
            or row["interpolation_left_year"] != left
            or row["interpolation_right_year"] != right
            or row["left_anchor_sha256"] != rows.at[(reform, left), "output_h5_sha256"]
            or row["right_anchor_sha256"]
            != rows.at[(reform, right), "output_h5_sha256"]
            or pd.notna(row.get("scenario_h5_uri"))
            or pd.notna(row.get("output_h5_sha256"))
            or pd.notna(row.get("run_prefix"))
        ):
            raise ValueError(f"Invalid solvent interpolation for {reform} {year}")
    return [row.dropna().to_dict() for _, row in frame.iterrows()]


def build_contract(
    display_path: Path,
    baseline_manifest_path: Path,
    live_status_path: Path,
    supplemental_baseline_manifest_paths: Iterable[Path] | None = None,
    *,
    solvent_path: Path | None = None,
) -> dict:
    display_path = _resolve_repo_path(display_path)
    baseline_manifest_path = _resolve_repo_path(baseline_manifest_path)
    live_status_path = _resolve_repo_path(live_status_path)
    display = pd.read_csv(display_path)
    if "scoring_type" not in display.columns:
        display = display.assign(scoring_type="static")
    manifest = json.loads(baseline_manifest_path.read_text())
    year_sha = _year_sha_from_manifest(baseline_manifest_path)
    strict_supplemental_manifests = supplemental_baseline_manifest_paths is not None
    supplemental_baseline_manifest_paths = _supplemental_baseline_manifest_paths(
        baseline_manifest_path,
        supplemental_baseline_manifest_paths,
    )
    supplemental_manifest_paths: list[str] = []
    year_sha_by_manifest_name: dict[str, dict[int, str]] = {
        baseline_manifest_path.name: dict(year_sha)
    }
    for supplemental_path in supplemental_baseline_manifest_paths:
        if not supplemental_path.exists():
            if strict_supplemental_manifests:
                raise FileNotFoundError(
                    "Supplemental baseline manifest does not exist: "
                    f"{supplemental_path}"
                )
            continue
        supplemental_manifest_paths.append(str(supplemental_path.relative_to(REPO)))
        supplemental_year_sha = _year_sha_from_manifest(supplemental_path)
        year_sha_by_manifest_name[supplemental_path.name] = supplemental_year_sha
        for year, h5_sha in supplemental_year_sha.items():
            year_sha.setdefault(year, h5_sha)

    status = pd.read_csv(live_status_path)
    cell_sha: dict[tuple[str, int], dict] = {}
    for _, row in status.iterrows():
        key = (str(row["reform_name"]), int(row["year"]))
        cell_sha[key] = {
            "run_prefix": row.get("run_prefix") or None,
            "scenario_h5_sha256": row.get("output_h5_sha256") or None,
        }

    # Interpolation parents are per reform and scoring type: pooling exact
    # years globally credited option6-only anchors (2032/2033) and the
    # option12/option5 completion anchor (2062) to reforms that are
    # interpolated at those years (audit M-04).
    exact_mask = display["full_h5_result_type"].isin(EXACT_RESULT_TYPES.values())
    anchor_years_by_group: dict[tuple[str, str], list[int]] = {
        (str(reform), str(scoring)): sorted(
            int(y) for y in group["year"].astype(int).unique()
        )
        for (reform, scoring), group in display[exact_mask].groupby(
            ["reform_name", "scoring_type"]
        )
    }

    def _baseline_sha_for_exact_row(
        reform: str, year: int, run_prefix: str | None
    ) -> str:
        if isinstance(run_prefix, str):
            for prefix, manifest_name in MANIFEST_NAME_BY_RUN_PREFIX:
                if run_prefix.startswith(prefix):
                    if manifest_name not in year_sha_by_manifest_name:
                        # Caller supplied a different manifest set; fall back
                        # to the merged map (and its canonical error).
                        break
                    by_year = year_sha_by_manifest_name[manifest_name]
                    if year in by_year:
                        return by_year[year]
                    raise ValueError(
                        f"Exact row {reform} {year} (prefix {run_prefix}) maps "
                        f"to manifest {manifest_name}, which lacks year {year}."
                    )
        if year not in year_sha:
            raise ValueError(
                "Exact full-H5 row lacks same-year baseline lineage: "
                f"{reform} {year}. Add a supplemental baseline manifest covering "
                "that exact year."
            )
        return year_sha[year]

    results = []
    for _, row in display.iterrows():
        year = int(row["year"])
        reform = str(row["reform_name"])
        scoring = str(row["scoring_type"])
        exact = row["full_h5_result_type"] == EXACT_RESULT_TYPES.get(scoring)
        row_run_prefix = row.get("run_prefix")
        row_run_prefix = (
            str(row_run_prefix)
            if isinstance(row_run_prefix, str) and row_run_prefix
            else None
        )
        if exact:
            baseline_sha = _baseline_sha_for_exact_row(reform, year, row_run_prefix)
        else:
            nearest_sha_year = (
                year if year in year_sha else min(year_sha, key=lambda y: abs(y - year))
            )
            baseline_sha = year_sha[nearest_sha_year]
        lineage: dict = {
            "baseline_year_h5_sha256": baseline_sha,
        }
        if exact:
            cell = cell_sha.get((reform, year), {}) if scoring == "static" else {}
            lineage["run_prefix"] = row_run_prefix or cell.get("run_prefix")
            row_sha = row.get("output_h5_sha256")
            sha = (
                str(row_sha)
                if isinstance(row_sha, str) and row_sha
                else cell.get("scenario_h5_sha256")
            )
            lineage["scenario_h5_sha256"] = (
                sha if isinstance(sha, str) and sha else None
            )
            lineage["interpolated_between"] = None
        else:
            anchor_years = anchor_years_by_group.get((reform, scoring), [])
            below = max((y for y in anchor_years if y < year), default=None)
            above = min((y for y in anchor_years if y > year), default=None)
            # Behavioral interpolated rows carry the ratio-interpolation
            # vintage as their prefix; static interpolated rows have none.
            lineage["run_prefix"] = row_run_prefix
            lineage["scenario_h5_sha256"] = None
            lineage["interpolated_between"] = [
                y for y in (below, above) if y is not None
            ]
        results.append(
            {
                "reform": reform,
                "year": year,
                "scoring_type": str(row.get("scoring_type", "static")),
                "result_type": str(row["full_h5_result_type"]),
                "revenue_impact_billions": float(row["revenue_impact"]),
                "tob_oasdi_impact_billions": _maybe(row, "tob_oasdi_impact"),
                "tob_medicare_hi_impact_billions": _maybe(
                    row, "tob_medicare_hi_impact"
                ),
                "baseline_revenue_billions": _maybe(row, "baseline_revenue"),
                "lineage": lineage,
            }
        )

    scoring_by_prefix: dict[str, str] = {}
    for r in results:
        prefix = r["lineage"].get("run_prefix")
        if prefix:
            scoring_by_prefix.setdefault(prefix, r["scoring_type"])
    run_prefixes = sorted(scoring_by_prefix)
    static_anchor_years = sorted(
        {
            y
            for (_, scoring), years in anchor_years_by_group.items()
            if scoring == "static"
            for y in years
        }
    )
    contract = {
        "schema": "crfb_results_contract/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lineage": {
            "base_dataset": BASE_DATASET,
            "baseline_build": {
                "run_id": str(manifest.get("run_id")),
                "manifest_path": str(baseline_manifest_path.relative_to(REPO)),
                "manifest_sha256": file_sha256(baseline_manifest_path),
                "year_h5_sha256": {str(y): s for y, s in sorted(year_sha.items())},
                "supplemental_manifest_paths": supplemental_manifest_paths,
            },
            "targets": targets_in_microcosm_grammar(static_anchor_years),
            "reform_runs": [
                {
                    "run_prefix": prefix,
                    "scoring_type": scoring_by_prefix[prefix],
                    "cell_count": int(
                        sum(
                            1
                            for r in results
                            if r["lineage"].get("run_prefix") == prefix
                        )
                    ),
                }
                for prefix in run_prefixes
            ],
        },
        "results": results,
    }
    if solvent_path is None and display_path == DEFAULT_DISPLAY:
        candidate = DEFAULT_OUTPUT.with_name("balanced_fix_results.csv")
        # The historical release predates solvent lineage. Never infer its H5s.
        if candidate.exists() and "left_anchor_sha256" in pd.read_csv(
            candidate, nrows=0
        ):
            solvent_path = candidate
    if solvent_path is not None:
        contract["ss_solvent"] = _solvent_results(solvent_path)
    return contract


def _maybe(row: pd.Series, column: str) -> float | None:
    value = row.get(column)
    if value is None or pd.isna(value):
        return None
    return float(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", type=Path, default=DEFAULT_DISPLAY)
    parser.add_argument(
        "--baseline-manifest", type=Path, default=DEFAULT_BASELINE_MANIFEST
    )
    parser.add_argument(
        "--supplemental-baseline-manifest",
        type=Path,
        action="append",
        default=None,
        help=(
            "Additional baseline manifest to merge into lineage. If omitted, "
            "the current-release certinfill manifest is used only with the "
            "default primary baseline manifest. If provided with the default "
            "primary manifest, the current-release certinfill manifest is still "
            "kept and the explicit paths are added."
        ),
    )
    parser.add_argument("--live-status", type=Path, default=DEFAULT_LIVE_STATUS)
    parser.add_argument("--solvent", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    contract = build_contract(
        args.display,
        args.baseline_manifest,
        args.live_status,
        args.supplemental_baseline_manifest,
        solvent_path=args.solvent,
    )

    import jsonschema

    schema = json.loads((REPO / "contracts" / "results.schema.json").read_text())
    jsonschema.validate(contract, schema)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(contract, indent=1) + "\n")
    exact = sum(
        1
        for r in contract["results"]
        if r["result_type"] in EXACT_RESULT_TYPES.values()
    )
    print(
        f"wrote {args.output}: {len(contract['results'])} rows "
        f"({exact} exact, {len(contract['results']) - exact} interpolated), "
        f"{len(contract['lineage']['targets'])} targets, schema valid"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
