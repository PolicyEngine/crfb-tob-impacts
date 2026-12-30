from __future__ import annotations

import json
import hashlib
from pathlib import Path

import pandas as pd
import pytest

from scripts.publish_balanced_fix_results import (
    DEFAULT_RUN_PREFIX,
    INTERPOLATED_RESULT_TYPE,
    build_balanced_fix_results,
    current_law_default_rows,
    file_sha256,
    load_anchor_rows,
)
from src.balanced_fix import BALANCED_FIX_PUBLISH_ANCHOR_YEARS, BALANCED_FIX_REFORMS
from src.tax_assumption_loader import TRUSTEES_2025_CORE_THRESHOLDS_ASSUMPTION


REPO = Path(__file__).resolve().parents[1]


def _current(
    reform: str, year: int, revenue_impact: float = 100.0
) -> dict[str, object]:
    return {
        "reform_name": reform,
        "year": year,
        "scenario_h5_uri": "r2://scheduled/current-law.h5",
        "full_h5_result_type": "exact_full_h5",
        "baseline_tax_assumption_name": "trustees",
        "baseline_tax_assumption_active": True,
        "baseline_revenue": 1000.0,
        "reform_revenue": 1000.0 + revenue_impact,
        "revenue_impact": revenue_impact,
        "baseline_tob_medicare_hi": 40.0,
        "reform_tob_medicare_hi": 50.0,
        "tob_medicare_hi_impact": 10.0,
        "baseline_tob_oasdi": 60.0,
        "reform_tob_oasdi": 90.0,
        "tob_oasdi_impact": 30.0,
        "baseline_tob_total": 100.0,
        "reform_tob_total": 140.0,
        "tob_total_impact": 40.0,
        "scoring_type": "static",
        "employer_ss_tax_revenue": 0.0,
        "employer_medicare_tax_revenue": 0.0,
        "oasdi_gain": 0.0,
        "hi_gain": 0.0,
        "oasdi_loss": 0.0,
        "hi_loss": 0.0,
        "oasdi_net_impact": 0.0,
        "hi_net_impact": 0.0,
    }


def _anchor(
    reform: str, year: int, revenue_impact: float, oasdi: float, hi: float
) -> dict[str, object]:
    """A solvent anchor row: reform_revenue - baseline_revenue == revenue_impact,
    and the solvent split sums to revenue_impact."""
    row = _current(reform, year, revenue_impact)
    row.update(
        {
            "solvent_baseline": "ss_solvent",
            "baseline_tax_assumption_name": TRUSTEES_2025_CORE_THRESHOLDS_ASSUMPTION,
            "baseline_ss_benefits": 5000000.0000,
            "reform_ss_benefits": 5000000.0000,
            "run_prefix": DEFAULT_RUN_PREFIX,
            "scenario_h5_uri": f"r2://test/{year}/{reform}/scenario.h5",
            "output_h5_sha256": hashlib.sha256(f"{year}/{reform}".encode()).hexdigest(),
            "solvent_oasdi_impact": oasdi,
            "solvent_medicare_hi_impact": hi,
            "solvent_general_fund_impact": revenue_impact - oasdi - hi,
            "anchor_source_path": f"tmp/{year}.csv",
            "anchor_source_sha256": f"sha-{year}",
        }
    )
    return row


def _build(anchor_ri: dict[int, float], current_ri) -> pd.DataFrame:
    anchors = pd.DataFrame(
        [
            _anchor(reform, year, ri, oasdi=ri * 0.6, hi=ri * 0.4)
            for reform in BALANCED_FIX_REFORMS
            for year, ri in anchor_ri.items()
        ]
    )
    current_rows = [
        _current(reform, year, revenue_impact=current_ri(reform, year))
        for reform in BALANCED_FIX_REFORMS
        for year in range(2035, 2101)
    ]
    current = current_law_default_rows(pd.DataFrame(current_rows))
    return build_balanced_fix_results(anchors, current)


def test_publisher_interpolates_anchors_not_a_current_law_ratio():
    """Non-anchor years must come from a straight interpolation of the real
    solvent anchor rows, independent of the live current-law row. The old scheme
    scaled the current-law row by an interpolated solvent/current-law ratio; this
    fixture makes the current-law row spike at 2040 so the two methods diverge."""
    anchor_ri = {2035: 100.0, 2050: 130.0, 2065: 160.0, 2075: 180.0, 2100: 200.0}
    published = _build(
        anchor_ri,
        current_ri=lambda reform, year: 999.0 if year == 2040 else 100.0,
    )

    row = published[
        (published["reform_name"].eq("option1")) & (published["year"].eq(2040))
    ].iloc[0]
    # Direct interpolation of anchors 2035=100 and 2050=130 at 2040 -> 110.
    expected = 100.0 + (130.0 - 100.0) * (2040 - 2035) / (2050 - 2035)
    assert row["revenue_impact"] == pytest.approx(expected)
    # A ratio scheme would have amplified the 999 current-law spike; direct
    # interpolation ignores it entirely.
    assert row["revenue_impact"] < 200.0


