# Mobile EOD reliability

The October 14, 2026 scan fetched nonempty data for every symbol, but 39 of
2,013 ranked candidate charts lacked the session bar. Publication correctly
stopped at 98.06%, below the then-current 99% gate. A delayed evening retry
started after New York midnight and incorrectly exited green without recovery.

The isolated runner now prepares the exact completed session before ranking.
It uses the existing resumable market-data updater: cached history stays in
place and only missing daily tails are requested, in groups of 20, with a
second pass of 10 for unresolved symbols. The two passes share a 20-minute
wall-clock budget, checked between batches, and stop on repeated empty provider
batches. An in-flight request/batch can exceed the remaining budget. The captured
scanner universe is preserved; invalid legacy identities are never case-folded
into a different security. Future bars cannot satisfy the requested session.

Cloud-only Stooq attempts have an eight-second request timeout and one attempt;
identical fallback/deep-history instances are shared. Strategy formulas and
ranking code remain unchanged. Actual candidate-store freshness is still
verified before enrichment and export; failures update the saved status.

The audit records `mobile_candidate_freshness.json`, bound to the session,
candidate count and SHA-256 of the exact ranked candidate file. Automatic and
explicit unpublished-report recovery require a successful matching proof and
current store bars. Repairing prices later cannot validate a rejected old
ranking. Legacy unpublished reports without proof receive a fresh scan.
Already published healthy historical reports remain readable.

An evening schedule delayed past New York midnight may finish the preceding
completed session before 11:00 New York time. The 07:15 recovery-only schedule
may publish a verified cached result even if GitHub dispatches it late; it
never starts a new scan. The NYSE calendar, public snapshot identity check,
serial workflow group, and last healthy public snapshot remain authoritative.

Diagnostics retain preparation counters, actual candidate freshness, and the
proof beside existing report metadata. No private browser state is uploaded.

## Verified first full recovery

Run [38755110213](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38755110213)
completed on October 15, 2026, publishing `2026-10-14 (1)`: all 2,012 candidates
had the actual October 14 bar (100%). Preparation/ranking took 22m 23s; the full
workflow, including enrichments, publication and caches, took 61m 01s.

Runtime source: `6ff7fb54ad6e861b61cd334f8c965f0386db436d`.
Verified production build: `8de560bfa9b24a6ab17f6ec133d36919f65abb9e`.
Snapshot: `5d5ae976-5f37-48f6-9c9f-8d6aff8ad9f6`.

Independent API/routing checks confirmed the same build and snapshot, current
CNC/CNI charts, and private API rejection without valid access. The separate
source gaps remain explicit: 61 stale ETFs, two stale and two missing Swing
symbols. They do not count as fresh. Web/build/export checks and the expanded
market-store/preparation CI passed on GitHub's Linux runner.

## Approved release policy and staged publication

The Lab now uses a 95% gate for scan coverage, candidate session freshness,
and exported candidate charts. Strategy scoring is unchanged. A non-partial,
full-universe report and completed NYSE session remain mandatory. Older rejected
ranking proofs are not made valid by later cache repairs.

The workflow pins the triggering SHA for every stage. A validated core package
is sealed with file hashes and uploaded before publication. ETFs, Swing and
private financial references then run in disposable copies, under hard process
and job deadlines. Only module-owned outputs are merged back; rankings never are.
Provider budget ledgers survive failed financial refreshes. Fundamental refresh
has one 600-ticker attempt plus a cache-only fallback; other optional processes
can retry once within their shared budget.

Each release disables automatic domain assignment, pushes the snapshot in a
separate Git worktree, checks the resulting production build on its protected
URL, and promotes that exact deployment. The public build/snapshot/session are
checked again. A failure after promotion requests rollback to the captured healthy
deployment and verifies its original identity. Failed optional enrichment keeps
the published core; failed staged builds never move the public domain.

GitHub requires VERCEL_TOKEN and VERCEL_AUTOMATION_BYPASS_SECRET. Missing credentials
fail before a deployment push; the validated checkpoint remains downloadable.
Recover it with checkpoint_run_id and checkpoint_stage (core/enriched), without
scanning or reranking. Checkpoints contain public JSON plus an encrypted private
envelope; never database files, credentials or browser state. Cache saves are
best effort and cannot undo a verified release. Snapshot Info shows the 95%
policy and the per-module completion/coverage statuses.

## Verified 95% staged release (October 15)

[Workflow 38771572601](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38771572601)
completed successfully against the already finished October 14 report, without
reranking. The workflow stayed on source
`15594ea5d0b93b3903c690ce0b3d9d54a4418a72` throughout, despite newer main commits.

The core passed protected-build checks and public verification at 16:58:30 UTC:
build `01e967af8a60a3087abb3fd1647195d096f630b0`, snapshot
`7daeeed7-ad02-40e0-8776-6703aa5dee9f`. Its public predecessor remained live while
Vercel built the staged deployment with automatic domain assignment disabled.

Enrichment passed the same gates at 17:22:42 UTC, 24m 12s after the healthy core:
build `865afbd354ab8293dc97ae1d6c1b058e2ed16e7d`, snapshot
`9bb1d9d6-2950-40d4-84ce-cd6300e1b005`, session `2026-10-14 (1)`.
Both versions declare the approved 95% policy. Actual candidate freshness was
2,012/2,012 (100%), with 9,446 charts available. Public candidate values and order
match the prior healthy build `8de560bfa9b24a6ab17f6ec133d36919f65abb9e` exactly.

ETFs remain 3,498/3,559 fresh; Swing is 5,885/5,889 fresh (two stale, two missing).
Financial references refreshed 600 names, increasing observed coverage from
3,000 to 3,600/5,889 (Growth complete 1,481; Value complete 1,106). Legacy FMP/IPO
correctly stopped at the shared daily budget. These are explicit partial module
states rather than failures of the completed core scan.

Independent checks confirmed 14 run-page routes plus Settings, API/build/snapshot
identity, SPY/Swing charts, four private API 401 responses with no-store, and three
personal-write 405 responses. A downloaded sealed core checkpoint passed its full
file inventory and source/date/coverage checks. The current scheduled-recovery
helper also confirmed the already public session satisfies the evening retry
without any artifact download or duplicate scan.

Cold-checkout checkpoint replay passed in
[recovery 38794353278](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38794353278).
The drill exposed and fixed missing work-directory initialization and redundant
promotion of the already current deployment. Recovery now verifies both protected
and public URLs, returns alreadyPublished, and retains the exact public build and
snapshot without rescanning, reranking or creating a new build. A rejected
promotion that leaves the original public identity healthy also avoids a
redundant rollback. Deployment-branch fetches now use depth 1.

Final implementation checks passed in
[CI 38794351617](https://github.com/Garrincha077/StockScout-Desktop-Lab/actions/runs/38794351617):
194 Python checks, 114 web checks, TypeScript and production build. Coverage
includes 94/95% boundaries, frozen ranking hashes, damaged checkpoint rejection,
provider deadlines, retained budgets, redirect protection, prepromotion failure,
rollback failure, duplicate publication and already-satisfied scheduled recovery.
