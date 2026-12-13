"""The query layer over a finished scan.

Two of these tests exist because of things that actually went wrong while the
layer was being built, and both are about the same mistake in different clothes:
a query over `ohlcv_daily` answers a question about *bars*, but the question
being asked is about *tradeable names*, and those are not the same set.

Everything here runs on a fixture built in a temp directory. Nothing touches the
live store or the real `reports/`.
"""
from __future__ import annotations

import importlib.util
import json
import re
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from stock_scout.screener.conditions import Cond, all_of, any_of
from stock_scout.screener.personas import PERSONAS, get
from stock_scout.screener.screen_spec import ScreenSpec, parse_natural_language

REPO = Path(__file__).resolve().parents[2]


def _load_ask_scout():
    """`scripts/` is not a package, so load the module by path."""
    spec = importlib.util.spec_from_file_location(
        "ask_scout", REPO / "scripts" / "ask_scout.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ask_scout = _load_ask_scout()

AS_OF = date(2026, 7, 31)

# ticker -> (price, sma50, sma150, sma200, rs_rating, dist_52w_high)
CANDIDATES = {
    # Textbook trend template: stacked averages, well off the low.
    "GOOD": (100.0, 90.0, 80.0, 70.0, 95.0, -3.0),
    # Same strength, but the 150-day sits below the 200-day - leg 2 fails.
    "BROKEN": (100.0, 90.0, 60.0, 70.0, 95.0, -3.0),
    # Volume dried up after a spike.
    "DRYUP": (50.0, 45.0, 40.0, 35.0, 92.0, -8.0),
    # Never did anything: flat volume throughout.
    "QUIET": (50.0, 45.0, 40.0, 35.0, 91.0, -9.0),
}
# In the bars but NOT in the report - a delisted shell the scan already dropped.
SHELL = "SHELL"


def _sessions(tmp_path: Path) -> Path:
    session = tmp_path / "reports" / str(AS_OF)
    session.mkdir(parents=True)
    rows = []
    for tkr, (px, s50, s150, s200, rs, d52) in CANDIDATES.items():
        triggered = tkr in {"GOOD", "DRYUP"}
        rows.append({
            "ticker": tkr, "price": px, "sma50": s50, "sma150": s150,
            "sma200": s200, "rs_rating": rs, "distance_to_52w_high_pct": d52,
            "atr20": 2.0,
            "score": 50.0, "primary_setup": "high_rs",
            "weinstein_substage": "2B_healthy_advance",
            "avg_dollar_volume_50d": 50_000_000.0,
            "as_of": str(AS_OF),
            "risk_level": "elevated" if tkr == "DRYUP" else "none",
            "setups": {
                "high_rs": {
                    "triggered": True,
                    "actionability": "near_actionable",
                    "sub_state": "near_trigger",
                    "score": 70.0,
                    "failed_conditions": [],
                    "raw_features": {},
                    "trigger_level": -1.0 if tkr == "QUIET" else px * 1.02,
                    "invalidation_level": px * 0.95,
                },
                "tight_breakout": {
                    "triggered": triggered,
                    "actionability": "forming" if triggered else "not_valid",
                    "sub_state": "at_pivot",
                    "score": 75.0,
                    "failed_conditions": [] if triggered else ["no_atr_contraction"],
                    "raw_features": {"volume_dryup_score": 60.0},
                    "trigger_level": px * 1.02,
                    "invalidation_level": px * 0.95,
                },
                "rwb_squeeze_thrust": {
                    "triggered": triggered,
                    "actionability": "forming" if triggered else "not_valid",
                    "sub_state": "forming",
                    "score": 71.0,
                    "failed_conditions": [] if triggered else ["not_compressed"],
                    "raw_features": {"volume_dryup_score": 60.0},
                    # Already crossed, but still within 0.5 ATR. This differs
                    # from the candidate's primary high_rs plan and proves the
                    # normalized setup row assesses its own detector levels.
                    "trigger_level": px * 0.995,
                    "invalidation_level": px * 0.94,
                },
            },
        })
        if tkr == "BROKEN":
            rows[-1]["trade_plan"] = {
                "status": "trigger_pending",
                "reason_codes": ["trigger_pending"],
                "trigger_state": "pending",
                "trigger_reference_level": px * 1.02,
                "entry_reference_level": px * 1.02,
                "structural_invalidation_level": px * 0.95,
                "entry_risk_pct": 6.86,
                "extension_atr": None,
                "tactical_stop_level": None,
                "tactical_risk_pct": None,
                "source": "primary_detector",
                "version": 1,
            }
    (session / "candidates.json").write_text(json.dumps(rows), encoding="utf-8")
    (session / "run_metadata.json").write_text(
        json.dumps({"base_date": str(AS_OF)}), encoding="utf-8"
    )
    return session


def _store(tmp_path: Path) -> Path:
    """300 business days per ticker, ending on AS_OF.

    Enough to warm a 200-day average as it stood a month ago, which is what the
    trend template's third leg needs.
    """
    path = tmp_path / "market.duckdb"
    con = duckdb.connect(str(path))
    con.execute(
        "CREATE TABLE ohlcv_daily (ticker TEXT, date DATE, open DOUBLE,"
        " high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT)"
    )
    days: list[date] = []
    d = AS_OF
    while len(days) < 300:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()

    rows = []
    for tkr in [*CANDIDATES, SHELL]:
        for i, day in enumerate(days):
            bars_ago = len(days) - i  # 1 == most recent
            close = 10.0 + i * 0.3  # steadily rising: averages slope up
            volume = 1_000_000
            if tkr == "DRYUP":
                # A spike ~20 sessions back, then near-silence.
                if 15 <= bars_ago <= 25:
                    volume = 8_000_000
                elif bars_ago <= 5:
                    volume = 200_000
            elif tkr == SHELL:
                # The trap: essentially no volume, then one print. Its prior
                # 50-day average is ~zero, so rvol explodes.
                volume = 1 if bars_ago > 25 else (5_000_000 if bars_ago <= 25 else 1)
                if bars_ago <= 5:
                    volume = 1
            rows.append((tkr, day, close, close * 1.02, close * 0.98, close, volume))
    con.executemany("INSERT INTO ohlcv_daily VALUES (?,?,?,?,?,?,?)", rows)
    con.close()
    return path


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    """Built once: the fixture is read-only, and rebuilding it per test cost 20s."""
    tmp_path = tmp_path_factory.mktemp("scout")
    session = _sessions(tmp_path)
    return ask_scout.connect(session, history=True, store=_store(tmp_path))


# --- the question that started this ---------------------------------------

DRYUP_SQL = """
SELECT c.ticker FROM cand c JOIN hist h USING (ticker)
WHERE h.peak_rvol_prior >= 2.0 AND h.rvol_last5 <= 0.6
"""


def test_volume_dries_up_after_a_spike(con):
    """'Volume is drying up, and before that relative volume was over 2.'"""
    found = {r[0] for r in con.execute(DRYUP_SQL).fetchall()}
    assert "DRYUP" in found
    assert "QUIET" not in found, "a name with flat volume has no spike to dry up from"


def test_the_shell_never_reaches_the_answer(con):
    """The trap, pinned.

    SHELL has by far the most extreme rvol in the bars - its average volume
    before the print was 1 share. Run the same query against `ohlcv_daily`
    unjoined and it leads the results. It must not appear here, because the
    scan already judged it untradeable and left it out of the report.
    """
    found = {r[0] for r in con.execute(DRYUP_SQL).fetchall()}
    assert SHELL not in found

    # And prove the trap is real rather than hypothetical. Ask the same
    # question of the raw bar table, with no join to the report: the shell now
    # not only appears, it leads by an order of magnitude, because its average
    # volume before the print was one share.
    unjoined = con.execute("""
        WITH b AS (
            SELECT ticker, volume,
                   avg(volume) OVER (PARTITION BY ticker ORDER BY date
                                     ROWS BETWEEN 50 PRECEDING AND 1 PRECEDING) AS av50
            FROM mkt.ohlcv_daily)
        SELECT ticker, max(volume / av50) AS peak FROM b WHERE av50 > 0
        GROUP BY ticker ORDER BY peak DESC LIMIT 1
    """).fetchone()
    assert unjoined[0] == SHELL, "the fixture no longer reproduces the trap"


def test_bars_and_hist_are_confined_to_the_report(con):
    for view in ("bars", "hist"):
        tickers = {r[0] for r in con.execute(f"SELECT DISTINCT ticker FROM {view}").fetchall()}
        assert SHELL not in tickers
        assert tickers <= set(CANDIDATES)


def test_history_stops_at_the_session_date(con):
    """An old report must not borrow later prices."""
    newest = con.execute("SELECT max(date) FROM bars").fetchone()[0]
    assert newest <= AS_OF


def test_typed_setup_screen_uses_any_matching_setup_not_primary_setup(con, tmp_path):
    session = _sessions(tmp_path)
    screen = ScreenSpec.from_mapping({
        "setup_ids": ["rwb_squeeze_thrust", "tight_breakout"],
        "actionability": ["forming"],
        "min_rs_rating": 90,
        "exclude_extended": True,
        "min_volume_dryup_score": 40,
    })

    payload, _rows, _headers = ask_scout.run_screen_spec(con, session, screen)

    assert payload["as_of"] == str(AS_OF)
    assert payload["filters"]["setup_ids"] == ["rwb_squeeze_thrust", "tight_breakout"]
    assert payload["matched"] == 4
    assert {row["ticker"] for row in payload["rows"]} == {"GOOD", "DRYUP"}
    assert payload["risk_verdict"]["counts"] == {"none": 2, "elevated": 2}
    assert payload["evidence_status"] == "detector"


def test_trade_plan_is_derived_for_a_legacy_report_without_rewriting_it(tmp_path):
    session = _sessions(tmp_path)
    report = session / "candidates.json"
    before = report.read_bytes()

    local = ask_scout.connect(session, history=False)
    row = local.execute("""
        SELECT trade_status, trigger_state, round(entry_risk_pct, 2),
               structural_invalidation_level, tactical_stop_level,
               trade_plan_source
        FROM cand WHERE ticker = 'GOOD'
    """).fetchone()

    assert row == ("trigger_pending", "pending", 6.86, 95.0, None, "legacy_primary_setup")
    assert report.read_bytes() == before


def test_query_enrichment_preserves_a_persisted_new_scan_trade_plan(con):
    row = con.execute("""
        SELECT trade_status, entry_risk_pct, trade_plan_source, trade_plan_version
        FROM cand WHERE ticker = 'BROKEN'
    """).fetchone()

    assert row == ("trigger_pending", 6.86, "primary_detector", 1)


def test_typed_screen_can_require_trade_readiness_and_maximum_risk(con, tmp_path):
    session = _sessions(tmp_path)
    screen = ScreenSpec.from_mapping({
        "setup_ids": ["tight_breakout"],
        "trade_status": "trigger_pending",
        "max_entry_risk_pct": 10,
    })

    payload, _rows, _headers = ask_scout.run_screen_spec(con, session, screen)

    assert payload["matched"] == 2
    assert {row["trade_status"] for row in payload["rows"]} == {"trigger_pending"}
    assert all(row["entry_risk_pct"] <= 10 for row in payload["rows"])


def test_setup_hit_readiness_uses_that_setup_not_the_candidate_primary(con):
    rows = con.execute("""
        SELECT setup_id, trade_status
        FROM setup_hits
        WHERE ticker = 'GOOD' AND setup_id IN ('high_rs', 'rwb_squeeze_thrust')
        ORDER BY setup_id
    """).fetchall()

    assert rows == [
        ("high_rs", "trigger_pending"),
        ("rwb_squeeze_thrust", "entry_ready"),
    ]


def test_setup_hit_invalid_levels_match_the_central_trade_plan_semantics(con):
    setup_row = con.execute("""
        SELECT trade_status, trigger_state, entry_risk_pct,
               structural_invalidation_level, tactical_stop_level
        FROM setup_hits WHERE ticker = 'QUIET' AND setup_id = 'high_rs'
    """).fetchone()
    candidate_row = con.execute("""
        SELECT trade_status, trigger_state, entry_risk_pct,
               structural_invalidation_level, tactical_stop_level
        FROM cand WHERE ticker = 'QUIET'
    """).fetchone()

    assert setup_row == candidate_row
    assert setup_row == ("insufficient_data", "unavailable", None, 47.5, None)


def test_croatian_setup_request_compiles_to_the_expected_typed_screen():
    screen = parse_natural_language(
        "nađi RWB ili tight breakout koji su forming, RS >= 90, nisu extended i imaju volume dry-up"
    )

    assert screen.setup_ids == ("rwb_squeeze_thrust", "tight_breakout")
    assert screen.actionability == ("forming",)
    assert screen.min_rs_rating == 90.0
    assert screen.exclude_extended
    assert screen.min_volume_dryup_score == 40.0


@pytest.mark.parametrize(
    ("phrase", "status"),
    [
        ("RWB spreman za ulaz, rizik najviše 10%", "entry_ready"),
        ("RWB čeka trigger, rizik do 8%", "trigger_pending"),
        ("RWB čeka retest", "wait_for_retest"),
    ],
)
def test_trade_readiness_phrases_compile_to_allowlisted_filters(phrase, status):
    screen = parse_natural_language(phrase)

    assert screen.trade_status == (status,)
    if "rizik" in phrase:
        assert screen.max_entry_risk_pct in {8.0, 10.0}


def test_trade_status_and_risk_are_validated():
    with pytest.raises(ValueError, match="unsupported trade_status"):
        ScreenSpec.from_mapping({"setup_ids": ["rwb_squeeze_thrust"], "trade_status": "buy"})
    with pytest.raises(ValueError, match="max_entry_risk_pct"):
        ScreenSpec.from_mapping({"setup_ids": ["rwb_squeeze_thrust"], "max_entry_risk_pct": 0})


def test_screen_spec_cannot_self_label_as_validated_evidence():
    with pytest.raises(ValueError, match="unknown ScreenSpec fields"):
        ScreenSpec.from_mapping({
            "setup_ids": ["tight_breakout"],
            "evidence_status": "validated_screen",
        })


# --- personas --------------------------------------------------------------

def _run(con, persona_id: str) -> set[str]:
    p = get(persona_id)
    return {
        r[0] for r in con.execute(f"SELECT ticker FROM u WHERE {p.to_sql()}").fetchall()
    }


def test_faithful_minervini_rejects_an_unstacked_average(con):
    """GOOD and BROKEN differ only in leg 2 (sma150 > sma200)."""
    picked = _run(con, "minervini_trend")
    assert "GOOD" in picked
    assert "BROKEN" not in picked


def test_every_browser_strategy_screen_has_a_python_twin():
    """No persona may quietly disappear when it moves to the command line."""
    src = (REPO / "web" / "src" / "lib" / "screener" / "savedScreens.ts").read_text(
        encoding="utf-8"
    )
    block = re.search(r"_STRATEGY_IDS = new Set\(\[(.*?)\]\)", src, re.S).group(1)
    ui_ids = set(re.findall(r'"([a-z0-9_]+)"', block))
    twinned = {p.ui_id for p in PERSONAS if p.ui_id}
    assert ui_ids - twinned == set(), f"browser screens with no Python twin: {ui_ids - twinned}"


def test_divergence_from_the_browser_is_declared():
    """Being stricter is fine; being silently stricter is not."""
    for p in PERSONAS:
        if p.ui_id is None:
            continue
        assert p.stricter_than_ui or p.looser_than_ui or p.omitted or p.matches_ui, (
            f"{p.id} claims to mirror {p.ui_id} with no declared difference - "
            "if it really is identical, set matches_ui=True and say so"
        )


def test_personas_needing_bar_history_say_so():
    assert get("minervini_trend").needs_history  # 52-week low, 200-day slope
    assert not get("kell_doublers").needs_history  # pure snapshot


# --- the guard rails -------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "COPY cand TO 'out.csv'",
    "ATTACH 'other.duckdb' AS x",
    "INSTALL httpfs",
    "DROP TABLE cand",
    "UPDATE cand SET rs_rating = 1",
    "SELECT 1; DROP TABLE cand",
])
def test_only_reads_are_allowed(sql):
    with pytest.raises(SystemExit):
        ask_scout.check_read_only(sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM cand",
    "  with x as (select 1) select * from x",
    "SELECT ticker FROM cand -- a comment mentioning copy\n",
])
def test_plain_reads_pass(sql):
    ask_scout.check_read_only(sql)


