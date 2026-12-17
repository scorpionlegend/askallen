from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlparse

SUPPORTED_SEARCH_PROVIDERS = ("brave", "serper")
DEFAULT_PERSONA = (
    "a classic butler in the style of Ask Jeeves: courteous, polished, "
    "and helpful"
)


class ConfigError(RuntimeError):
    """Raised when the server configuration is missing or invalid."""


def _value(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    raw = raw.strip()
    return raw or None


def _required(name: str) -> str:
    value = _value(name)
    if value is None:
        raise ConfigError(f"{name} must be set.")
    return value


def _integer(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = _value(name)
    if raw is None:
        return default
    try:
        number = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer.") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return number


def _decimal(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = _value(name)
    if raw is None:
        return default
    try:
        number = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return number


def _boolean(name: str, default: bool) -> bool:
    raw = _value(name)
    if raw is None:
        return default
    normalized = raw.lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false.")


def _origins() -> tuple[str, ...]:
    raw = _required("ALLOWED_ORIGINS")
    origins: list[str] = []

    for part in raw.split(","):
        candidate = part.strip().rstrip("/")
        if not candidate:
            continue
        if candidate == "*":
            raise ConfigError(
                "ALLOWED_ORIGINS must list explicit origins, not a wildcard."
            )

        parsed = urlparse(candidate)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path not in {"", "/"}
            or parsed.params
            or parsed.query
            or parsed.fragment
        ):
            raise ConfigError(
                f"ALLOWED_ORIGINS entry {candidate!r} must be an origin such as "
                "https://example.com (with no path or trailing slash)."
            )

        origins.append(f"{parsed.scheme}://{parsed.netloc}")

    if not origins:
        raise ConfigError("ALLOWED_ORIGINS must contain at least one origin.")

    return tuple(dict.fromkeys(origins))


def _default_persona(max_chars: int) -> str:
    raw = os.getenv("DEFAULT_PERSONA")
    value = (
        DEFAULT_PERSONA
        if raw is None
        else " ".join(raw.split())
    )
    if len(value) > max_chars:
        raise ConfigError(
            f"DEFAULT_PERSONA must be at most {max_chars} characters."
        )
    return value


def _base_url(name: str, raw: str) -> str:
    candidate = raw.rstrip("/")
    parsed = urlparse(candidate)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigError(
            f"{name} must be an http(s) URL such as "
            "http://localhost:11434/v1."
        )
    return candidate


def _llm_base_url() -> str:
    return _base_url(
        "LLM_BASE_URL",
        _value("LLM_BASE_URL") or "http://localhost:11434/v1",
    )


def _rewrite_base_url() -> str | None:
    raw = _value("REWRITE_BASE_URL")
    return _base_url("REWRITE_BASE_URL", raw) if raw else None


@dataclass(frozen=True, slots=True)
class Settings:
    search_provider: str
    search_api_key: str = field(repr=False)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen3.5:9b"
    llm_api_key: str | None = field(default=None, repr=False)
    llm_reasoning_effort: str | None = "none"
    rewrite_base_url: str | None = None
    rewrite_model: str | None = None
    rewrite_api_key: str | None = field(default=None, repr=False)
    rewrite_reasoning_effort: str | None = None
    rewrite_warmup: bool = True
    allowed_origins: tuple[str, ...] = ()
    max_question_chars: int = 500
    max_persona_chars: int = 200
    default_persona: str = DEFAULT_PERSONA
    max_search_results: int = 5
    rate_limit_requests: int = 10
    rate_limit_window_seconds: int = 60
    search_timeout_seconds: float = 10.0
    llm_timeout_seconds: float = 55.0
    trust_proxy_headers: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        provider = (_value("SEARCH_PROVIDER") or "brave").lower()
        if provider not in SUPPORTED_SEARCH_PROVIDERS:
            supported = ", ".join(SUPPORTED_SEARCH_PROVIDERS)
            raise ConfigError(
                f"SEARCH_PROVIDER must be one of: {supported}."
            )

        model = _value("LLM_MODEL") or "qwen3.5:9b"
        raw_reasoning_effort = os.getenv("LLM_REASONING_EFFORT")
        reasoning_effort = (
            "none"
            if raw_reasoning_effort is None
            else raw_reasoning_effort.strip() or None
        )
        max_persona_chars = _integer(
            "MAX_PERSONA_CHARS", 200, minimum=1, maximum=500
        )
        raw_rewrite_reasoning = os.getenv("REWRITE_REASONING_EFFORT")
        rewrite_reasoning_effort = (
            None
            if raw_rewrite_reasoning is None
            else raw_rewrite_reasoning.strip() or None
        )

        return cls(
            search_provider=provider,
            search_api_key=_required("SEARCH_API_KEY"),
            llm_base_url=_llm_base_url(),
            llm_model=model,
            llm_api_key=_value("LLM_API_KEY"),
            llm_reasoning_effort=reasoning_effort,
            rewrite_base_url=_rewrite_base_url(),
            rewrite_model=_value("REWRITE_MODEL"),
            rewrite_api_key=_value("REWRITE_API_KEY"),
            rewrite_reasoning_effort=rewrite_reasoning_effort,
            rewrite_warmup=_boolean("REWRITE_WARMUP", True),
            allowed_origins=_origins(),
            max_question_chars=_integer(
                "MAX_QUESTION_CHARS", 500, minimum=1, maximum=10_000
            ),
            max_persona_chars=max_persona_chars,
            default_persona=_default_persona(max_persona_chars),
            max_search_results=_integer(
                "MAX_SEARCH_RESULTS", 5, minimum=1, maximum=10
            ),
            rate_limit_requests=_integer(
                "RATE_LIMIT_REQUESTS", 10, minimum=1, maximum=100_000
            ),
            rate_limit_window_seconds=_integer(
                "RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1, maximum=86_400
            ),
            search_timeout_seconds=_decimal(
                "SEARCH_TIMEOUT_SECONDS", 10.0, minimum=1.0, maximum=120.0
            ),
            llm_timeout_seconds=_decimal(
                "LLM_TIMEOUT_SECONDS", 55.0, minimum=1.0, maximum=300.0
            ),
            trust_proxy_headers=_boolean("TRUST_PROXY_HEADERS", False),
        )
