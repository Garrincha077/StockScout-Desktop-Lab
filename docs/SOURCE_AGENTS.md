# Stock Scout

End-of-day stock screener. Python/FastAPI backend (`api/main.py`, port 8765),
Next.js frontend (`web/`, port 3000), DuckDB market store. A scheduled nightly
run scans the universe and writes a session under `reports/`.

## Running Python here

Always the project venv with `PYTHONPATH` pointed at this folder's `src`:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m stock_scout.cli --help
```

**Never use `scout.exe`** - it resolves to an editable install of a sibling
folder and runs different code than the one you are editing.

## Picking names out of a finished scan

`reports/<session>/candidates.json` is ~2,100 names by 135 fields, **39 MB**.
Do not read it. Query it:

```bash
python scripts/ask_scout.py --list                      # 14 trader personas
python scripts/ask_scout.py --screen minervini_trend
python scripts/ask_scout.py --sql "SELECT ... FROM cand WHERE ..."
python scripts/ask_scout.py --history --sql "... FROM bars/hist ..."
```

Full field dictionary, the persona list, SQL recipes and the traps are in
`.claude/skills/scout-query/SKILL.md`. Read it before writing a query. The three
that matter most:

* **never `ORDER BY weinstein_stage_quality_score`** - measured, it ranks
  backwards; it is a label, not a score;
* **bar-history queries must be joined to the scanned universe**, or the answer
  is led by delisted shells with near-zero average volume;
* **personas are transcriptions of published rules, not measured edges** - never
  present one as a backtest or a recommendation.

## Evidence rules

This project keeps a strict holdout (`reports_benchmark/deep_2026`: in-sample
2016-2022, out-of-sample 2023-2025) and pre-registers a hypothesis in
`docs/prereg/` **before** running any grid. Also: join on `(ticker, date)` and
never on date alone; quote a before *and* an after number or make no performance
claim; name examples rather than only distributions.

**Ranking changes are currently frozen** until mean-R is computable - see
`docs/prereg/2026-08-01-the-objective.md`. Filters and screens are unaffected;
anything touching `headline_ranking` or `focus_blend` is not.

## Constraints

* Backtests and measurements run against a **copy** of the DuckDB via `--config`,
  never the live store while the nightly can fire. Do not run a scan and a
  backfill at once.
* Pass `--no-notify` on any test scan. Nothing goes outward without asking.
* Do not delete `DATA_Stooq/`, `data/market/*.bak`, or the `reports/` history.
* Do not commit runtime artifacts from `data/`. No new npm dependencies.
* Before writing Next.js code, read `web/node_modules/next/dist/docs/` - see
  `web/AGENTS.md`; this version has breaking changes.
* Commit locally and push to `codex/stage-analysis`. **`main` is not to be
  touched.**
