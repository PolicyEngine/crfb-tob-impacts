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
# each exact row from its complete run identifier, including the vintage.
PRIMARY_RUNS = {
    "v2pop_tr2026_20260611",
    "v2pop_tr2026_noclone_20260612",
    "noclone_farfix_20260722",
    "lsrfix_behavioral_20260719",
}
CERTIFIED_MANIFEST = "baseline-dataset-manifest-anchor2032-2033.json"
MANIFEST_NAME_BY_RUN_PREFIX = {
    "certinfill_9f1260b_20260625": "baseline-dataset-manifest-9f1260b-certinfill.json",
    "magi100_certrepro_20260706": CERTIFIED_MANIFEST,
    "tax_panel_2005_certrepro_20260717": CERTIFIED_MANIFEST,
    "anchor2062_20260723": CERTIFIED_MANIFEST,
    "option6_bracketfix_20260723": CERTIFIED_MANIFEST,
    "anchor_behavioral_20260723": CERTIFIED_MANIFEST,
}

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
    records = (
        ((record["year"], record) for record in year_records)
        if isinstance(year_records, list)
        else year_records.items()
    )
    by_year = {}
    for key, record in records:
        year = int(key)
        if year in by_year or int(record.get("year", year)) != year:
            raise ValueError(f"Ambiguous year {year} in {path}")
        by_year[year] = record.get("h5_sha256")
    return {year: sha for year, sha in by_year.items() if sha}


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


def build_contract(
    display_path: Path,
    baseline_manifest_path: Path,
    live_status_path: Path,
    supplemental_baseline_manifest_paths: Iterable[Path] | None = None,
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
    year_sha_by_manifest = {baseline_manifest_path: dict(year_sha)}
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
        year_sha_by_manifest[supplemental_path] = supplemental_year_sha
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
        if run_prefix in PRIMARY_RUNS:
            if baseline_manifest_path not in {
                DEFAULT_BASELINE_MANIFEST,
                DEFAULT_BASELINE_MANIFEST.with_name(
                    "baseline-dataset-manifest-v2pop.json"
                ),
            }:
                raise ValueError(f"Unapproved primary manifest for {run_prefix}")
            expected_path = baseline_manifest_path
        elif run_prefix and run_prefix in MANIFEST_NAME_BY_RUN_PREFIX:
            manifest_name = MANIFEST_NAME_BY_RUN_PREFIX[run_prefix]
            expected_path = DEFAULT_BASELINE_MANIFEST.with_name(manifest_name)
        else:
            raise ValueError(f"Unknown run prefix {run_prefix!r} for {reform} {year}")
        by_year = year_sha_by_manifest.get(expected_path, {})
        if year not in by_year:
            raise ValueError(
                "Exact full-H5 row lacks same-year baseline lineage: "
                f"{reform} {year} ({run_prefix}) requires {expected_path.name}."
            )
        return by_year[year]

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
                year
                if year in year_sha
                else min(year_sha, key=lambda y: abs(y - year))
            )
            baseline_sha = year_sha[nearest_sha_year]
        lineage: dict = {
            "baseline_year_h5_sha256": baseline_sha,
        }
        if exact:
            cell = cell_sha.get((reform, year), {}) if scoring == "static" else {}
            lineage["run_prefix"] = row_run_prefix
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
    return {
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
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    contract = build_contract(
        args.display,
        args.baseline_manifest,
        args.live_status,
        args.supplemental_baseline_manifest,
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
