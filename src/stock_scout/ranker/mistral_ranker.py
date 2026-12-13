"""Mistral AI ranker (free tier, no credit card required).

Uses the OpenAI-compatible REST endpoint at api.mistral.ai/v1. Get a free key
at https://console.mistral.ai/. Default model `mistral-small-latest` has a 32K
context window — enough for our ~2.1K system prompt + 60 candidate input.
"""
from __future__ import annotations

from stock_scout.config.loader import load_env
from stock_scout.ranker.base import BaseRanker, RankerCallResult, parse_response
from stock_scout.ranker.io_schema import RankerInput
from stock_scout.ranker.prompts import STRICTER_RETRY_INSTRUCTION, SYSTEM_PROMPT, build_user_message
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)


class MistralRanker(BaseRanker):
    name = "mistral"
    _BASE_URL = "https://api.mistral.ai/v1"

    def __init__(self, cfg):
        super().__init__(cfg)
        env = load_env()
        if not env.MISTRAL_API_KEY:
            log.warning("mistral.no_api_key")
        from openai import OpenAI

        self._client = OpenAI(
            api_key=env.MISTRAL_API_KEY or "missing",
            base_url=self._BASE_URL,
            timeout=self.cfg.mistral_timeout_seconds,
        )

    def _call(self, user_message: str) -> tuple[str, int, int]:
        resp = self._client.chat.completions.create(
            model=self.cfg.model,
            temperature=self.cfg.temperature,
            max_tokens=self.cfg.max_output_tokens,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
        )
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
            log.error("mistral.api_call_failed", error=str(e))
            return RankerCallResult(
                ranked=[],
                raw_response="",
                parsed_ok=False,
                error=str(e),
                model_used=self.cfg.model,
            )

        ranked, err = parse_response(raw)
        if ranked is None and self.cfg.max_retries > 0:
            log.warning("mistral.parse_failed_retrying", error=err)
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
            cost_usd_estimate=0.0,  # Mistral free tier
            input_tokens=in_tok,
            output_tokens=out_tok,
            model_used=self.cfg.model,
        )
