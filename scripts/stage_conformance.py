"""Audit the stage classifier against the mechanics Weinstein actually specifies.

Everything measured so far asked whether a stage *earns* — and stage 2 does,
out-of-sample. This asks the prior question: does the label mean what the book
says it means. A stage 2 that pays but is assigned on the wrong evidence is a
coincidence waiting to stop working.

The conditions are taken from the book, not from a summary of it:

* **Stage 2** — the 30-week MA turns up shortly *after* the breakout, so a fresh
  breakout may still have a flat MA; but a stock in a confirmed advance is above
  a rising MA, and its declines hold at or above that MA (pp. 34-35).
* **Stage 3** — the MA "loses its upward slope and starts to flatten out", and
  price then tiptoes below and above it, which stage 2 declines never did
  (pp. 36-37). **A clearly rising MA is therefore never stage 3** — this is the
  failure that used to dump market leaders into a topping bucket.
* **Stage 4** — falling MA, price below it.
* **Stage 1** — flat MA reached from a decline, price low in the multi-year
  range and still under base resistance.
* **Breakout volume** — a one-week spike of at least twice the past month's
  average, or a three-to-four week build-up of twice the average with some
  increase on the breakout week (p. 104). Weinstein is explicit that no single
  magic multiple exists; 2x is the floor he names.

Reads the cached `stage_records`, so it costs a replay rather than a scan.

    python scripts/stage_conformance.py reports_benchmark/deep_monthly/w*.json.gz
"""
from __future__ import annotations

import argparse
import io
import sys
from collections import Counter, defaultdict

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, io.UnsupportedOperation):
        pass

from stock_scout.backtest.signal_cache import read_cache

# A slope this far above zero is not "flattening out" by any reading of the book.
CLEARLY_RISING_PCT = 2.0
CLEARLY_FALLING_PCT = -2.0
BREAKOUT_VOLUME_FLOOR = 2.0


def _pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:>6.1f}%" if d else "     --"


