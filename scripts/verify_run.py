"""Faza O.4 — post-run correctness audit. Read-only.

Usage:  python scripts/verify_run.py [YYYY-MM-DD]
Defaults to the latest report dir. Re-runs the Faza-L consistency checks plus
GLB / RS-gate / stage sanity on the fresh full-universe run.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

REPORTS = Path("reports")

WEIGHTS = {
    "liquidity": 0.10,
    "trend": 0.25,
    "relative_strength": 0.20,
    "setup_quality": 0.25,
    "tightness": 0.10,
    "volume_confirmation": 0.10,
}
FE_SETUPS = {
    "glb",
    "minervini",
    "tight_breakout",
    "weinstein",
    "high_rs",
    "ema_cross",
    "guppy",
    "rwb_squeeze_thrust",
    "ema_stack_launch",
    "accumulation_base",
    "long_base_launch",
    "crash_base_stage1",
}
FE_BUCKETS = {"actionable_now", "near_actionable", "forming", "watch"}


def _latest() -> str:
    dates = sorted(
        (p.name for p in REPORTS.iterdir() if (p / "candidates.json").exists()),
        reverse=True,
    )
    return dates[0]


def main() -> int:
    date = sys.argv[1] if len(sys.argv) > 1 else _latest()
    d = json.loads((REPORTS / date / "candidates.json").read_text())
    ex_path = REPORTS / date / "excluded.json"
    ex = json.loads(ex_path.read_text()) if ex_path.exists() else []
    st = json.loads((REPORTS / date / "stages.json").read_text())
    meta = json.loads((REPORTS / date / "run_metadata.json").read_text())
    print(f"=== verify run {date} :: {len(d)} candidates / {len(st)} stages ===")

    issues: list[str] = []
    # Final score = weighted_sum * regime score_multiplier (soft ranking lean).
    regime_mult = float((meta.get("regime") or {}).get("score_multiplier", 1.0)) or 1.0

    # 1) score arithmetic + primary selection + trigger>invalidation
    # Skip the arithmetic check for names carrying a score-adjusting soft-factor
    # flag (e.g. high_adr volatility penalty, IPO) — those legitimately deviate
    # from the plain weighted-sum * regime_mult.
    PENALTY_FLAGS = ("high_adr", "ipo", "data_fallback", "extended")
    for r in d:
        flag_codes = " ".join(f.get("code", "") for f in (r.get("flags") or [])).lower()
        if any(p in flag_codes for p in PENALTY_FLAGS):
            continue
        bd = r.get("score_breakdown") or {}
        calc = sum(bd.get(k, 0) * w for k, w in WEIGHTS.items()) * regime_mult
        if abs(calc - r["score"]) > 0.2:
            issues.append(f"{r['ticker']}: score {r['score']} != recomputed {round(calc,2)}")
        setups = r.get("setups") or {}
        trig = {k: v["score"] for k, v in setups.items() if v.get("triggered")}
        ps = r.get("primary_setup")
        if trig:
            best = max(trig, key=trig.get)
            if ps != best and abs(trig[best] - trig.get(ps, -1)) > 0.01:
                issues.append(f"{r['ticker']}: primary {ps} but {best} scores higher")
        tl, il = r.get("trigger_level"), r.get("invalidation_level")
        if tl is not None and il is not None and il >= tl:
            issues.append(f"{r['ticker']}: invalidation {il} >= trigger {tl}")

    # 2) filter coverage
    ps_vals = {r["primary_setup"] for r in d if r.get("primary_setup")}
    ab_vals = {r["actionability"] for r in d}
    if ps_vals - FE_SETUPS:
        issues.append(f"primary_setup not in FE filter: {ps_vals - FE_SETUPS}")
    if ab_vals - FE_BUCKETS:
        issues.append(f"actionability not in FE buckets: {ab_vals - FE_BUCKETS}")

    # 3) RS-gate (Faza M): the minervini/high_rs SETUP itself (not the aggregate
    # bucket, which can come from a non-gated setup like tight_breakout) must be
    # demoted + flagged when rs_rating < 70.
    for r in d:
        rs = r.get("rs_rating")
        if rs is None or rs >= 70:
            continue
        for sname in ("minervini", "high_rs"):
            sv = (r.get("setups") or {}).get(sname)
            if not sv or not sv.get("triggered"):
                continue
            flagged = any("rs_rating_below" in c for c in (sv.get("failed_conditions") or []))
            if not flagged:
                issues.append(f"{r['ticker']}: {sname} triggered, rs {rs} < 70, NOT RS-gated (leak)")

    print("\n-- setup_triggered_counts:", meta.get("setup_triggered_counts"))
    print("-- actionability:", Counter(r["actionability"] for r in d))
    print("-- primary_setup:", Counter(r["primary_setup"] for r in d))
    print("-- GLB as primary:", sum(1 for r in d if r["primary_setup"] == "glb"))

    # 4) stage sanity
    print("\n-- stages:", Counter(r["stage"] for r in st))
    print("-- transitions:", sum(1 for r in st if r.get("transition")))
    vc = Counter(r.get("volume_confirms") for r in st)
    print("-- volume_confirms:", dict(vc))
    print("-- broke_resistance True:", sum(1 for r in st if r.get("broke_resistance")))

    # 5) coverage / data quality
    print("\n-- coverage_pct:", meta.get("coverage_pct"), "data_status:", meta.get("data_status"))
    print("-- universe:", meta.get("universe_pre_negcache"), "->negcache-", meta.get("negative_cache_excluded"), "->scanned", meta.get("universe_size"))
    print("-- failed_tickers:", meta.get("failed_tickers_count"))
    print("-- insufficient_weekly:", meta.get("tickers_insufficient_weekly_history"), "missing_mansfield:", meta.get("tickers_missing_mansfield_rs"))

    print(f"\n=== ISSUES: {len(issues)} ===")
    for i in issues[:50]:
        print("  -", i)
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
