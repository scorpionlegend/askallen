# Ask Allen

Ask Allen is a text-only, Ask Jeeves-style question-answering site. A visitor
asks a question, the backend searches the web, and a local language model
answers from those results with numbered citations.

## What is in this repository

```text
frontend/   Static HTML, CSS and JavaScript for GitHub Pages
backend/    FastAPI service for your VPS, plus deployment examples
```

The front end has no build step and no external dependencies. The backend talks
to a configurable web-search API and an OpenAI-compatible local model endpoint
(Ollama by default). API keys stay on the server.

## Quick start

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env: set SEARCH_API_KEY and ALLOWED_ORIGINS.
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

The model defaults to `qwen3.5:9b` at `http://localhost:11434/v1`. See
[backend/README.md](backend/README.md) for model setup, environment variables,
HTTPS, and running it as a service.

### 2. Frontend

Edit `frontend/config.js` so `apiUrl` points at the backend, then serve the
folder locally:

```bash
python -m http.server 8080 --directory frontend
```

Open <http://localhost:8080>. For local development, include
`http://localhost:8080` in `ALLOWED_ORIGINS` on the backend. See
[frontend/README.md](frontend/README.md) for GitHub Pages deployment.

## API contract

`POST /ask`

```json
{ "question": "Why is the sky blue?", "persona": "a patient science teacher" }
```

`persona` is optional. It changes Allen’s tone and framing only; grounding,
citations, and the rules about insufficient or conflicting sources still apply.
When it is omitted, the backend uses `DEFAULT_PERSONA` (an Ask Jeeves-style
butler by default).

Success:

```json
{
  "answer": "The sky appears blue because ... [1]",
  "sources": [
    { "title": "Why is the sky blue?", "url": "https://example.com/article" }
  ]
}
```

Errors use FastAPI's standard shape:

```json
{ "detail": "A friendly explanation." }
```

The endpoint rate-limits by client IP, rejects overlong questions, restricts
browser access with CORS, and returns only `{ answer, sources }` to the client.

## Notes

- The rate limiter is in-memory, so limits are per process. Use one worker (the
  default) or move limits to Redis if you scale out.
- The local model must be reachable from the backend. For a same-VPS setup,
  `http://localhost:11434/v1` never leaves the machine.
- GitHub Pages is HTTPS-only in practice, so put the API behind HTTPS as well
  or the browser will block the request as mixed content.
