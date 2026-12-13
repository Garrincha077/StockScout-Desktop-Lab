/**
 * Which names a risk mode shows. Pure and React-free, like the screener filter
 * engine next door, so the hook, and the tests, and anything later that needs
 * the same answer all read one implementation.
 *
 * A run produces two files that do not overlap. `candidates.json` holds what
 * survived, some of it flagged `elevated`; `excluded.json` holds what policy
 * removed outright. On 2026-07-31 that was 2,097 candidates — 40 elevated —
 * against 17 excluded, every one of them an M&A verdict.
 *
 * Those 17 are removed **correctly**, and their scores are the reason to trust
 * the rule rather than doubt it: APGE scored 83.7 on an ADR of 0.25 %, sitting
 * 0.16 % under its 52-week high. A stock pinned at the takeover price cannot
 * move, so every tightness measure the scorer has reads it as a flawless base.
 * The high score is the symptom, not a loss — which is what `price_pin` exists
 * to catch, and did.
 *
 * They are shown anyway because an exclusion nobody can see is an exclusion
 * nobody can check. If the M&A verdict ever misfires, the only way to notice is
 * to be able to look at what it took.
 *
 * So "risky" spans both files, and the modes have to partition their union:
 * 2,057 hidden plus 57 flagged is 2,114, not 2,097. A name visible in neither
 * `hide` nor `only` is a name that has silently left the app.
 */
import type { CandidateRow } from "./types";

export type RiskMode = "hide" | "all" | "only";

/**
 * The verdict comes from the backend (`scoring/risk.py`) as `risk_level` and is
 * never re-derived here: three list views already pattern-match stage strings
 * slightly differently, and a risk rule copied into each drifts the first time
 * one is edited — silently, because the failure mode is a dangerous name
 * quietly reappearing.
 */
export function isRisky(row: Pick<CandidateRow, "risk_level">): boolean {
  return row.risk_level != null && row.risk_level !== "none";
}

export function selectByRiskMode(
  rows: CandidateRow[],
  excluded: CandidateRow[],
  mode: RiskMode,
  available: boolean
): CandidateRow[] {
  // A run promoted before `risk_level` existed: pass everything through rather
  // than filter on a field that is not there, which would read as "clean".
  if (!available) return rows;
  if (mode === "only") return [...rows.filter(isRisky), ...excluded];
  if (mode === "hide") return rows.filter((r) => !isRisky(r));
  return [...rows, ...excluded];
}
