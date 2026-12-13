"""Query a finished nightly scan: named trader screens, or ad-hoc SQL.

The nightly leaves `reports/<session>/candidates.json` - about 2,100 names by 135
fields, 39 MB. That is far too large to read, so this script puts DuckDB in front
of it. A filtered query over the snapshot returns in under two seconds; joined
against `ohlcv_daily` it is under ten.

    python scripts/ask_scout.py --list
    python scripts/ask_scout.py --screen minervini_trend
    python scripts/ask_scout.py --screen-spec '{"setup_ids":["tight_breakout"]}'
    python scripts/ask_scout.py --ask "RWB ili tight breakout forming, RS >= 90"
    python scripts/ask_scout.py --sql "SELECT ticker, rs_rating FROM cand WHERE rs_rating > 95"
    python scripts/ask_scout.py --history --sql "SELECT ... FROM bars ..."

Views available to --sql:

    cand   the report snapshot, one row per scanned name
    u      cand, plus the derived history columns when --history is on
    bars   with --history: one row per (ticker, date) with `rvol` and `bars_ago`
    hist   with --history: one row per ticker (52w low/high, 200-day slope, ...)
    setup_hits  one row per detector evaluation in the report snapshot

**`bars` and `hist` are restricted to tickers in the report, and that is a
correctness condition rather than an optimisation.** Run the same window query
against the whole of `ohlcv_daily` and the top of "volume dried up after a spike"
is FINA at rvol 133,745 - a delisted shell whose average volume before the spike
was essentially zero. The nightly scan is what applies the liquidity filter.

Bars are also capped at the report's own date, so querying an old session does
not quietly borrow next month's prices.

The market store is opened read-only. If the nightly is mid-write DuckDB will
refuse the lock, and so will this.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from stock_scout.scoring.trade_plan import (  # noqa: E402
    MAX_ENTRY_RISK_PCT,
    MAX_FRESH_EXTENSION_ATR,
    derive_trade_readiness,
)
from stock_scout.screener.personas import PERSONAS, get  # noqa: E402
from stock_scout.screener.screen_spec import (  # noqa: E402
    ScreenSpec,
    compile_screen,
    parse_natural_language,
    parse_screen_spec,
)

REPORTS = REPO / "reports"
STORE = REPO / "data" / "market" / "market.duckdb"
MAX_JSON = 200_000_000

# Enough calendar days to warm a 200-day average as it stood a month ago, and to
# cover a 52-week low: ~480 trading days.
LOOKBACK_DAYS = 900


def latest_session() -> Path:
    sessions = [p for p in REPORTS.iterdir() if (p / "candidates.json").is_file()]
    if not sessions:
        raise SystemExit(f"no session with candidates.json under {REPORTS}")
    return max(sessions, key=lambda p: (p / "candidates.json").stat().st_mtime)


def resolve_session(arg: str | None) -> Path:
    if not arg:
        return latest_session()
    direct = REPORTS / arg
    if (direct / "candidates.json").is_file():
        return direct
    matches = sorted(
        p for p in REPORTS.glob(f"{arg}*") if (p / "candidates.json").is_file()
    )
    if not matches:
        raise SystemExit(f"no session matching {arg!r} under {REPORTS}")
    return matches[-1]


def session_as_of(session: Path) -> date:
    """The date the scan was run for - not today, and not the file's mtime."""
    meta = session / "run_metadata.json"
    if meta.is_file():
        raw = json.loads(meta.read_text(encoding="utf-8")).get("base_date")
        if raw:
            return date.fromisoformat(str(raw)[:10])
    return date.fromisoformat(session.name[:10])


