from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_chunk_protocol_is_idempotent_and_atomically_activates() -> None:
    migration = (ROOT / "supabase/migrations/20260808120000_add_full_scan_chunked_index.sql").read_text(
        encoding="utf-8"
    )

    assert "primary key (upload_id, source, ticker)" in migration
    assert "on conflict (upload_id, source, ticker) do update" in migration
    assert "v_count <> v_upload.expected_count" in migration
    assert "v_hash <> v_upload.expected_records_hash" in migration
    assert "delete from stockscout_private.full_scan_snapshots" in migration
    assert "created_at < now() - interval '24 hours'" in migration


def test_github_workflow_uses_bounded_chunks_and_finalize() -> None:
    workflow = (ROOT / ".github/workflows/publish-stockscout-review.yml").read_text(encoding="utf-8")
    edge = (ROOT / "supabase/functions/stockscout-review-sync/index.ts").read_text(encoding="utf-8")

    assert "chunk_size = 100" in workflow
    assert '"operation": "begin"' in workflow
    assert '"operation": "chunk"' in workflow
    assert '"operation": "finalize"' in workflow
    assert "records.length > 100" in edge
    assert 'operation === "finalize"' in edge
