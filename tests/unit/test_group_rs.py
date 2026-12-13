from __future__ import annotations

from stock_scout.pipeline.group_rs import build_group_leaderboard, compute_group_rs


def _rows() -> list[dict]:
    return [
        {"ticker": "AAA", "rs_rating": 95, "sector": "Technology", "industry": "Software"},
        {"ticker": "BBB", "rs_rating": 85, "sector": "Technology", "industry": "Software"},
        {"ticker": "CCC", "rs_rating": 60, "sector": "Technology", "industry": "Hardware"},
        {"ticker": "DDD", "rs_rating": 40, "sector": "Energy", "industry": "Oil & Gas"},
        {"ticker": "EEE", "rs_rating": 30, "sector": "Energy", "industry": "Oil & Gas"},
        {"ticker": "FFF", "rs_rating": 20, "sector": "Energy", "industry": "Oil & Gas"},
        {"ticker": "GGG", "rs_rating": None, "sector": "Energy", "industry": "Oil & Gas"},
        {"ticker": "HHH", "rs_rating": 50, "sector": None, "industry": None},
    ]


def test_compute_group_rs_ranks_by_median():
    sectors = compute_group_rs(_rows(), "sector", min_members=3)
    # Technology (median of 95/85/60 = 85) outranks Energy (median 30).
    assert [g["group"] for g in sectors] == ["Technology", "Energy"]
    assert sectors[0]["rank"] == 1 and sectors[1]["rank"] == 2
    tech = sectors[0]
    assert tech["count"] == 3
    assert tech["median_rs"] == 85.0
    assert tech["max_rs"] == 95.0
    # Top members are sorted by RS desc and capped.
    assert [m["ticker"] for m in tech["top"]] == ["AAA", "BBB", "CCC"]
    # Rows with missing RS or missing group are excluded from counts.
    energy = sectors[1]
    assert energy["count"] == 3  # GGG (None RS) dropped


def test_min_members_filter_drops_small_groups():
    # Industries: only "Oil & Gas" has >= 3 valid members; Software(2)/Hardware(1) drop.
    industries = compute_group_rs(_rows(), "industry", min_members=3)
    assert [g["group"] for g in industries] == ["Oil & Gas"]


def test_build_group_leaderboard_shape():
    gl = build_group_leaderboard(_rows())
    assert set(gl.keys()) == {"sectors", "industries"}
    assert gl["sectors"][0]["level"] == "sector"


def test_industry_groups_carry_parent_sector():
    industries = compute_group_rs(_rows(), "industry", min_members=3)
    oil = next(g for g in industries if g["group"] == "Oil & Gas")
    # Industry rows are tagged with their (most common) parent sector so the UI
    # can show a few industries under each sector.
    assert oil["sector"] == "Energy"
    # Sector-level rows don't get a parent-sector key.
    sectors = compute_group_rs(_rows(), "sector", min_members=3)
    assert "sector" not in sectors[0]


def test_industry_parent_sector_is_most_common():
    rows = [
        {"ticker": "A", "rs_rating": 90, "sector": "Technology", "industry": "Semis"},
        {"ticker": "B", "rs_rating": 80, "sector": "Technology", "industry": "Semis"},
        # A stray mislabeled row shouldn't flip the parent sector.
        {"ticker": "C", "rs_rating": 70, "sector": "Industrials", "industry": "Semis"},
    ]
    industries = compute_group_rs(rows, "industry", min_members=3)
    assert industries[0]["sector"] == "Technology"
