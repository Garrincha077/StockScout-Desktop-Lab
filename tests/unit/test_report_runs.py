from __future__ import annotations

import pytest

from stock_scout.reporting.runs import allocate_report_dir, parse_run_id, report_dir_for_run_id


def test_allocate_report_dir_versions_existing_dates(tmp_path):
    reports = tmp_path / "reports"
    first = allocate_report_dir(reports, "2026-05-29")
    (first / "candidates.json").write_text("[]", encoding="utf-8")
    second = allocate_report_dir(reports, "2026-05-29")
    third = allocate_report_dir(reports, "2026-05-29")

    assert first.name == "2026-05-29"
    assert second.name == "2026-05-29 (1)"
    assert third.name == "2026-05-29 (2)"


def test_parse_run_id_and_safe_report_path(tmp_path):
    info = parse_run_id("2026-05-29 (3)")
    assert info is not None
    assert info.base_date == "2026-05-29"
    assert info.version == 3
    assert info.display_label == "29.5.2026. (3)"

    encoded = parse_run_id("2026-05-29%20%281%29")
    assert encoded is not None
    assert encoded.run_id == "2026-05-29 (1)"

    double_encoded = parse_run_id("2026-05-29%2520%25281%2529")
    assert double_encoded is not None
    assert double_encoded.run_id == "2026-05-29 (1)"

    assert parse_run_id("../2026-05-29") is None
    with pytest.raises(ValueError):
        report_dir_for_run_id(tmp_path, "../bad")