def test_the_market_store_is_read_only(con):
    with pytest.raises(duckdb.Error):
        con.execute("INSERT INTO mkt.ohlcv_daily VALUES ('X', DATE '2026-01-01', 1,1,1,1,1)")


# --- the deal pin, made visible --------------------------------------------

def test_adr_windows_match_the_detector():
    """`hist.adr_*` has to use the windows `_has_short_pin` uses, or it is
    describing a different quantity while wearing its name."""
    from stock_scout.data.corporate_actions import MADetectorConfig

    cfg = MADetectorConfig()
    sql = (REPO / "scripts" / "ask_scout.py").read_text(encoding="utf-8")
    assert cfg.short_pin_lookback_bars == 20
    assert f"bars_ago <= {cfg.short_pin_lookback_bars}\n" in sql or \
           f"bars_ago <= {cfg.short_pin_lookback_bars}" in sql
    # prior slice is df[-150:-60], i.e. bars_ago 61..150 counting from the end.
    assert cfg.short_pin_prior_end_bars + 1 == 61
    assert cfg.short_pin_prior_start_bars == 150
    assert (f"bars_ago BETWEEN {cfg.short_pin_prior_end_bars + 1} "
            f"AND {cfg.short_pin_prior_start_bars}") in sql


def test_a_collapsed_range_is_visible_and_a_halt_is_not_mistaken_for_one(con):
    rows = con.execute(
        "SELECT ticker, adr_now, adr_prior, adr_ratio, min_volume_20 FROM u"
    ).fetchall()
    assert rows, "the history join produced nothing"
    for _t, now, prior, ratio, minvol in rows:
        if now is not None and prior:
            assert abs(ratio - now / prior) < 1e-9
        # The fixture trades every day, so the halt guard must be satisfied -
        # it is the column a pin query has to filter on.
        assert minvol is not None and minvol > 0


