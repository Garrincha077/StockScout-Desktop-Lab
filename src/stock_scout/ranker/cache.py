"""Content-addressed cache for AI ranker results.

Keys a full ranking on a SHA-256 of (provider chain + serialized RankerInput),
so re-ranking the exact same candidates/features/date returns the cached
verdicts at zero LLM cost. Any change to the input (a feature value, a new
candidate, a different model chain) produces a different key and misses the
cache, forcing a fresh rank — so cached verdicts can never go stale silently.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from stock_scout.ranker.io_schema import RankedCandidate, RankerInput
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


class RankerCache:
    def __init__(self, cache_dir: str | Path, enabled: bool = True):
        self.enabled = enabled
        self.cache_dir = Path(cache_dir)

    def key(self, chain_label: str, ranker_input: RankerInput) -> str:
        payload = chain_label + "\n" + ranker_input.model_dump_json(exclude_none=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> tuple[list[RankedCandidate], dict] | None:
        """Return (ranked, meta) for a cache hit, else None. `meta` carries the
        diagnostics needed to rebuild a RankerCallResult (label, tokens, cost)."""
        if not self.enabled:
            return None
        p = self._path(key)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            ranked = [RankedCandidate.model_validate(r) for r in data.get("ranked", [])]
            if not ranked:
                return None
            return ranked, data.get("meta", {})
        except Exception as e:  # noqa: BLE001 — a corrupt cache file must never break ranking
            log.warning("ranker_cache.read_failed", error=repr(e))
            return None

    def put(self, key: str, ranked: list[RankedCandidate], meta: dict) -> None:
        if not self.enabled or not ranked:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            body = {"ranked": [r.model_dump(mode="json") for r in ranked], "meta": meta}
            tmp = self._path(key).with_suffix(".json.tmp")
            tmp.write_text(json.dumps(body), encoding="utf-8")
            tmp.replace(self._path(key))
        except Exception as e:  # noqa: BLE001
            log.warning("ranker_cache.write_failed", error=repr(e))