def _check(rows: list[dict], name: str, predicate, expect_high: bool = True) -> tuple:
    ok = sum(1 for r in rows if predicate(r) is True)
    known = sum(1 for r in rows if predicate(r) is not None)
    return name, ok, known, expect_high


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+")
    ap.add_argument("--from-date", default=None)
    args = ap.parse_args()

    rows: list[dict] = []
    for p in args.cache:
        c = read_cache(p, keep_raw_features=set())
        for r in c["stage_records"]:
            if not args.from_date or str(r.get("date")) >= args.from_date:
                rows.append(r)
        del c
    if not rows:
        raise SystemExit("!! no stage records in range")

    window = (min(str(r["date"]) for r in rows), max(str(r["date"]) for r in rows))
    print(f"== {len(rows):,} classifications, {window[0]} .. {window[1]}\n")

    by_stage = defaultdict(list)
    by_sub = defaultdict(list)
    for r in rows:
        by_stage[str(r.get("stage"))].append(r)
        by_sub[str(r.get("substage"))].append(r)

    print("== how the universe is labelled ==")
    for stage in sorted(by_stage):
        print(f"   stage {stage}: {len(by_stage[stage]):>8,}  ({_pct(len(by_stage[stage]), len(rows))})")

    def slope(r):
        v = r.get("slope_pct")
        return v if isinstance(v, (int, float)) else None

    def ma(r):
        return r.get("ma_direction")

    print("\n== the condition each stage is supposed to satisfy ==")
    print(f"{'stage':<8}{'condition':<44}{'holds':>9}{'of':>10}{'':>3}")

    checks = [
        ("2", "MA rising or flat (never falling)",
         lambda r: ma(r) != "falling" if ma(r) else None),
        ("2", "price above the MA",
         lambda r: r["ext_pct"] > 0 if isinstance(r.get("ext_pct"), (int, float)) else None),
        ("3", "MA NOT clearly rising  <- the book's core rule",
         lambda r: (slope(r) <= CLEARLY_RISING_PCT) if slope(r) is not None else None),
        ("3", "reached from an advance",
         lambda r: r.get("stage_origin") == "from_advance" if r.get("stage_origin") else None),
        ("3", "high in the multi-year range (>0.5)",
         lambda r: r["range_pos"] > 0.5 if isinstance(r.get("range_pos"), (int, float)) else None),
        ("4", "MA falling or flat (never rising)",
         lambda r: ma(r) != "rising" if ma(r) else None),
        ("4", "price below the MA",
         lambda r: r["ext_pct"] < 0 if isinstance(r.get("ext_pct"), (int, float)) else None),
        ("1", "MA NOT clearly rising",
         lambda r: (slope(r) <= CLEARLY_RISING_PCT) if slope(r) is not None else None),
        ("1", "reached from a decline",
         lambda r: r.get("stage_origin") == "from_decline" if r.get("stage_origin") else None),
        ("1", "low in the multi-year range (<0.5)",
         lambda r: r["range_pos"] < 0.5 if isinstance(r.get("range_pos"), (int, float)) else None),
    ]
    for stage, label, pred in checks:
        _n, ok, known, _ = _check(by_stage.get(stage, []), label, pred)
        print(f"{stage:<8}{label:<44}{_pct(ok, known):>9}{known:>10,}")

    print("\n== stage x MA direction (the cross-tab the book constrains hardest) ==")
    print(f"{'stage':<8}{'rising':>10}{'flat':>10}{'falling':>10}{'  worst offender':<28}")
    for stage in sorted(by_stage):
        c = Counter(str(r.get("ma_direction")) for r in by_stage[stage])
        tot = sum(c.values())
        note = ""
        if stage == "3" and c["rising"]:
            note = f"  {c['rising']:,} rising = not a top"
        if stage == "4" and c["rising"]:
            note = f"  {c['rising']:,} rising = not a decline"
        if stage == "2" and c["falling"]:
            note = f"  {c['falling']:,} falling = not an advance"
        print(f"{stage:<8}{_pct(c['rising'], tot):>10}{_pct(c['flat'], tot):>10}"
              f"{_pct(c['falling'], tot):>10}{note:<28}")

    print("\n== breakout volume: the one hard number the book gives ==")
    fresh = by_sub.get("2A_fresh_breakout", [])
    have = [r["breakout_volume_ratio"] for r in fresh
            if isinstance(r.get("breakout_volume_ratio"), (int, float))]
    print(f"   2A_fresh_breakout classifications : {len(fresh):,}")
    print(f"   with a breakout_volume_ratio      : {len(have):,} ({_pct(len(have), len(fresh))})")
    if have:
        have.sort()
        n = len(have)
        passing = sum(1 for v in have if v >= BREAKOUT_VOLUME_FLOOR)
        print(f"   median ratio                      : {have[n // 2]:.2f}x")
        print(f"   meeting the book's 2x floor       : {passing:,} ({_pct(passing, n)})")
    else:
        print("   !! never populated - the volume rule is not being applied at all")

    # ---- structure -------------------------------------------------------
    # The MA is Weinstein's confirmation; the *trigger* is price clearing the
    # top of a base that has been tested repeatedly, or losing the floor of one.
    # When no such base is found the classifier falls through to MA-only logic,
    # so a stage assigned without structure rests on half the method.
    def has_structure(r) -> bool:
        return (int(r.get("support_touches") or 0) + int(r.get("resistance_touches") or 0)) > 0

    print("\n== structure: is there a tested base behind the label at all? ==")
    print(f"{'stage':<8}{'with a base':>13}{'no base':>10}{'% with':>9}")
    for stage in sorted(by_stage):
        rs = by_stage[stage]
        withs = sum(1 for r in rs if has_structure(r))
        print(f"{stage:<8}{withs:>13,}{len(rs) - withs:>10,}{_pct(withs, len(rs)):>9}")

    print("\n== stage x range state ==")
    states = ("trend", "inside_range", "breaking_out", "breaking_down")
    print(f"{'stage':<8}" + "".join(f"{s:>15}" for s in states))
    for stage in sorted(by_stage):
        c = Counter(str(r.get("stage_range_state")) for r in by_stage[stage])
        tot = sum(c.values())
        print(f"{stage:<8}" + "".join(f"{_pct(c[s], tot):>15}" for s in states))

    print("\n== the two events the method is built on ==")
    for sub, field, what in (("2A_fresh_breakout", "resistance_touches", "resistance it cleared"),
                             ("4A_fresh_breakdown", "support_touches", "support it lost")):
        rs = by_sub.get(sub, [])
        if not rs:
            continue
        touches = [int(r.get(field) or 0) for r in rs]
        none = sum(1 for t in touches if t == 0)
        print(f"\n   {sub}: {len(rs):,}")
        print(f"      with no tested {what:<24}: {none:>7,} ({_pct(none, len(rs))})")
        for k in (1, 2, 3):
            n = sum(1 for t in touches if t == k)
            print(f"      {k} touch{'es' if k > 1 else ' ':<21}: {n:>7,} ({_pct(n, len(rs))})")
        n = sum(1 for t in touches if t >= 4)
        print(f"      4+ touches{' ':<19}: {n:>7,} ({_pct(n, len(rs))})")

    print("\n== substage detail: MA slope, where the label is most at risk ==")
    print(f"{'substage':<28}{'n':>9}{'med slope':>11}{'% rising':>10}{'med range_pos':>15}")
    for sub in sorted(by_sub):
        rs = by_sub[sub]
        sl = sorted(s for s in (slope(r) for r in rs) if s is not None)
        rp = sorted(r["range_pos"] for r in rs if isinstance(r.get("range_pos"), (int, float)))
        rising = sum(1 for r in rs if ma(r) == "rising")
        print(f"{sub:<28}{len(rs):>9,}"
              f"{(sl[len(sl) // 2] if sl else 0):>+11.2f}"
              f"{_pct(rising, len(rs)):>10}"
              f"{(rp[len(rp) // 2] if rp else 0):>15.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