def test_publisher_holds_identities_and_never_craters():
    """revenue_impact == reform_revenue - baseline_revenue and the split identity
    must hold at every interpolated year, and a current-law series that crosses
    zero between anchors (which exploded the old ratio method) must not produce a
    crater — the interpolated totals stay inside the anchor envelope."""
    anchor_ri = {2035: 300.0, 2050: 290.0, 2065: 270.0, 2075: 380.0, 2100: 890.0}
    crater_cl = {2054: 0.0004, 2055: -0.0003, 2058: 0.0002, 2060: -0.0001}
    published = _build(
        anchor_ri,
        current_ri=lambda reform, year: (
            crater_cl.get(year, 100.0) if reform == "option1" else 100.0
        ),
    )

    # Identity 1: revenue_impact reconciles with reform - baseline everywhere.
    ri_off = (
        (
            published["revenue_impact"]
            - (published["reform_revenue"] - published["baseline_revenue"])
        )
        .abs()
        .max()
    )
    assert ri_off < 1e-9

    # Identity 2: the solvent split sums to revenue_impact.
    split = (
        published["solvent_oasdi_impact"]
        + published["solvent_medicare_hi_impact"]
        + published["solvent_general_fund_impact"]
    )
    assert (split - published["revenue_impact"]).abs().max() < 1e-8

    # No crater: option1's interpolated totals over 2035-2065 stay within the
    # 270-300 anchor envelope and never collapse toward the near-zero current law.
    o1 = published[
        (published["reform_name"].eq("option1"))
        & (published["balanced_fix_result_type"].eq(INTERPOLATED_RESULT_TYPE))
        & (published["year"].between(2036, 2064))
    ]
    assert o1["revenue_impact"].between(269.0, 301.0).all()
    assert (o1["revenue_impact"].abs() > 50.0).all()


def test_balanced_fix_publisher_default_prefix_matches_public_metadata():
    metadata = json.loads(
        (
            REPO
            / "results"
            / "modal_runs_production"
            / "balanced_fix_results_metadata.json"
        ).read_text(encoding="utf-8")
    )
    assert DEFAULT_RUN_PREFIX == metadata["run_prefix"]
    # The metadata counter must track the tag the build step actually writes.
    assert metadata["interpolated_rows"] == 244
    assert metadata["exact_rows"] == 20


def _raw_anchors(tmp_path, *, changes=None, duplicate=False):
    from scripts.build_results_contract import DEFAULT_BASELINE_MANIFEST

    datasets = json.loads(DEFAULT_BASELINE_MANIFEST.read_text())["datasets"]
    paths = []
    for year in BALANCED_FIX_PUBLISH_ANCHOR_YEARS:
        rows = [_anchor(r, year, 10, 6, 4) for r in BALANCED_FIX_REFORMS]
        for row in rows:
            for key in ("scenario_h5_uri", "full_h5_result_type", "output_h5_sha256"):
                del row[key]
        if year == 2100:
            rows[-1].update(changes or {})
            if duplicate:
                rows.append(dict(rows[-1], revenue_impact=11))
        path = tmp_path / f"{year}.csv"
        pd.DataFrame(rows).to_csv(path, index=False)
        metadata = {
            "schema": "crfb_balanced_fix_year_result/v1",
            "year": year,
            "run_prefix": DEFAULT_RUN_PREFIX,
            "rows_csv_sha256": file_sha256(path),
            "balanced_fix_state": {
                "year": year,
                "tax_assumption_name": TRUSTEES_2025_CORE_THRESHOLDS_ASSUMPTION,
                "tax_assumption_active": True,
                "tax_assumption_start_year": 2035,
                "tax_assumption_end_year": 2100,
            },
        }
        dataset = next(d for d in datasets if d["year"] == year)
        metadata["dataset_h5_sha256"] = dataset["h5_sha256"]
        metadata["baseline_record"] = {
            "year": year,
            "baseline_manifest": str(DEFAULT_BASELINE_MANIFEST),
            "baseline_manifest_sha256": file_sha256(DEFAULT_BASELINE_MANIFEST),
            "expected_h5_sha256": dataset["h5_sha256"],
        }
        artifacts = {}
        for reform in ("solvent_baseline", *BALANCED_FIX_REFORMS):
            root = (
                f"{DEFAULT_RUN_PREFIX}/balanced_fix_full_h5/year={year}/reform={reform}"
            )
            digest = hashlib.sha256(root.encode()).hexdigest()
            artifacts[reform] = {
                "year": year,
                "reform_id": reform,
                "run_prefix": DEFAULT_RUN_PREFIX,
                "balanced_fix_state": metadata["balanced_fix_state"],
                "full_reform_output_h5_saved": True,
                "output_h5_sha256": digest,
                "scenario_h5": {"sha256": digest},
                "object_store": {
                    "bucket": "test",
                    "scenario_key": f"{root}/scenario.h5",
                },
                "object_store_post_upload_validation": {
                    "validated": True,
                    "bucket": "test",
                    "scenario_key": f"{root}/scenario.h5",
                    "scenario_sha256": digest,
                    "completion_key": f"{root}/complete.json",
                },
            }
        metadata["h5_artifacts"] = artifacts
        path.with_suffix(".metadata.json").write_text(json.dumps(metadata))
        paths.append(path)
    return paths