# --- flagged names are surfaced, not dropped -------------------------------

def test_a_flagged_name_is_announced():
    """A takeover pin raises a score, so flagged names rank high on these screens.

    APGE scored 83.7 on an ADR of 0.25 % - frozen at the deal price, which every
    tightness measure reads as a flawless base. Dropping such a name quietly
    would repeat the bug this tool exists to expose, so it is counted out loud.
    """
    headers = ["ticker", "risk_level"]
    note = ask_scout.flag_note([("AAA", "none"), ("BBB", "elevated")], headers)
    assert "1 of these carry a risk verdict" in note


def test_a_clean_result_says_nothing():
    headers = ["ticker", "risk_level"]
    assert ask_scout.flag_note([("AAA", "none"), ("BBB", None)], headers) == ""
    # And a query that never selected the column cannot be judged on it.
    assert ask_scout.flag_note([("AAA",)], ["ticker"]) == ""


def test_every_persona_carries_the_verdict_column():
    for p in PERSONAS:
        assert "risk_level" in p.columns, f"{p.id} would hide the risk verdict"


# --- condition translation -------------------------------------------------

def test_a_missing_value_fails_every_positive_operator():
    """Matches filters.ts: absent data never silently passes a filter."""
    c = duckdb.connect()
    c.execute("CREATE TABLE t AS SELECT NULL::DOUBLE AS x, NULL::VARCHAR AS s")
    for cond in (
        Cond("x", "gte", 5), Cond("x", "lt", 5), Cond("x", "eq", 5),
        Cond("s", "in", values=("a",)), Cond("x", "is_true"),
        Cond("x", "between", min=1, max=9), Cond("x", "is_set"),
    ):
        n = c.execute(f"SELECT count(*) FROM t WHERE {cond.to_sql()}").fetchone()[0]
        assert n == 0, f"{cond.op} let a NULL through"
    assert c.execute(
        f"SELECT count(*) FROM t WHERE {Cond('x', 'is_unset').to_sql()}"
    ).fetchone()[0] == 1


def test_enum_membership_ignores_case():
    c = duckdb.connect()
    c.execute("CREATE TABLE t AS SELECT 'Actionable_Now' AS s")
    cond = Cond("s", "in", values=("actionable_now",))
    assert c.execute(f"SELECT count(*) FROM t WHERE {cond.to_sql()}").fetchone()[0] == 1


def test_an_empty_group_constrains_nothing():
    assert all_of().to_sql() == "TRUE"


def test_any_is_a_disjunction():
    sql = any_of(Cond("a", "gte", 1), Cond("b", "gte", 2)).to_sql()
    assert " OR " in sql and " AND " not in sql
