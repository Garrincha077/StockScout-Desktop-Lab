"""Smoke tests for the free AI ranker adapters (Mistral, Groq, Ollama).

These verify the BaseRanker contract — given a mock OpenAI-compatible client
response, each adapter produces a RankerCallResult with parsed_ok=True and
zero cost. The actual HTTP layer is mocked so no API keys are required."""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from stock_scout.config.schema import AIRankerConfig
from stock_scout.ranker.base import build_ranker
from stock_scout.ranker.io_schema import RankerInput

VALID_RANKED_JSON = json.dumps(
    {
        "ranked": [
            {
                "ticker": "AAA",
                "setup_type": "Minervini",
                "overall_rank": 1,
                "score": 85.0,
                "bullish_factors": ["uptrend"],
                "warning_factors": [],
                "ideal_entry_style": "anticipation",
                "confidence_level": "high",
                "short_comment": "looks good",
            }
        ]
    }
)


def _mk_input() -> RankerInput:
    return RankerInput(
        as_of_date="2026-05-18",
        primary_provider="yfinance",
        secondary_provider=None,
        universe_size=100,
        candidates_count=0,
        candidates=[],
    )


def _mock_chat_response(text: str, in_tok: int = 1000, out_tok: int = 500):
    """Build a MagicMock that quacks like an OpenAI ChatCompletion response."""
    resp = MagicMock()
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    resp.choices = [choice]
    usage = MagicMock()
    usage.prompt_tokens = in_tok
    usage.completion_tokens = out_tok
    resp.usage = usage
    return resp


@pytest.mark.parametrize("provider", ["mistral", "groq"])
def test_free_ranker_parses_valid_json(provider):
    cfg = AIRankerConfig(
        enabled=True,
        provider=provider,
        model="test-model",
        max_retries=0,
    )
    from stock_scout.config.schema import Settings

    settings = Settings(ai_ranker=cfg)

    with patch("openai.OpenAI") as MockClient:
        client = MagicMock()
        client.chat.completions.create.return_value = _mock_chat_response(VALID_RANKED_JSON)
        MockClient.return_value = client

        ranker = build_ranker(settings)
        assert ranker is not None
        result = ranker.rank(_mk_input())

    expected_timeout = cfg.groq_timeout_seconds if provider == "groq" else cfg.mistral_timeout_seconds
    assert MockClient.call_args.kwargs["timeout"] == expected_timeout
    assert result.parsed_ok is True
    assert result.cost_usd_estimate == 0.0  # free tier
    assert len(result.ranked) == 1
    assert result.ranked[0].ticker == "AAA"
    assert result.input_tokens == 1000
    assert result.output_tokens == 500


def test_ollama_handles_unreachable_server_gracefully():
    cfg = AIRankerConfig(
        enabled=True,
        provider="ollama",
        model="llama3.1:8b",
        max_retries=0,
        ollama_base_url="http://localhost:65000/v1",  # nonexistent port
    )
    from stock_scout.config.schema import Settings

    settings = Settings(ai_ranker=cfg)
    # Should construct without raising (health check logs warning, does not throw).
    with patch("openai.OpenAI"):
        ranker = build_ranker(settings)
        assert ranker is not None


def test_mistral_handles_api_error():
    cfg = AIRankerConfig(enabled=True, provider="mistral", model="m", max_retries=0)
    from stock_scout.config.schema import Settings

    settings = Settings(ai_ranker=cfg)
    with patch("openai.OpenAI") as MockClient:
        client = MagicMock()
        client.chat.completions.create.side_effect = RuntimeError("rate limited")
        MockClient.return_value = client

        ranker = build_ranker(settings)
        result = ranker.rank(_mk_input())

    assert result.parsed_ok is False
    assert "rate limited" in (result.error or "")
    assert result.ranked == []


def test_build_ranker_rejects_unknown_provider():
    cfg = AIRankerConfig(enabled=True, provider="claude")
    cfg.provider = "bogus"  # bypass Literal at runtime
    from stock_scout.config.schema import Settings

    settings = Settings(ai_ranker=cfg)
    with pytest.raises(ValueError, match="Unknown AI provider"):
        build_ranker(settings)