_TRADE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("trade_status", "VARCHAR"),
    ("trade_reason_codes", "JSON"),
    ("trigger_state", "VARCHAR"),
    ("trigger_reference_level", "DOUBLE"),
    ("entry_reference_level", "DOUBLE"),
    ("structural_invalidation_level", "DOUBLE"),
    ("entry_risk_pct", "DOUBLE"),
    ("extension_atr", "DOUBLE"),
    ("distance_to_trigger_pct", "DOUBLE"),
    ("distance_to_trigger_atr", "DOUBLE"),
    ("tactical_stop_level", "DOUBLE"),
    ("tactical_risk_pct", "DOUBLE"),
    ("trade_plan_source", "VARCHAR"),
    ("trade_plan_version", "INTEGER"),
)


def _enrich_trade_plan(con: duckdb.DuckDBPyConnection) -> None:
    """Add query-friendly trade-plan fields without rewriting the report.

    New reports persist a nested ``trade_plan``. Older reports do not, but they
    still preserve each detector's original trigger and invalidation under
    ``setups``. The shared Python derivation reads either shape, while this
    function writes only to DuckDB's in-memory ``cand`` table.
    """
    columns = {row[0] for row in con.execute("DESCRIBE cand").fetchall()}
    select = {
        name: name if name in columns else f"NULL AS {name}"
        for name in ("price", "atr20", "primary_setup", "setups", "trade_plan")
    }
    rows = con.execute(
        "SELECT ticker, "
        + ", ".join(select[name] for name in select)
        + " FROM cand"
    ).fetchall()

    for name, sql_type in _TRADE_COLUMNS:
        if name not in columns:
            con.execute(f'ALTER TABLE cand ADD COLUMN "{name}" {sql_type}')

    con.execute("""
        CREATE TEMP TABLE _trade_plan_enrichment (
            ticker VARCHAR,
            trade_status VARCHAR,
            trade_reason_codes JSON,
            trigger_state VARCHAR,
            trigger_reference_level DOUBLE,
            entry_reference_level DOUBLE,
            structural_invalidation_level DOUBLE,
            entry_risk_pct DOUBLE,
            extension_atr DOUBLE,
            distance_to_trigger_pct DOUBLE,
            distance_to_trigger_atr DOUBLE,
            tactical_stop_level DOUBLE,
            tactical_risk_pct DOUBLE,
            trade_plan_source VARCHAR,
            trade_plan_version INTEGER
        )
    """)
    enriched: list[tuple[object, ...]] = []
    for ticker, price, atr20, primary_setup, setups, persisted in rows:
        plan, readiness = derive_trade_readiness(
            {
                "price": price,
                "atr20": atr20,
                "primary_setup": primary_setup,
                "setups": setups,
                "trade_plan": persisted,
            },
            source_if_derived="legacy_primary_setup",
        )
        enriched.append((
            ticker,
            readiness["trade_status"],
            json.dumps(plan.reason_codes),
            readiness["trigger_state"],
            plan.trigger_reference_level,
            plan.entry_reference_level,
            plan.structural_invalidation_level,
            readiness["entry_risk_pct"],
            readiness["extension_atr"],
            readiness["distance_to_trigger_pct"],
            readiness["distance_to_trigger_atr"],
            plan.tactical_stop_level,
            plan.tactical_risk_pct,
            plan.source,
            plan.version,
        ))
    if enriched:
        # DuckDB's Python ``executemany`` performs one statement per row and
        # turns a 2,100-name report into a ~12 second startup. Insert bounded
        # parameter batches instead; this keeps the same in-memory-only shape
        # while staying close to the original query latency.
        row_params = "(" + ", ".join("?" for _ in range(15)) + ")"
        for start in range(0, len(enriched), 500):
            batch = enriched[start : start + 500]
            placeholders = ", ".join(row_params for _ in batch)
            params = [value for row in batch for value in row]
            con.execute(
                f"INSERT INTO _trade_plan_enrichment VALUES {placeholders}",
                params,
            )
        assignments = ", ".join(
            f'"{name}" = e."{name}"' for name, _ in _TRADE_COLUMNS
        )
        con.execute(
            f"UPDATE cand AS c SET {assignments} "
            "FROM _trade_plan_enrichment AS e WHERE c.ticker = e.ticker"
        )


