from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from scripts.publish_balanced_fix_results import (
    DEFAULT_RUN_PREFIX,
    INTERPOLATED_RESULT_TYPE,
    build_balanced_fix_results,
    current_law_default_rows,
)
from src.balanced_fix import BALANCED_FIX_REFORMS


REPO = Path(__file__).resolve().parents[1]


def _current(
    reform: str, year: int, revenue_impact: float = 100.0
) -> dict[str, object]:
    return {
        "reform_name": reform,
        "year": year,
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


def anchor_files(tmp_path, mutate):
    from modal_batch.balanced_fix import _baseline_records_for_years
    from scripts.publish_balanced_fix_results import file_sha256
    from src.balanced_fix import BALANCED_FIX_PUBLISH_ANCHOR_YEARS
    from src.hi_expenditures import hi_expenditures_for_year

    paths = []
    records = _baseline_records_for_years(list(BALANCED_FIX_PUBLISH_ANCHOR_YEARS))
    for year in BALANCED_FIX_PUBLISH_ANCHOR_YEARS:
        record = records[year]
        hi = hi_expenditures_for_year(year)["hi_expenditures"]
        path = tmp_path / f"{year}.csv"
        rows = [_anchor(r, year, 100, 60, 40) for r in BALANCED_FIX_REFORMS]
        for row in rows:
            row.update(
                run_prefix=DEFAULT_RUN_PREFIX,
                baseline_tax_assumption_name="trustees-2025-core-thresholds-v1",
                baseline_social_security=1e12,
                reform_social_security=1e12,
            )
        metadata = {
            "schema": "crfb_balanced_fix_year_result/v1",
            "baseline_record": record,
            "dataset_path": record["dataset_path"],
            "dataset_h5_sha256": record["expected_h5_sha256"],
            "year": year,
            "run_prefix": DEFAULT_RUN_PREFIX,
            "rows_csv": f"/results/{DEFAULT_RUN_PREFIX}/balanced_fix_results/{year}.csv",
            "balanced_fix_state": {
                "tax_assumption_name": "trustees-2025-core-thresholds-v1",
                "tax_assumption_active": True,
                "dataset_path": record["dataset_path"],
                "hi_expenditures": hi,
                "gap_after_final": {
                    "ss_income": 1e12,
                    "ss_benefits": 1e12,
                    "ss_gap": 0,
                    "hi_income": hi,
                    "hi_expenditures": hi,
                    "hi_gap": 0,
                },
                "year": year,
                "hi_rate_increase": -0.003,
                "final_rates": {
                    "ss_employee": 0.06,
                    "ss_employer": 0.06,
                    "hi_employee": 0.013,
                    "hi_employer": 0.013,
                },
            },
        }
        if year == 2100:
            mutate(metadata, rows)
        pd.DataFrame(rows).to_csv(path, index=False)
        metadata.setdefault("rows_csv_sha256", file_sha256(path))
        path.with_suffix(".metadata.json").write_text(json.dumps(metadata))
        paths.append(path)
    return paths


@pytest.mark.parametrize(
    "field,value",
    [
        ("hi_employee", -0.0005),
        ("hi_employer", None),
        ("ss_employee", float("nan")),
        ("ss_employer", float("inf")),
    ],
)
def test_invalid_final_rates(tmp_path, field, value):
    from scripts.publish_balanced_fix_results import load_anchor_rows

    def corrupt(metadata, rows):
        rates = metadata["balanced_fix_state"]["final_rates"]
        if value is None:
            del rates[field]
        else:
            rates[field] = value

    with pytest.raises(ValueError, match=f"2100.*{field}"):
        load_anchor_rows(anchor_files(tmp_path, corrupt))


@pytest.mark.parametrize("field", ["gap_after_final", "baseline_manifest_sha256"])
def test_endpoint_evidence(tmp_path, field):
    from scripts.publish_balanced_fix_results import load_anchor_rows

    def corrupt(metadata, rows):
        if field == "gap_after_final":
            gap = metadata["balanced_fix_state"].setdefault(field, {})
            gap["hi_gap"] = 1e11
            gap["hi_income"] = gap.get("hi_expenditures", 0) + 1e11
        else:
            metadata.setdefault("baseline_record", {})[field] = "0" * 64

    with pytest.raises(ValueError, match=f"2100.*{field}"):
        load_anchor_rows(anchor_files(tmp_path, corrupt))


def test_valid_final_rates_after_reduction(tmp_path):
    from scripts.publish_balanced_fix_results import load_anchor_rows

    assert len(load_anchor_rows(anchor_files(tmp_path, lambda *_: None))) == 20


@pytest.mark.parametrize("field", ["year", "rows_csv_sha256", "run_prefix"])
def test_anchor_identity(tmp_path, field):
    from scripts.publish_balanced_fix_results import load_anchor_rows

    def corrupt(metadata, rows):
        metadata[field] = "wrong"

    with pytest.raises(ValueError, match=f"2100.*{field}"):
        load_anchor_rows(anchor_files(tmp_path, corrupt))


def test_verified_endpoint(tmp_path):
    from scripts.publish_balanced_fix_results import (
        DEFAULT_RESULTS,
        EXACT_RESULT_TYPE,
        load_anchor_rows,
        metadata_for,
    )
    from src.hi_expenditures import hi_expenditures_for_year

    paths = anchor_files(tmp_path, lambda *_: None)
    anchors = load_anchor_rows(paths)
    current = current_law_default_rows(pd.read_csv(DEFAULT_RESULTS))
    result = build_balanced_fix_results(anchors, current)
    evidence = metadata_for(result, paths, DEFAULT_RUN_PREFIX, DEFAULT_RESULTS)
    assert evidence["anchor_verification"]["2100"]["hi_gap"] == 0
    assert len(evidence["anchor_verification"]) == 5
    published = pd.read_csv(REPO / "dashboard/public/data/balanced_fix_results.csv")
    roth = published.query("reform_name == 'option12'").set_index("year")
    payroll = pd.read_csv(REPO / "data/social_security_aux_tr2026.csv").set_index(
        "year"
    )
    for year in range(2098, 2101):
        hi = hi_expenditures_for_year(year)
        assert hi["hi_expenditures"] == pytest.approx(
            hi["hi_taxable_payroll"] * hi["cost_rate"]
        )
        tag = EXACT_RESULT_TYPE if year == 2100 else INTERPOLATED_RESULT_TYPE
        assert roth.loc[year, "balanced_fix_result_type"] == tag
        left, right = roth.loc[[2075, 2100], "revenue_impact"]
        expected = left + (right - left) * (year - 2075) / 25
        base = payroll.loc[year, "taxable_payroll_in_billion_nominal_usd"]
        assert roth.loc[year, "revenue_impact"] == pytest.approx(expected)
        assert 100 * expected / base == pytest.approx(
            [0.5420, 0.5352, 0.5282][year - 2098], abs=0.00005
        )
