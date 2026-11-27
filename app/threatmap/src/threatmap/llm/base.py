from __future__ import annotations

from dataclasses import dataclass, field

from ..models import ParseResult, RawMessage


@dataclass
class ParseContext:
    window: list[RawMessage] = field(default_factory=list)
    reply_target: RawMessage | None = None
    active_tracks: list[str] = field(default_factory=list)


@dataclass
class LLMUsage:
    provider: str
    model: str
    in_uncached: int = 0
    in_cached: int = 0
    out_tokens: int = 0
    latency_ms: int = 0
    ok: bool = True
    retries: int = 0


class LLMParser:
    name = "base"

    async def parse(self, msg: RawMessage, ctx: ParseContext) -> tuple[ParseResult | None, LLMUsage | None]:
        return None, None


class NoLLM(LLMParser):
    name = "none"


def make_llm(provider: str, api_key: str | None = None, **_) -> LLMParser:
    if provider in ("", "none", None):
        return NoLLM()
    if provider == "deepseek":
        if not api_key:
            raise SystemExit("LLM_PROVIDER=deepseek needs DEEPSEEK_API_KEY")
        from .deepseek import DeepSeekParser

        return DeepSeekParser(api_key)
    raise NotImplementedError(
        f"LLM provider {provider!r} is not implemented yet: choose DeepSeek or Claude first "
        "(kb/12-llm-provider-options.md), then add llm/<provider>.py"
    )
