from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from math import ceil

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .config import Settings
from .llm import (
    LLMError,
    LLMTimeoutError,
    answer_with_model,
    warm_rewrite_model,
)
from .models import AskRequest, AskResponse, Source
from .rate_limit import RateLimiter
from .search import SearchError, SearchTimeoutError, search_web

logger = logging.getLogger("ask_allen")

_LLM_TIMEOUT_DETAIL = (
    "Allen's thoughts took too long to gather. Please try again in a moment."
)
_LLM_UNAVAILABLE_DETAIL = (
    "I'm sorry, but Allen's language model is unavailable right now. "
    "Please try again shortly."
)

# Reverse proxies can close an idle upstream before a slow CPU model answers.
# After this short grace period, stream harmless JSON whitespace as keepalives
# until the final answer object is ready. The complete body is still valid JSON.
_STREAM_START_DELAY_SECONDS = 2.0
_STREAM_KEEPALIVE_SECONDS = 5.0


def _client_ip(request: Request, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        for candidate in forwarded.split(","):
            valid = _valid_ip(candidate.strip())
            if valid:
                return valid

        real_ip = _valid_ip(request.headers.get("x-real-ip", "").strip())
        if real_ip:
            return real_ip

    return request.client.host if request.client else "unknown"


def _valid_ip(value: str) -> str | None:
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


async def _stream_model_answer(
    task: asyncio.Task[str], sources: list[Source]
) -> AsyncIterator[bytes]:
    try:
        yield b" "

        while True:
            done, _ = await asyncio.wait(
                {task}, timeout=_STREAM_KEEPALIVE_SECONDS
            )
            if task in done:
                break
            yield b" "

        try:
            answer = task.result()
        except LLMTimeoutError as exc:
            logger.warning("Language model timed out: %s", exc)
            yield json.dumps({"detail": _LLM_TIMEOUT_DETAIL}).encode()
            return
        except LLMError as exc:
            logger.warning("Language model failed: %s", exc)
            yield json.dumps({"detail": _LLM_UNAVAILABLE_DETAIL}).encode()
            return

        response = AskResponse(answer=answer, sources=sources)
        yield response.model_dump_json().encode()
    finally:
        if not task.done():
            task.cancel()


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings.from_env()
    limiter = RateLimiter(
        config.rate_limit_requests, config.rate_limit_window_seconds
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(follow_redirects=False) as client:
            app.state.http = client
            yield

    app = FastAPI(
        title="Ask Allen API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = config
    app.state.rate_limiter = limiter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.allowed_origins),
        allow_methods=["POST"],
        allow_headers=["Accept", "Content-Type"],
        max_age=86_400,
    )

    @app.post("/ask", response_model=AskResponse)
    async def ask(body: AskRequest, request: Request) -> AskResponse:
        client_ip = _client_ip(request, config.trust_proxy_headers)
        retry_after = await limiter.hit(client_ip)
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail=(
                    "One moment, please. You are asking a little too quickly. "
                    "Try again shortly."
                ),
                headers={
                    "Retry-After": str(max(1, ceil(retry_after))),
                },
            )

        question = body.question.strip()
        if not question:
            raise HTTPException(
                status_code=422, detail="Please ask a question."
            )
        if len(question) > config.max_question_chars:
            raise HTTPException(
                status_code=413,
                detail=(
                    "That question is too long. Please keep it under "
                    f"{config.max_question_chars} characters."
                ),
            )

        persona = " ".join((body.persona or "").split())
        if len(persona) > config.max_persona_chars:
            raise HTTPException(
                status_code=413,
                detail=(
                    "That persona is too long. Please keep it under "
                    f"{config.max_persona_chars} characters."
                ),
            )
        if not persona:
            persona = config.default_persona

        http: httpx.AsyncClient = request.app.state.http

        if (
            config.rewrite_warmup
            and config.rewrite_base_url
            and config.rewrite_base_url != config.llm_base_url
        ):
            existing_warmup = getattr(
                request.app.state, "rewrite_warmup_task", None
            )
            if existing_warmup is None or existing_warmup.done():
                warmup_task = asyncio.create_task(
                    warm_rewrite_model(
                        base_url=config.rewrite_base_url,
                        model=config.rewrite_model or config.llm_model,
                        api_key=config.rewrite_api_key,
                        timeout_seconds=config.llm_timeout_seconds,
                        client=http,
                    )
                )
                request.app.state.rewrite_warmup_task = warmup_task
                warmup_task.add_done_callback(
                    lambda task: (
                        task.exception() if not task.cancelled() else None
                    )
                )

        try:
            results = await search_web(
                question,
                provider=config.search_provider,
                api_key=config.search_api_key,
                limit=config.max_search_results,
                timeout_seconds=config.search_timeout_seconds,
                client=http,
            )
        except SearchTimeoutError as exc:
            logger.warning("Web search timed out: %s", exc)
            raise HTTPException(
                status_code=504,
                detail=(
                    "The web search took too long. Please try a narrower "
                    "question or try again."
                ),
            ) from exc
        except SearchError as exc:
            logger.warning("Web search failed: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=(
                    "I'm sorry, but I couldn't search the web just now. "
                    "Please try again in a moment."
                ),
            ) from exc

        if not results:
            return AskResponse(
                answer=(
                    "I'm sorry, but I couldn't find any useful sources for "
                    "that question. Would you like to try rephrasing it or "
                    "asking something more specific?"
                ),
                sources=[],
            )

        sources = [
            Source(title=result.title, url=result.url) for result in results
        ]
        model_task = asyncio.create_task(
            answer_with_model(
                question,
                results,
                base_url=config.llm_base_url,
                model=config.llm_model,
                api_key=config.llm_api_key,
                reasoning_effort=config.llm_reasoning_effort,
                persona=persona or None,
                rewrite_base_url=config.rewrite_base_url,
                rewrite_model=config.rewrite_model,
                rewrite_api_key=config.rewrite_api_key,
                rewrite_reasoning_effort=config.rewrite_reasoning_effort,
                timeout_seconds=config.llm_timeout_seconds,
                client=http,
            )
        )

        try:
            done, _ = await asyncio.wait(
                {model_task}, timeout=_STREAM_START_DELAY_SECONDS
            )
        except asyncio.CancelledError:
            model_task.cancel()
            raise

        if model_task in done:
            try:
                answer = model_task.result()
            except LLMTimeoutError as exc:
                logger.warning("Language model timed out: %s", exc)
                raise HTTPException(
                    status_code=504, detail=_LLM_TIMEOUT_DETAIL
                ) from exc
            except LLMError as exc:
                logger.warning("Language model failed: %s", exc)
                raise HTTPException(
                    status_code=502, detail=_LLM_UNAVAILABLE_DETAIL
                ) from exc

            return AskResponse(answer=answer, sources=sources)

        return StreamingResponse(
            _stream_model_answer(model_task, sources),
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    return app


load_dotenv()
app = create_app()
