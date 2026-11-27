from __future__ import annotations

import asyncio
import json
import pickle
from pathlib import Path

from ..analytics import call_cost
from ..models import RawMessage
from .base import LLMParser, LLMUsage, ParseContext


class RecordingLLM(LLMParser):
    def __init__(self) -> None:
        self.requests: dict[str, tuple[RawMessage, ParseContext]] = {}

    async def parse(self, msg: RawMessage, ctx: ParseContext):
        self.requests[msg.key] = (msg, ctx)
        return None, None


class CachedLLM(LLMParser):
    def __init__(self, answers: dict[str, tuple]) -> None:
        self.answers = answers

    async def parse(self, msg: RawMessage, ctx: ParseContext):
        return self.answers.get(msg.key, (None, None))


async def fetch_all(parser: LLMParser, requests: dict[str, tuple[RawMessage, ParseContext]], cache_path: Path,
                    concurrency: int = 16) -> dict[str, tuple]:
    answers = load_cache(cache_path)
    missing = [key for key in requests if key not in answers]
    gate = asyncio.Semaphore(concurrency)

    async def one(key: str) -> None:
        msg, ctx = requests[key]
        async with gate:
            answers[key] = await parser.parse(msg, ctx)

    for start in range(0, len(missing), 200):
        await asyncio.gather(*(one(key) for key in missing[start:start + 200]))
        save_cache(cache_path, answers)
        print(f"llm prefetch {min(start + 200, len(missing))}/{len(missing)}", flush=True)
    return answers


def load_cache(path: Path) -> dict[str, tuple]:
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return pickle.load(f)


def save_cache(path: Path, answers: dict[str, tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        pickle.dump(answers, f)
    tmp.replace(path)


def usage_summary(answers: dict[str, tuple]) -> dict:
    usages = [u for _, u in answers.values() if isinstance(u, LLMUsage)]
    return {
        "calls": len(answers),
        "parsed": sum(1 for r, _ in answers.values() if r is not None),
        "usd": round(sum(call_cost(u.model, u.in_uncached, u.in_cached, u.out_tokens) or 0.0 for u in usages), 4),
    }


def summary_json(answers: dict[str, tuple]) -> str:
    return json.dumps(usage_summary(answers))
