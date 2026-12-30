from src.trust_fund_allocation import split_revenue_impacts


def test_split_revenue_impacts_uses_baseline_shares_for_option3():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option3",
            "revenue_impact": 100.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 1.0,
            "tob_medicare_hi_impact": 2.0,
            "oasdi_net_impact": 3.0,
            "hi_net_impact": 4.0,
        }
    )

    assert revenue_impact == 100.0
    assert oasdi_impact == 60.0
    assert hi_impact == 40.0


def test_split_revenue_impacts_respects_current_law_mode_for_option1():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option1",
            "revenue_impact": 100.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 3.0,
            "hi_net_impact": 4.0,
        },
        allocation_mode="currentLaw",
    )

    assert revenue_impact == 100.0
    assert oasdi_impact == 30.0
    assert hi_impact == 70.0


def test_split_revenue_impacts_uses_direct_branching_for_option12():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option12",
            "revenue_impact": 100.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 25.0,
            "hi_net_impact": 75.0,
        }
    )

    assert revenue_impact == 100.0
    assert oasdi_impact == 25.0
    assert hi_impact == 75.0


def test_split_revenue_impacts_uses_net_impacts_for_option5():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option5",
            "revenue_impact": 100.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 15.0,
            "hi_net_impact": 25.0,
        }
    )

    assert revenue_impact == 40.0
    assert oasdi_impact == 15.0
    assert hi_impact == 25.0


def test_split_revenue_impacts_uses_marginal_tob_impacts_for_option7():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option7",
            "revenue_impact": 500.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 15.0,
            "hi_net_impact": 25.0,
        }
    )

    assert revenue_impact == 500.0
    assert oasdi_impact == 30.0
    assert hi_impact == 70.0


def test_split_revenue_impacts_preserves_federal_total_for_raw_tob_fallback():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "balanced_fix",
            "revenue_impact": 500.0,
            "baseline_tob_oasdi": 60.0,
            "baseline_tob_medicare_hi": 40.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 15.0,
            "hi_net_impact": 25.0,
        }
    )

    assert revenue_impact == 500.0
    assert oasdi_impact == 30.0
    assert hi_impact == 70.0


def test_split_revenue_impacts_handles_non_positive_baseline_total():
    revenue_impact, oasdi_impact, hi_impact = split_revenue_impacts(
        {
            "reform_name": "option3",
            "revenue_impact": 100.0,
            "baseline_tob_oasdi": 0.0,
            "baseline_tob_medicare_hi": 0.0,
            "tob_oasdi_impact": 30.0,
            "tob_medicare_hi_impact": 70.0,
            "oasdi_net_impact": 15.0,
            "hi_net_impact": 25.0,
        }
    )

    assert revenue_impact == 100.0
    assert oasdi_impact == 0.0
    assert hi_impact == 0.0


def test_dashboard_allocation_cases():
    row = {
        "revenue_impact": -10,
        "baseline_tob_oasdi": 60,
        "baseline_tob_medicare_hi": 40,
        "tob_oasdi_impact": 4,
        "tob_medicare_hi_impact": 3,
        "oasdi_net_impact": 7,
        "hi_net_impact": -1,
    }
    for name, expected in {
        "option1": (-10, -6, -4),
        "option5": (6, 7, -1),
        "option6": (6, 7, -1),
        "option7": (-10, 4, 3),
        "option12": (6, 7, -1),
        "option13": (-10, 4, 3),
        "option14": (-10, 4, 3),
        "balanced_fix": (-10, 4, 3),
        "reverse_roth": (-10, -13, 3),
    }.items():
        assert split_revenue_impacts(dict(row, reform_name=name)) == expected, name

    reverse = dict(row, reform_name="reverse_roth")
    assert split_revenue_impacts(reverse, "currentLaw") == (-10, -13, 3)
    negative = dict(row, reform_name="option1", baseline_tob_oasdi=-41)
    assert split_revenue_impacts(negative) == (-10, 0, 0)
