from __future__ import annotations

import ipaddress
import logging
from contextlib import asynccontextmanager
from math import ceil

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import Settings
from .llm import LLMError, LLMTimeoutError, answer_with_model
from .models import AskRequest, AskResponse, Source
from .rate_limit import RateLimiter
from .search import SearchError, SearchTimeoutError, search_web

logger = logging.getLogger("ask_allen")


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

        http: httpx.AsyncClient = request.app.state.http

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

        try:
            answer = await answer_with_model(
                question,
                results,
                base_url=config.llm_base_url,
                model=config.llm_model,
                api_key=config.llm_api_key,
                reasoning_effort=config.llm_reasoning_effort,
                timeout_seconds=config.llm_timeout_seconds,
                client=http,
            )
        except LLMTimeoutError as exc:
            logger.warning("Language model timed out: %s", exc)
            raise HTTPException(
                status_code=504,
                detail=(
                    "Allen's thoughts took too long to gather. Please try "
                    "again in a moment."
                ),
            ) from exc
        except LLMError as exc:
            logger.warning("Language model failed: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=(
                    "I'm sorry, but Allen's language model is unavailable "
                    "right now. Please try again shortly."
                ),
            ) from exc

        return AskResponse(
            answer=answer,
            sources=[
                Source(title=result.title, url=result.url)
                for result in results
            ],
        )

    return app


load_dotenv()
app = create_app()