def _setup_hits_view(con: duckdb.DuckDBPyConnection, session: Path) -> None:
    """Normalize every detector result; never infer setup from primary_setup.

    Candidate-level ``trade_status`` describes the primary setup. A row in this
    view describes one specific detector, so its readiness must be calculated
    from that detector's own raw levels or an RWB query could inherit a GLB
    status. The thresholds come from the central trade-plan contract.
    """
    columns = {row[0] for row in con.execute("DESCRIBE cand").fetchall()}
    if "setups" not in columns:
        con.execute("""
            CREATE TEMP VIEW setup_hits AS
            SELECT CAST(NULL AS VARCHAR) AS ticker, CAST(NULL AS DATE) AS as_of,
                   CAST(NULL AS VARCHAR) AS setup_id, CAST(NULL AS BOOLEAN) AS triggered,
                   CAST(NULL AS VARCHAR) AS actionability, CAST(NULL AS VARCHAR) AS sub_state,
                   CAST(NULL AS DOUBLE) AS setup_score, CAST(NULL AS JSON) AS failed_conditions,
                   CAST(NULL AS JSON) AS raw_features, CAST(NULL AS DOUBLE) AS trigger_level,
                   CAST(NULL AS DOUBLE) AS invalidation_level, CAST(NULL AS DOUBLE) AS rs_rating,
                   CAST(NULL AS VARCHAR) AS risk_level,
                   CAST(NULL AS VARCHAR) AS trade_status,
                   CAST(NULL AS VARCHAR) AS trigger_state,
                   CAST(NULL AS DOUBLE) AS entry_risk_pct,
                   CAST(NULL AS DOUBLE) AS structural_invalidation_level,
                   CAST(NULL AS DOUBLE) AS tactical_stop_level
            WHERE FALSE
        """)
        return
    as_of = 'c."as_of"' if "as_of" in columns else f"DATE '{session_as_of(session)}'"
    rs_rating = 'c."rs_rating"' if "rs_rating" in columns else "CAST(NULL AS DOUBLE)"
    risk_level = 'c."risk_level"' if "risk_level" in columns else "CAST(NULL AS VARCHAR)"
    price = 'try_cast(c."price" AS DOUBLE)' if "price" in columns else "CAST(NULL AS DOUBLE)"
    atr20 = 'try_cast(c."atr20" AS DOUBLE)' if "atr20" in columns else "CAST(NULL AS DOUBLE)"
    con.execute(f"""
        CREATE TEMP VIEW setup_hits AS
        WITH raw AS (
            SELECT c.ticker,
                   {as_of} AS as_of,
                   CAST(j.key AS VARCHAR) AS setup_id,
                   try_cast(json_extract(j.value, '$.triggered') AS BOOLEAN) AS triggered,
                   json_extract_string(j.value, '$.actionability') AS actionability,
                   json_extract_string(j.value, '$.sub_state') AS sub_state,
                   try_cast(json_extract(j.value, '$.score') AS DOUBLE) AS setup_score,
                   json_extract(j.value, '$.failed_conditions') AS failed_conditions,
                   json_extract(j.value, '$.raw_features') AS raw_features,
                   try_cast(json_extract(j.value, '$.trigger_level') AS DOUBLE) AS trigger_level,
                   try_cast(json_extract(j.value, '$.invalidation_level') AS DOUBLE) AS invalidation_level,
                   {rs_rating} AS rs_rating,
                   {risk_level} AS risk_level,
                   {price} AS price,
                   {atr20} AS atr20
            FROM cand c, json_each(CAST(c.setups AS JSON)) AS j
        ), assessed AS (
            SELECT *,
                   CASE
                       WHEN price > 0 AND trigger_level > 0
                       THEN CASE WHEN price < trigger_level THEN trigger_level ELSE price END
                   END AS entry_reference_level,
                   CASE
                       WHEN price IS NULL OR price <= 0
                         OR atr20 IS NULL OR atr20 <= 0
                         OR trigger_level IS NULL OR trigger_level <= 0
                         OR invalidation_level IS NULL OR invalidation_level <= 0
                         OR invalidation_level >= price
                       THEN 'insufficient_data'
                       WHEN (CASE WHEN price < trigger_level THEN trigger_level ELSE price END
                             - invalidation_level)
                            / (CASE WHEN price < trigger_level THEN trigger_level ELSE price END)
                            * 100 > {MAX_ENTRY_RISK_PCT}
                       THEN 'not_tradeable'
                       WHEN price < trigger_level THEN 'trigger_pending'
                       WHEN (price - trigger_level) / atr20 <= {MAX_FRESH_EXTENSION_ATR}
                       THEN 'entry_ready'
                       ELSE 'wait_for_retest'
                   END AS trade_status,
                   CASE
                       WHEN price IS NULL OR price <= 0
                         OR trigger_level IS NULL OR trigger_level <= 0
                       THEN 'unavailable'
                       WHEN price < trigger_level THEN 'pending'
                       WHEN atr20 IS NULL OR atr20 <= 0 THEN 'unavailable'
                       WHEN (price - trigger_level) / atr20 <= {MAX_FRESH_EXTENSION_ATR}
                       THEN 'fresh'
                       ELSE 'extended'
                   END AS trigger_state
            FROM raw
        )
        SELECT ticker, as_of, setup_id, triggered, actionability, sub_state,
               setup_score, failed_conditions, raw_features, trigger_level,
               invalidation_level, rs_rating, risk_level, trade_status,
               trigger_state,
               CASE
                   WHEN price > 0 AND trigger_level > 0
                     AND entry_reference_level > 0
                     AND invalidation_level > 0 AND invalidation_level < price
                   THEN round((entry_reference_level - invalidation_level)
                              / entry_reference_level * 100, 2)
               END AS entry_risk_pct,
               CASE WHEN invalidation_level > 0 THEN invalidation_level END
                   AS structural_invalidation_level,
               CASE WHEN trade_status = 'entry_ready' THEN invalidation_level END
                   AS tactical_stop_level
        FROM assessed
    """)


