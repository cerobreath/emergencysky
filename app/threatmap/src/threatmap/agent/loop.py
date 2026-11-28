from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

import httpx

from ..analytics import call_cost
from ..gazetteer import Gazetteer
from ..models import RawMessage
from ..store import Store
from ..taxonomy import Taxonomy
from .persist import dump, load
from .prompt import PROMPT_VERSION, new_block, snapshot, system_prompt
from .state import Commit, MapState
from .tools import FINISH_ONLY, TOOLS, ToolError, Turn, _hhmm, dumps

log = logging.getLogger(__name__)
API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
MAX_ROUNDS, MAX_CALLS, TURN_DEADLINE_S, CALL_TIMEOUT_S = 5, 12, 20.0, 15.0
FAST_ROUNDS = 2
COMPACT_TOKENS = 50_000


@dataclass
class TurnResult:
    ok: bool
    commit: Commit | None = None
    error: str | None = None
    rounds: int = 0
    calls: int = 0
    rejected: int = 0
    cost_usd: float = 0.0
    model: str | None = None
    ms: int = 0
    summary: str | None = None
    api_failed: bool = False
    run_id: int | None = None
    fingerprint: str | None = None


@dataclass
class Agent:
    state: MapState
    store: Store
    api_key: str | None
    gaz: Gazetteer
    tax: Taxonomy
    rings: list = field(default_factory=list)
    model: str = MODEL
    memo: str = ""
    http: httpx.AsyncClient | None = None
    session: bool = True
    conv: list = field(default_factory=list)
    places: dict = field(default_factory=dict)
    pending_note: str | None = None
    compactions: int = 0

    def reset_session(self, why: str = "") -> None:
        if self.conv:
            self.compactions += 1
            log.info("agent session reset (%s), %d messages", why, len(self.conv))
        self.conv, self.pending_note = [], None

    def __post_init__(self):
        self.system = system_prompt(self.tax, self.memo)
        self.http = self.http or httpx.AsyncClient(timeout=CALL_TIMEOUT_S)

    async def _call(self, messages: list[dict], tools: list[dict], timeout: float) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "thinking": {"type": "disabled"},
                "temperature": 0, "max_tokens": 1500}
        assert self.http is not None
        r = await asyncio.wait_for(
            self.http.post(API_URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"}), timeout)
        r.raise_for_status()
        return r.json()

    async def run_turn(self, new: list[RawMessage], now: int, feed: list[RawMessage], reason: str = "нові повідомлення",
                       history: list[RawMessage] | None = None, last_alert=None, fast: bool = False,
                       edits: dict[str, str] | None = None, tick: bool = False,
                       max_rounds: int | None = None) -> TurnResult:
        t0 = time.monotonic()
        lookup = {m.key: m for m in feed + (history or []) + new}
        turn = Turn(self.state, self.gaz, self.tax, now, {m.key: m for m in new}, lookup, self.rings,
                    history=history or feed, fast=fast, tick=tick,
                    places=self.places if self.session else {})
        code_events, self.state.code_events = self.state.code_events, []
        if not self.session:
            content = snapshot(turn, feed, new, f"Причина проходу: {reason}", edits)
        elif not self.conv:
            content = snapshot(turn, feed, new, "Передача зміни: поточний стан нижче, далі повідомлення йтимуть "
                                                "одне за одним у цій розмові")
        else:
            head = [f"[{_hhmm(now)}] {reason}"]
            if self.pending_note:
                head.append(self.pending_note)
                self.pending_note = None
            if code_events:
                head.append("Зміни, зроблені кодом: " + "; ".join(code_events[-10:]))
            content = "\n".join(head) + ("\n\n" + new_block(turn, new, edits) if new else "")
        messages = [{"role": "system", "content": self.system}] + (self.conv if self.session else []) + \
                   [{"role": "user", "content": content}]
        prompt_tokens = 0
        res = TurnResult(ok=False)
        run_id = self._log_run_start(now, new, reason)
        res.run_id = run_id
        max_rounds = max_rounds or (FAST_ROUNDS if fast else MAX_ROUNDS)
        for rnd in range(1, max_rounds + 1):
            left = TURN_DEADLINE_S - (time.monotonic() - t0)
            if left <= 1:
                res.error = "deadline"
                break
            last = rnd == max_rounds > 1 or res.calls >= MAX_CALLS or left < 6
            tools = FINISH_ONLY if last else TOOLS
            try:
                j = await self._call(messages, tools, min(CALL_TIMEOUT_S, left))
            except (TimeoutError, httpx.HTTPError, json.JSONDecodeError, ValueError) as e:
                res.error = f"api: {type(e).__name__}: {str(e)[:120]}"
                res.api_failed = res.rounds == 0
                break
            res.rounds = rnd
            res.model = j.get("model")
            res.fingerprint = j.get("system_fingerprint") or res.fingerprint
            u = j.get("usage") or {}
            prompt_tokens = u.get("prompt_tokens", prompt_tokens)
            cost = call_cost(self.model, u.get("prompt_cache_miss_tokens", u.get("prompt_tokens", 0)),
                             u.get("prompt_cache_hit_tokens", 0), u.get("completion_tokens", 0)) or 0.0
            res.cost_usd += cost
            self._log_round(run_id, rnd, new, u, cost, j)
            msg = j["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
            if not calls:
                messages.append({"role": "user", "content": "Заверш прохід викликом finish (handled для кожного "
                                                            "нового повідомлення)."})
                continue
            for c in calls:
                name = c["function"]["name"]
                tc0 = time.monotonic()
                try:
                    if res.calls >= MAX_CALLS and name != "finish":
                        raise ToolError("ліміт викликів вичерпано: лише finish")
                    if last and name != "finish":
                        raise ToolError("останній раунд: лише finish")
                    args = json.loads(c["function"].get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ToolError("аргументи мають бути об'єктом")
                    out, ok = turn.run(name, args), True
                except ToolError as e:
                    out, ok = {"error": str(e)}, False
                except (TypeError, json.JSONDecodeError) as e:
                    out, ok = {"error": f"невірні аргументи: {e}"}, False
                res.calls += 1
                res.rejected += 0 if ok else 1
                self._log_call(run_id, rnd, name, c["function"].get("arguments"), out, ok, tc0)
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": dumps(out)})
            if turn.finished is not None:
                break
        if turn.finished is not None:
            snap, journaled = dump(self.state, now), len(self.state.journal)
            try:
                res.commit = self.state.apply(turn.ops, turn.msgs, now, last_alert)
                res.ok, res.summary = True, turn.finished.get("summary")
            except Exception as e:
                log.exception("agent turn %s: applying failed, state rolled back", run_id)
                load(self.state, snap)
                self.state._next_track, self.state.expl._next = snap["next_track"], snap["next_expl"]
                del self.state.journal[journaled:]
                res.error = f"apply: {type(e).__name__}: {str(e)[:120]}"
        elif not res.error:
            res.error = "no finish"
        if self.session:
            self.conv = messages[1:]
            if not res.ok:
                self.pending_note = (f"Попередній прохід не завершено ({res.error}): його записи НЕ застосовано. "
                                     "Якщо вони потрібні — зроби їх знову.")
            if prompt_tokens > COMPACT_TOKENS:
                self.reset_session(f"{prompt_tokens} tokens")
        res.ms = int((time.monotonic() - t0) * 1000)
        self._log_run_end(run_id, res, turn)
        return res

    def _log_run_start(self, now: int, new: list[RawMessage], reason: str) -> int:
        cur = self.store.db.execute(
            "INSERT INTO agent_runs (ts, wall_ts, msg_keys, reason, prompt_version) VALUES (?,?,?,?,?)",
            (now, time.time(), dumps([m.key for m in new]), reason, PROMPT_VERSION))
        assert cur.lastrowid is not None
        return cur.lastrowid

    def _log_round(self, run_id: int, rnd: int, new: list[RawMessage], u: dict, cost: float, j: dict) -> None:
        self.store.save_llm_call(
            ts=int(time.time()), task="agent", provider="deepseek", model=j.get("model") or self.model,
            prompt_version=PROMPT_VERSION, source=new[0].source if new else None,
            msg_key=new[0].key if new else None, in_uncached=u.get("prompt_cache_miss_tokens", u.get("prompt_tokens", 0)),
            in_cached=u.get("prompt_cache_hit_tokens", 0), out_tokens=u.get("completion_tokens", 0), cost_usd=cost,
            latency_ms=None, ok=1, retries=0, used=1, fingerprint=j.get("system_fingerprint"))

    def _log_call(self, run_id, rnd, name, args, out, ok, t0) -> None:
        self.store.db.execute(
            "INSERT INTO agent_calls (run_id, round, name, args, result, ok, ms) VALUES (?,?,?,?,?,?,?)",
            (run_id, rnd, name, args if isinstance(args, str) else dumps(args), dumps(out)[:4000], int(ok),
             int((time.monotonic() - t0) * 1000)))

    def _log_run_end(self, run_id: int, res: TurnResult, turn: Turn) -> None:
        self.store.db.execute(
            "UPDATE agent_runs SET rounds=?, calls=?, rejected=?, ok=?, error=?, cost_usd=?, model=?, ms=?, summary=?, "
            "ops=?, fingerprint=? WHERE id=?",
            (res.rounds, res.calls, res.rejected, int(res.ok), res.error, res.cost_usd, res.model, res.ms, res.summary,
             len(turn.ops), res.fingerprint, run_id))

    async def close(self) -> None:
        assert self.http is not None
        await self.http.aclose()