@pytest.mark.parametrize(
    "changes",
    [
        {"reform_ss_benefits": 6000001.0000},
        {"baseline_ss_benefits": None},
        {"baseline_tax_assumption_name": None},
        {"run_prefix": "special-case-adhoc"},
        {"solvent_baseline": "current_law"},
    ],
)
def test_invalid_stack(tmp_path, changes):
    with pytest.raises(ValueError):
        load_anchor_rows(_raw_anchors(tmp_path, changes=changes))


def test_stack_boundary_and_conflict(tmp_path):
    paths = _raw_anchors(tmp_path, changes={"reform_ss_benefits": 6000000.0000})
    assert len(load_anchor_rows(paths)) == 20
    with pytest.raises(ValueError, match="Conflicting"):
        load_anchor_rows(_raw_anchors(tmp_path, duplicate=True))


def test_shared_cut(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import src.balanced_fix as bf

    state = SimpleNamespace(
        year=2100,
        dataset_path="test.h5",
        current_law_reform="tax",
        rate_reform="rates",
        reduced_social_security=[90.0000],
    )
    factory = Mock()
    monkeypatch.setattr(bf, "dataset_microsimulation", factory)
    for extra in (None, "roth"):
        sim = bf.build_solvent_sim_from_state(state, extra_reform=extra)
        sim.set_input.assert_called_with("social_security", 2100, [90.0000])
        expected = ("tax", "rates") + ((extra,) if extra else ())
        assert factory.call_args.kwargs["reform"] == expected
    totals = bf.ScenarioAggregate(100, 2, 3, 5, 90, 200, 0, 0)
    row = bf.result_row_with_split(
        reform_id="option12",
        year=2100,
        baseline=bf.baseline_result_from_aggregate(totals),
        reform_aggregate=totals,
    )
    assert row["baseline_ss_benefits"] == row["reform_ss_benefits"] == 90.0000


@pytest.mark.parametrize("fault", ["missing", "dataset", "prefix", "baseline"])
def test_bad_lineage(tmp_path, fault):
    paths = _raw_anchors(tmp_path)
    path = paths[-1].with_suffix(".metadata.json")
    meta = json.loads(path.read_text())
    artifact = meta["h5_artifacts"]["option12"]
    if fault == "missing":
        del artifact["output_h5_sha256"]
    elif fault == "dataset":
        meta["dataset_h5_sha256"] = "a" * 64
    elif fault == "prefix":
        artifact["run_prefix"] = "another"
    else:
        del meta["h5_artifacts"]["solvent_baseline"]
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        load_anchor_rows(paths)


def test_solvent_lineage(tmp_path):
    import jsonschema
    from scripts import build_results_contract as builder

    anchors = load_anchor_rows(_raw_anchors(tmp_path))
    current = pd.DataFrame(
        [_current(r, y) for r in BALANCED_FIX_REFORMS for y in range(2035, 2101)]
    )
    result = build_balanced_fix_results(anchors, current)
    rows = result[result.reform_name == "option12"].set_index("year")
    assert pd.isna(rows.loc[2040, "scenario_h5_uri"])
    for side, year in (("left", 2035), ("right", 2050)):
        assert (
            rows.loc[2040, f"{side}_anchor_sha256"]
            == rows.loc[year, "output_h5_sha256"]
        )
    assert "reform=solvent_baseline" in rows.loc[2100, "baseline_h5_uri"]
    path = tmp_path / "solvent.csv"
    result.to_csv(path, index=False)
    contract = builder.build_contract(
        builder.DEFAULT_DISPLAY,
        builder.DEFAULT_BASELINE_MANIFEST,
        builder.DEFAULT_LIVE_STATUS,
        solvent_path=path,
    )
    jsonschema.validate(
        contract, json.loads((REPO / "contracts/results.schema.json").read_text())
    )
    assert len(contract["ss_solvent"]) == 264