_FORBIDDEN = re.compile(
    r"\b(attach|detach|copy|install|load|export|import|create|insert|update|"
    r"delete|drop|alter|pragma|call|set)\b",
    re.I,
)


def check_read_only(sql: str) -> None:
    """Refuse anything that is not a plain read.

    The market store is opened read-only so writes fail anyway, but COPY and
    INSTALL reach outside the database entirely, and a report snapshot is
    evidence - nothing here should be able to rewrite it.
    """
    stripped = re.sub(r"--[^\n]*", " ", sql)
    stripped = re.sub(r"/\*.*?\*/", " ", stripped, flags=re.S).strip()
    if not re.match(r"^(select|with)\b", stripped, re.I):
        raise SystemExit("only SELECT / WITH queries are allowed")
    if _FORBIDDEN.search(stripped):
        raise SystemExit("query contains a statement that is not a plain read")


def connect(
    session: Path, *, history: bool, store: Path | None = None
) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    cjson = (session / "candidates.json").as_posix()
    # A table, not a view: `u` reads it, `hist` reads it through `bars`, and a
    # view would re-parse 39 MB of JSON at each reference (36s -> 6s).
    con.execute(
        "CREATE TEMP TABLE cand AS "
        f"SELECT * FROM read_json_auto('{cjson}', maximum_object_size={MAX_JSON})"
    )
    _enrich_trade_plan(con)
    _setup_hits_view(con, session)
    if not history:
        con.execute("CREATE OR REPLACE TEMP VIEW u AS SELECT * FROM cand")
        return con

    store = store or STORE
    if not store.is_file():
        raise SystemExit(f"market store not found: {store}")
    try:
        con.execute(f"ATTACH '{store.as_posix()}' AS mkt (READ_ONLY)")
    except duckdb.Error as e:
        raise SystemExit(
            f"cannot open the market store read-only ({e}).\n"
            "A scan or refresh is probably holding the write lock - wait for it "
            "to finish rather than forcing anything."
        ) from None

    as_of = session_as_of(session)
    since = as_of - timedelta(days=LOOKBACK_DAYS)
    con.execute(f"""
        CREATE OR REPLACE TEMP VIEW bars AS
        WITH win AS (
            SELECT o.ticker, o.date, o.open, o.high, o.low, o.close, o.volume,
                   avg(o.volume) OVER (PARTITION BY o.ticker ORDER BY o.date
                                       ROWS BETWEEN 50 PRECEDING AND 1 PRECEDING) AS av50,
                   avg(o.close)  OVER (PARTITION BY o.ticker ORDER BY o.date
                                       ROWS 199 PRECEDING) AS sma200d,
                   row_number()  OVER (PARTITION BY o.ticker ORDER BY o.date DESC) AS bars_ago
            FROM mkt.ohlcv_daily o
            WHERE o.date BETWEEN DATE '{since}' AND DATE '{as_of}'
              AND o.ticker IN (SELECT ticker FROM cand)
        )
        SELECT ticker, date, open, high, low, close, volume, bars_ago, sma200d,
               CASE WHEN av50 > 0 THEN volume / av50 END AS rvol
        FROM win
    """)
    # Also materialised: every persona leg that needs history hits this, and the
    # window functions underneath it are the expensive part.
    # `adr_now` / `adr_prior` / `adr_ratio` mirror the windows `_has_short_pin`
    # uses in `data/corporate_actions.py` (20 bars against bars 61-150). The
    # detector computes the same ratio and throws it away - the report keeps
    # only `adr_pct`, with nothing to compare it to - so a name flagged "price
    # pinned like a deal" cannot be checked from the snapshot. It can from here.
    con.execute("""
        CREATE TEMP TABLE hist AS
        SELECT ticker,
               min(CASE WHEN bars_ago <= 252 THEN low  END) AS low_52w,
               max(CASE WHEN bars_ago <= 252 THEN high END) AS high_52w,
               max(CASE WHEN bars_ago = 1  THEN sma200d END) AS sma200_now,
               max(CASE WHEN bars_ago = 21 THEN sma200d END) AS sma200_1mo,
               max(CASE WHEN bars_ago = 1  THEN rvol END)    AS rvol_last1,
               avg(CASE WHEN bars_ago <= 5 THEN rvol END)    AS rvol_last5,
               max(CASE WHEN bars_ago BETWEEN 6 AND 60 THEN rvol END) AS peak_rvol_prior,
               avg(CASE WHEN bars_ago <= 20
                        THEN (high - low) / nullif(close, 0) * 100 END)  AS adr_now,
               avg(CASE WHEN bars_ago BETWEEN 61 AND 150
                        THEN (high - low) / nullif(close, 0) * 100 END)  AS adr_prior,
               min(CASE WHEN bars_ago <= 20 THEN volume END) AS min_volume_20
        FROM bars WHERE bars_ago <= 252
        GROUP BY ticker
    """)
    con.execute("""
        CREATE OR REPLACE TEMP VIEW u AS
        SELECT c.*, h.low_52w, h.high_52w, h.sma200_now, h.sma200_1mo,
               h.rvol_last1, h.rvol_last5, h.peak_rvol_prior,
               -- min_volume_20 is the halt guard: INHD once reported a 20-bar
               -- range of 0.00 against 17.18 prior, the cleanest ratio possible
               -- and no evidence at all. A zero-volume day disqualifies.
               h.adr_now, h.adr_prior, h.min_volume_20,
               (h.sma200_now IS NOT NULL AND h.sma200_1mo IS NOT NULL
                AND h.sma200_now > h.sma200_1mo)               AS sma200_rising_1mo,
               CASE WHEN h.low_52w > 0
                    THEN (c.price / h.low_52w - 1) * 100 END   AS pct_above_52w_low,
               CASE WHEN h.adr_prior > 0
                    THEN h.adr_now / h.adr_prior END           AS adr_ratio
        FROM cand c LEFT JOIN hist h USING (ticker)
    """)
    return con


