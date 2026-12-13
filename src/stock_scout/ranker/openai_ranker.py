from __future__ import annotations

from stock_scout.config.loader import load_env
from stock_scout.ranker.base import BaseRanker, RankerCallResult, parse_response
from stock_scout.ranker.io_schema import RankerInput
from stock_scout.ranker.prompts import STRICTER_RETRY_INSTRUCTION, SYSTEM_PROMPT, build_user_message
from stock_scout.utils.logging import get_logger

log = get_logger(__name__)

# USD per 1M tokens (input, output) — informational estimates only
_PRICING = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


def _estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = _PRICING.get(model, (1.0, 4.0))
    return (input_tokens / 1_000_000) * pin + (output_tokens / 1_000_000) * pout


class OpenAIRanker(BaseRanker):
    name = "openai"

    def __init__(self, cfg):
        super().__init__(cfg)
        env = load_env()
        if not env.OPENAI_API_KEY:
            log.warning("openai.no_api_key")
        from openai import OpenAI

        self._client = OpenAI(api_key=env.OPENAI_API_KEY)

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
            log.error("openai.api_call_failed", error=str(e))
            return RankerCallResult(
                ranked=[],
                raw_response="",
                parsed_ok=False,
                error=str(e),
                model_used=self.cfg.model,
            )

        ranked, err = parse_response(raw)
        if ranked is None and self.cfg.max_retries > 0:
            log.warning("openai.parse_failed_retrying", error=err)
            retry_user = user + "\n\n" + STRICTER_RETRY_INSTRUCTION
            try:
                raw2, in2, out2 = self._call(retry_user)
                in_tok += in2
                out_tok += out2
                ranked, err = parse_response(raw2)
                raw = raw + "\n\n---retry---\n\n" + raw2
            except Exception as e:
                err = str(e)

        cost = _estimate_cost(self.cfg.model, in_tok, out_tok)
        return RankerCallResult(
            ranked=ranked or [],
            raw_response=raw,
            parsed_ok=ranked is not None,
            error=err if ranked is None else None,
            cost_usd_estimate=round(cost, 4),
            input_tokens=in_tok,
            output_tokens=out_tok,
            model_used=self.cfg.model,
        )
