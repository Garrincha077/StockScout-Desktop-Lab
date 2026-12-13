"""Publication policy for the isolated Desktop Lab, independent of strategy scores."""

MIN_COVERAGE_PCT = 95.0
MIN_CANDIDATE_FRESH_PCT = 95.0
MIN_CANDIDATE_FRESH_RATIO = MIN_CANDIDATE_FRESH_PCT / 100


def release_policy() -> dict:
    return {"schemaVersion": "stockscout-release-policy/v1", "minimumScanCoveragePct": MIN_COVERAGE_PCT,
            "minimumCandidateFreshPct": MIN_CANDIDATE_FRESH_PCT, "minimumCandidateChartCoveragePct": MIN_CANDIDATE_FRESH_PCT}