def available_columns(con: duckdb.DuckDBPyConnection, view: str) -> set[str]:
    return {r[0] for r in con.execute(f"DESCRIBE {view}").fetchall()}


def render(rows: list[tuple], headers: list[str], limit: int) -> str:
    shown = rows[:limit]
    cells = [[fmt(v) for v in r] for r in shown]
    widths = [
        max(len(h), *(len(c[i]) for c in cells)) if cells else len(h)
        for i, h in enumerate(headers)
    ]
    out = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))]
    out.append("  ".join("-" * w for w in widths))
    out += ["  ".join(c[i].ljust(widths[i]) for i in range(len(headers))) for c in cells]
    if len(rows) > limit:
        out.append(f"... {len(rows) - limit} more (use --limit)")
    return "\n".join(out)


def fmt(v: object) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.0f}" if abs(v) >= 10000 else f"{v:.2f}"
    return str(v)


def flag_note(rows: list[tuple], headers: list[str]) -> str:
    """Say so when a result contains names the scan has flagged.

    A takeover pin *raises* a setup score - a stock frozen at the deal price
    has near-zero ADR and sits on its 52-week high, which every tightness
    measure reads as a flawless base - so flagged names cluster at the top of
    precisely these screens rather than the bottom. They are shown rather than
    dropped, because an exclusion nobody can see is one nobody can check.
    """
    if "risk_level" not in headers:
        return ""
    col = headers.index("risk_level")
    flagged = sum(1 for r in rows if r[col] not in (None, "none"))
    if not flagged:
        return ""
    return (
        f"  {flagged} of these carry a risk verdict (see risk_level). A takeover"
        " pin raises a setup score, so they rank high here on purpose - check"
        " them, do not assume them."
    )


