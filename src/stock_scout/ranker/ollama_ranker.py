"""Ollama local ranker (runs on user's machine, no API key, no cost).

Requires the user to have Ollama installed (https://ollama.com/) and the
chosen model pulled (e.g. `ollama pull llama3.1:8b`). Ollama exposes an
OpenAI-compatible HTTP server at http://localhost:11434/v1 once `ollama serve`
is running (or once any `ollama run` command is executed)."""
from __future__ import annotations

import httpx

from stock_scout.ranker.base import BaseRanker, RankerCallResult, parse_response
from stock_scout.ranker.io_schema import RankerInput
from stock_scout.ranker.prompts import STRICTER_RETRY_INSTRUCTION, SYSTEM_PROMPT, build_user_message
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


class OllamaRanker(BaseRanker):
    name = "ollama"

    def __init__(self, cfg):
        super().__init__(cfg)
        from openai import OpenAI

        base_url = getattr(cfg, "ollama_base_url", None) or "http://localhost:11434/v1"
        self._base_url = base_url
        # Ollama's OpenAI-compat layer expects a non-empty api_key string but
        # ignores its value.
        self._client = OpenAI(api_key="ollama", base_url=base_url)
        self._health_logged = False
        self._check_health()

    def _check_health(self) -> None:
        """Probe the Ollama server and log a clear warning if it's not up."""
        try:
            root = self._base_url.rsplit("/v1", 1)[0]
            r = httpx.get(f"{root}/api/tags", timeout=2.0)
            if r.status_code != 200:
                log.warning("ollama.health_unexpected_status", status=r.status_code)
                return
            tags = r.json()
            available = [m.get("name") for m in tags.get("models", [])]
            if self.cfg.model not in available:
                log.warning(
                    "ollama.model_not_pulled",
                    model=self.cfg.model,
                    available=available,
                    hint=f"run: ollama pull {self.cfg.model}",
                )
        except Exception as e:
            log.warning(
                "ollama.unreachable",
                base_url=self._base_url,
                error=str(e),
                hint="start Ollama: `ollama serve` (or run any model once)",
            )

    def _call(self, user_message: str) -> tuple[str, int, int]:
        # Ollama's response_format support varies by model — keep it loose.
        kwargs: dict = {
            "model": self.cfg.model,
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_output_tokens,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
        }
        # Hint JSON-only output (most chat models follow it).
        kwargs["response_format"] = {"type": "json_object"}
        resp = self._client.chat.completions.create(**kwargs)
        text = resp.choices[0].message.content or ""
        in_tok = resp.usage.prompt_tokens if resp.usage else 0
        out_tok = resp.usage.completion_tokens if resp.usage else 0
        return text, in_tok, out_tok

    def rank(self, ranker_input: RankerInput) -> RankerCallResult:
        body = ranker_input.model_dump_json(exclude_none=True)
        user = build_user_message(body)

        try:
            raw, in_tok, out_tok = self._call(user)
        except Exception as e:
            log.error("ollama.api_call_failed", error=str(e))
            return RankerCallResult(
                ranked=[],
                raw_response="",
                parsed_ok=False,
                error=str(e),
                model_used=self.cfg.model,
            )

        ranked, err = parse_response(raw)
        if ranked is None and self.cfg.max_retries > 0:
            log.warning("ollama.parse_failed_retrying", error=err)
            retry_user = user + "\n\n" + STRICTER_RETRY_INSTRUCTION
            try:
                raw2, in2, out2 = self._call(retry_user)
                in_tok += in2
                out_tok += out2
                ranked, err = parse_response(raw2)
                raw = raw + "\n\n---retry---\n\n" + raw2
            except Exception as e:
                err = str(e)

        return RankerCallResult(
            ranked=ranked or [],
            raw_response=raw,
            parsed_ok=ranked is not None,
            error=err if ranked is None else None,
            cost_usd_estimate=0.0,  # local
            input_tokens=in_tok,
            output_tokens=out_tok,
            model_used=self.cfg.model,
        )
