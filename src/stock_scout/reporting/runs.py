from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote


RUN_ID_RE = re.compile(r"^(?P<base>\d{4}-\d{2}-\d{2})(?: \((?P<version>[1-9]\d*)\))?$")


def normalize_run_id_input(run_id: str) -> str:
    value = str(run_id).strip()
    for _ in range(3):
        decoded = unquote(value).strip()
        if decoded == value:
            break
        value = decoded
    return value


@dataclass(frozen=True)
class RunIdInfo:
    run_id: str
    base_date: str
    version: int

    @property
    def is_original(self) -> bool:
        return self.version == 0

    @property
    def display_label(self) -> str:
        year, month, day = self.base_date.split("-")
        label = f"{int(day)}.{int(month)}.{year}."
        return label if self.is_original else f"{label} ({self.version})"


def parse_run_id(run_id: str) -> RunIdInfo | None:
    match = RUN_ID_RE.fullmatch(normalize_run_id_input(run_id))
    if not match:
        return None
    base_date = match.group("base")
    try:
        datetime.strptime(base_date, "%Y-%m-%d")
    except ValueError:
        return None
    version = int(match.group("version") or "0")
    expected = base_date if version == 0 else f"{base_date} ({version})"
    return RunIdInfo(run_id=expected, base_date=base_date, version=version)


def require_run_id(run_id: str) -> RunIdInfo:
    info = parse_run_id(run_id)
    if info is None:
        raise ValueError("Invalid run id")
    return info


def run_created_at(run_dir: Path, meta: dict[str, Any] | None = None) -> str:
    meta = meta or read_run_metadata(run_dir)
    raw = meta.get("created_at") if isinstance(meta, dict) else None
    if isinstance(raw, str) and raw:
        return raw
    try:
        ts = run_dir.stat().st_mtime
    except OSError:
        ts = datetime.now(timezone.utc).timestamp()
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def read_run_metadata(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "run_metadata.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def metadata_fields_for_run(run_id: str, *, created_at: str | None = None, source_run_id: str | None = None) -> dict[str, Any]:
    info = require_run_id(run_id)
    fields: dict[str, Any] = {
        "run_id": info.run_id,
        "base_date": info.base_date,
        "version": info.version,
        "is_original": info.is_original,
        "display_label": info.display_label,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if source_run_id:
        fields["source_run_id"] = source_run_id
    return fields


def normalize_run_metadata(run_dir: Path) -> dict[str, Any]:
    info = require_run_id(run_dir.name)
    meta = read_run_metadata(run_dir)
    created_at = run_created_at(run_dir, meta)
    return {
        **meta,
        **metadata_fields_for_run(info.run_id, created_at=created_at),
    }


def list_report_runs(reports_dir: Path) -> list[dict[str, Any]]:
    if not reports_dir.exists():
        return []
    rows: list[dict[str, Any]] = []
    for path in reports_dir.iterdir():
        if not path.is_dir() or not (path / "candidates.json").exists():
            continue
        try:
            candidates = json.loads((path / "candidates.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(candidates, list) or not candidates:
            continue
        try:
            meta = normalize_run_metadata(path)
        except ValueError:
            continue
        if str(meta.get("data_status") or "").upper() == "FAILED":
            continue
        rows.append({"path": path, **meta})
    rows.sort(
        key=lambda row: (
            str(row.get("created_at") or ""),
            str(row.get("base_date") or ""),
            int(row.get("version") or 0),
        ),
        reverse=True,
    )
    return rows


def resolve_run_id(reports_dir: Path, run_id: str) -> str:
    run_id = normalize_run_id_input(run_id)
    if run_id.lower() == "latest":
        runs = list_report_runs(reports_dir)
        if not runs:
            raise ValueError("No report folders with candidates.json found")
        return str(runs[0]["run_id"])
    info = require_run_id(run_id)
    if not (reports_dir / info.run_id / "candidates.json").exists():
        raise FileNotFoundError(info.run_id)
    return info.run_id


def report_dir_for_run_id(reports_dir: Path, run_id: str) -> Path:
    info = require_run_id(run_id)
    path = (reports_dir / info.run_id).resolve()
    root = reports_dir.resolve()
    if path.parent != root:
        raise ValueError("Invalid report path")
    return path


def allocate_report_dir(reports_dir: Path, base_date: str) -> Path:
    base_info = require_run_id(base_date)
    if not base_info.is_original:
        raise ValueError("Base date must not include a version suffix")
    reports_dir.mkdir(parents=True, exist_ok=True)
    version = 0
    while True:
        run_id = base_info.base_date if version == 0 else f"{base_info.base_date} ({version})"
        path = reports_dir / run_id
        if not path.exists():
            path.mkdir(parents=True)
            return path
        version += 1