def risk_verdict(rows: list[tuple], headers: list[str]) -> dict[str, object]:
    """Return an explicit risk summary, including when a raw query omitted it."""
    if "risk_level" not in headers:
        return {"status": "not_selected"}
    index = headers.index("risk_level")
    counts: dict[str, int] = {}
    for row in rows:
        label = str(row[index] or "unknown")
        counts[label] = counts.get(label, 0) + 1
    return {"status": "included", "counts": counts}


def _json_value(value: object) -> object:
    if isinstance(value, str) and value[:1] in ("{", "["):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def run_screen_spec(
    con: duckdb.DuckDBPyConnection,
    session: Path,
    spec: ScreenSpec,
) -> tuple[dict[str, object], list[tuple], list[str]]:
    """Execute a typed setup screen and attach the evidence users need."""
    sql = compile_screen(spec)
    check_read_only(sql)
    cur = con.execute(sql)
    headers = [description[0] for description in cur.description]
    rows = cur.fetchall()
    payload = {
        "session": session.name,
        "as_of": str(session_as_of(session)),
        "filters": spec.to_dict(),
        "matched": len(rows),
        "risk_verdict": risk_verdict(rows, headers),
        "evidence_status": spec.evidence_status,
        "rows": [
            {key: _json_value(value) for key, value in zip(headers, row, strict=True)}
            for row in rows
        ],
    }
    return payload, rows, headers


def print_query_header(
    *,
    session: Path,
    as_of: date,
    filters: object,
    matched: int,
    verdict: dict[str, object],
    evidence_status: str,
) -> None:
    print(f"session {session.name}   as-of {as_of}")
    print(f"filters {json.dumps(filters, default=str, sort_keys=True)}")
    print(f"{matched} names   risk verdict {json.dumps(verdict, sort_keys=True)}")
    print(f"evidence status: {evidence_status}")


