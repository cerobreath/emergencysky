from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DEFAULT_EXPORTS = Path(os.environ.get("EXPORTS_DIR", ROOT / "var" / "exports"))

CITY_NAME = "Чернігів"
CITY_NAME_RU = "Чернигов"
CITY_LATLON = (51.49410, 31.29433)
NEAR_RING_KM = 15.0
AUDIBLE_KM = 10.0
ALMOST_KM = 25.0


class SourceKind(StrEnum):
    CHANNEL = "channel"
    GROUP = "group"
    CITY_CHAT = "city_chat"
    NEWS = "news"
    OTHER = "other"


DEFAULT_WEIGHT = {
    SourceKind.CHANNEL: 0.7,
    SourceKind.GROUP: 0.6,
    SourceKind.CITY_CHAT: 0.6,
    SourceKind.NEWS: 0.5,
    SourceKind.OTHER: 0.5,
}
CITY_CHAT_DEPENDENCY = 0.7


@dataclass(frozen=True)
class SourceProfile:
    kind: SourceKind
    weight: float

    @property
    def evidence_weight(self) -> float:
        return self.weight * (CITY_CHAT_DEPENDENCY if self.kind is SourceKind.CITY_CHAT else 1.0)


_profiles: dict[str, SourceProfile] | None = None


def configure_sources(kinds: dict[str, str], weights: dict[str, float] | None = None) -> None:
    global _profiles
    weights = weights or {}
    _profiles = {}
    for key in {*kinds, *weights}:
        kind = SourceKind(kinds.get(key, SourceKind.CHANNEL))
        _profiles[key] = SourceProfile(kind, float(weights.get(key, DEFAULT_WEIGHT[kind])))


def reload_sources() -> None:
    global _profiles
    _profiles = None
    _configured_from_env()


def _configured_from_env() -> dict[str, SourceProfile]:
    if _profiles is None:
        _load_dotenv(ROOT / ".env")
        kinds: dict[str, str] = {key: SourceKind.CHANNEL for key in _parse_sources(os.environ.get("SOURCES", ""))}
        kinds |= _parse_sources(os.environ.get("SOURCE_KINDS", ""))
        weights = {key: float(value) for key, value in _parse_sources(os.environ.get("SOURCE_WEIGHTS", "")).items()}
        configure_sources(kinds, weights)
    assert _profiles is not None
    return _profiles


def source_profile(key: str) -> SourceProfile:
    return _configured_from_env().get(key, SourceProfile(SourceKind.OTHER, DEFAULT_WEIGHT[SourceKind.OTHER]))


def sources_of_kind(kind: SourceKind) -> list[str]:
    return sorted(key for key, profile in _configured_from_env().items() if profile.kind is kind)


def is_channel(key: str | None) -> bool:
    return key is not None and source_profile(key).kind is SourceKind.CHANNEL


def is_group(key: str | None) -> bool:
    return key is not None and source_profile(key).kind is SourceKind.GROUP


def is_city_chat(key: str | None) -> bool:
    return key is not None and source_profile(key).kind is SourceKind.CITY_CHAT


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _parse_sources(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" not in part:
            continue
        key, ref = part.split("=", 1)
        key, ref = key.strip(), ref.strip()
        if key and ref:
            out[key] = ref
    return out


@dataclass
class Settings:
    tg_api_id: int | None = None
    tg_api_hash: str | None = None
    tg_session: str = "var/userbot"
    tg_session_string: str | None = None
    bot_token: str | None = None
    bot_chat_id: str | None = None
    sources: dict[str, str] = field(default_factory=dict)
    llm_provider: str = "none"
    deepseek_api_key: str | None = None
    anthropic_api_key: str | None = None
    db_path: str = "var/threatmap.sqlite3"
    alerts_enabled: bool = False
    agent_shadow: bool = False
    agent_enabled: bool = False
    agent_db_path: str = "var/agent.sqlite3"
    budget_daily_usd: float = 1.0
    budget_monthly_usd: float = 20.0
    feed_host: str = "0.0.0.0"
    feed_port: int | None = None

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> Settings:
        _load_dotenv(env_file or ROOT / ".env")
        reload_sources()
        g = os.environ.get
        api_id = g("TG_API_ID")
        feed_port = g("FEED_PORT")
        return cls(
            tg_api_id=int(api_id) if api_id else None,
            tg_api_hash=g("TG_API_HASH") or None,
            tg_session=g("TG_SESSION", "var/userbot"),
            tg_session_string=g("TG_SESSION_STRING") or None,
            bot_token=g("BOT_TOKEN") or None,
            bot_chat_id=g("BOT_CHAT_ID") or None,
            sources=_parse_sources(g("SOURCES", "")),
            llm_provider=g("LLM_PROVIDER", "none"),
            deepseek_api_key=g("DEEPSEEK_API_KEY") or None,
            anthropic_api_key=g("ANTHROPIC_API_KEY") or None,
            db_path=g("DB_PATH", "var/threatmap.sqlite3"),
            alerts_enabled=g("ALERTS_ENABLED", "0").lower() in ("1", "true", "yes"),
            agent_shadow=g("AGENT_SHADOW", "0").lower() in ("1", "true", "yes"),
            agent_enabled=g("AGENT_ENABLED", "0").lower() in ("1", "true", "yes"),
            agent_db_path=g("AGENT_DB_PATH", "var/agent.sqlite3"),
            budget_daily_usd=float(g("BUDGET_DAILY_USD", "1.0")),
            budget_monthly_usd=float(g("BUDGET_MONTHLY_USD", "20.0")),
            feed_host=g("FEED_HOST", "0.0.0.0"),
            feed_port=int(feed_port) if feed_port else None,
        )
