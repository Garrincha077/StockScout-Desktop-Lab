"""The report has to break down by Weinstein stage, because that is where the
avoid signal lives.

`markdown_report` printed a stage section from the day it was written and
`build_calibration_report` never produced one, so the section rendered empty and
nobody noticed. It stopped being cosmetic once the bottom focus-score decile was
profiled on 2016+: 84% of it sits in stage 3B or 4, which makes the stage the
sharpest label this study has for what not to buy.
"""
from __future__ import annotations

from stock_scout.backtest.calibration import build_calibration_report

DATES = ["2024-01-31", "2024-02-29", "2024-03-29"]
HORIZONS = ("1m", "3m", "6m")

STAGE_FIELDS = {
    "by_stage_substage": "weinstein_substage",
    "by_stage": "weinstein_stage",
    "by_stage_range_state": "weinstein_stage_range_state",
    "by_stage_trade_bias": "weinstein_stage_trade_bias",
    "by_long_term_context": "weinstein_long_term_context",
}


def _records() -> list[dict]:
    """Stage 2 names win, stage 4 names lose — so a breakdown that works has to
    separate them, not merely list them."""
    out = []
    for d in DATES:
        for i in range(60):
            good = i % 2 == 0
            out.append({
                "ticker": f"T{i:03d}",
                "date": d,
                "fwd": {h: (0.12 if good else -0.06) for h in HORIZONS},
                "sfwd": {h: 0.0 for h in HORIZONS},
                "weinstein_stage": "2" if good else "4",
                "weinstein_substage": "2A_initial_advance" if good else "4B_decline",
                "weinstein_stage_range_state": "expanding" if good else "breaking_down",
                "weinstein_stage_trade_bias": "long" if good else "avoid",
                "weinstein_long_term_context": "secular_recovery" if good else "ambiguous",
            })
    return out


def _report():
    base = {d: {h: [0.0] * 40 for h in HORIZONS} for d in DATES}
    return build_calibration_report(
        records=_records(),
        baseline_by_date=base,
        spy_fwd_by_date={d: {h: 0.0 for h in HORIZONS} for d in DATES},
        metadata={},
        min_sample=10,
    )


def test_every_stage_section_the_markdown_prints_is_actually_built():
    rep = _report()
    for section in STAGE_FIELDS:
        assert section in rep, f"{section} missing — markdown_report renders it empty"
        assert rep[section], f"{section} built but empty"


def test_the_breakdown_separates_the_winners_from_the_losers():
    """A section that merely exists proves nothing; it has to carry the
    difference the stage actually makes."""
    rep = _report()
    advance = rep["by_stage_substage"]["2A_initial_advance"]["3m"]["excess_vs_baseline"]["mean_pct"]
    decline = rep["by_stage_substage"]["4B_decline"]["3m"]["excess_vs_baseline"]["mean_pct"]
    assert advance > 0 > decline
    assert advance - decline > 15.0   # +12% against -6%, so 18 points apart

    assert rep["by_stage_trade_bias"]["avoid"]["3m"]["excess_vs_baseline"]["mean_pct"] < 0
    assert rep["by_stage_trade_bias"]["long"]["3m"]["excess_vs_baseline"]["mean_pct"] > 0


def test_records_without_stage_fields_do_not_invent_a_bucket():
    """Older caches predate the stage fields; they must produce no stage rows
    rather than a bucket labelled None that looks like a real cohort."""
    base = {d: {h: [0.0] * 10 for h in HORIZONS} for d in DATES}
    rep = build_calibration_report(
        records=[{"ticker": "A", "date": DATES[0], "fwd": {"3m": 0.05}, "sfwd": {}}],
        baseline_by_date=base,
        spy_fwd_by_date={},
        metadata={},
        min_sample=1,
    )
    for section in STAGE_FIELDS:
        assert rep[section] == {}