def cmd_list() -> None:
    print(f"{len(PERSONAS)} personas. Each is a transcription of published rules,")
    print("not a measured edge - none of them has been tested on held-out data.\n")
    for p in PERSONAS:
        flags = " [needs bar history]" if p.needs_history else ""
        print(f"  {p.id}{flags}")
        print(f"      {p.name}")
        print(f"      source: {p.source}")
        for label, items in (
            ("stricter than the browser screen", p.stricter_than_ui),
            ("looser than the browser screen", p.looser_than_ui),
            ("cannot be checked with this data", p.omitted),
        ):
            for item in items:
                print(f"      {label}: {item}")
        print()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--screen", help="persona id (see --list)")
    ap.add_argument("--screen-spec", help="allowlisted setup ScreenSpec JSON")
    ap.add_argument("--ask", help="small natural-language setup vocabulary; compiles to ScreenSpec")
    ap.add_argument("--sql", help="ad-hoc SELECT over cand / u / bars / hist")
    ap.add_argument("--list", action="store_true", help="show every persona")
    ap.add_argument("--date", help="session under reports/ (default: most recent)")
    ap.add_argument("--history", action="store_true", help="expose bars/hist views")
    ap.add_argument("--limit", type=int, default=40, help="rows to print (default 40)")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    args = ap.parse_args()

    if args.list:
        cmd_list()
        return 0
    modes = [args.screen, args.screen_spec, args.ask, args.sql]
    if sum(value is not None for value in modes) != 1:
        ap.error("pass exactly one of --screen, --screen-spec, --ask or --sql")

    session = resolve_session(args.date)
    if args.screen_spec or args.ask:
        try:
            spec = parse_screen_spec(args.screen_spec) if args.screen_spec else parse_natural_language(args.ask)
        except ValueError as exc:
            ap.error(str(exc))
        spec = replace(spec, limit=args.limit)
        con = connect(session, history=False)
        try:
            payload, rows, headers = run_screen_spec(con, session, spec)
        except duckdb.Error as exc:
            print(f"query failed: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(payload, default=str, indent=1))
            return 0
        print_query_header(
            session=session, as_of=session_as_of(session), filters=payload["filters"],
            matched=len(rows), verdict=risk_verdict(rows, headers),
            evidence_status=str(payload["evidence_status"]),
        )
        if rows:
            print(render(rows, headers, args.limit))
        return 0

    persona = get(args.screen) if args.screen else None
    history = args.history or bool(persona and persona.needs_history)
    con = connect(session, history=history)

    if persona:
        cols = [c for c in persona.columns if c in available_columns(con, "u")]
        order = ", ".join(persona.order_by)
        sql = (f"SELECT {', '.join(chr(34) + c + chr(34) for c in cols)} FROM u "
               f"WHERE {persona.to_sql()} ORDER BY {order}")
    else:
        check_read_only(args.sql)
        sql = args.sql

    try:
        cur = con.execute(sql)
    except duckdb.Error as e:
        print(f"query failed: {e}", file=sys.stderr)
        return 2
    headers = [d[0] for d in cur.description]
    rows = cur.fetchall()

    if args.json:
        print(json.dumps({
            "session": session.name,
            "as_of": str(session_as_of(session)),
            "persona": persona.id if persona else None,
            "filters": persona.to_sql() if persona else args.sql,
            "matched": len(rows),
            "risk_verdict": risk_verdict(rows, headers),
            "evidence_status": "persona" if persona else "ad_hoc",
            "rows": [dict(zip(headers, r, strict=True)) for r in rows[:args.limit]],
        }, default=str, indent=1))
        return 0

    print_query_header(
        session=session, as_of=session_as_of(session),
        filters=persona.to_sql() if persona else args.sql,
        matched=len(rows), verdict=risk_verdict(rows, headers),
        evidence_status="persona" if persona else "ad_hoc",
    )
    if history:
        print("(+ bar history)")
    if persona:
        print(f"{persona.name} - {persona.source}")
        for label, items in (("stricter than UI", persona.stricter_than_ui),
                             ("looser than UI", persona.looser_than_ui),
                             ("not checkable here", persona.omitted)):
            for item in items:
                print(f"  {label}: {item}")
        print("  these are published rules, not a measured edge")
    print(flag_note(rows, headers) or "")
    if rows:
        print(render(rows, headers, args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
