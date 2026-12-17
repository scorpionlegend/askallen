# Ask Allen backend

A small FastAPI service that:

1. accepts `POST /ask` with `{ "question": "..." }`;
2. searches the web using a configurable provider;
3. prompts the local OpenAI-compatible model with only those results;
4. returns `{ "answer": "...", "sources": [{ "title": "...", "url": "..." }] }`.

## Requirements

- Python 3.11 or newer
- A web search API key (Brave Search or Serper)
- A local OpenAI-compatible model server. The default is Ollama serving
  `qwen3.5:9b` at `http://localhost:11434/v1`.

## Setup on the VPS

```bash
cd /opt/ask-allen/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

```dotenv
SEARCH_PROVIDER=brave
SEARCH_API_KEY=your-search-api-key
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen3.5:9b
ALLOWED_ORIGINS=https://YOUR_GITHUB_USERNAME.github.io
```

`ALLOWED_ORIGINS` is the browser **origin** of the front end: scheme, host, and
port if any. It never includes a path. A GitHub Pages project page at
`https://alice.github.io/ask-allen/` has the origin
`https://alice.github.io`. Multiple origins are comma-separated.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `SEARCH_PROVIDER` | `brave` | `brave` or `serper` |
| `SEARCH_API_KEY` | required | Search provider key; server-side only |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible base URL |
| `LLM_MODEL` | `qwen3.5:9b` | Model name sent to the local server |
| `LLM_API_KEY` | empty | Optional token for the local model server |
| `LLM_REASONING_EFFORT` | `none` | Thinking control for reasoning models; empty omits the field |
| `REWRITE_BASE_URL` | empty | Optional OpenAI-compatible URL for the persona rewrite; empty reuses `LLM_BASE_URL` |
| `REWRITE_MODEL` | empty | Optional rewrite model; empty reuses `LLM_MODEL` |
| `REWRITE_API_KEY` | empty | Optional token for the rewrite server |
| `REWRITE_REASONING_EFFORT` | empty | Thinking control for the rewrite model; empty omits the field |
| `REWRITE_WARMUP` | `true` | Warm the rewrite model in parallel with the main answer |
| `ALLOWED_ORIGINS` | required | Comma-separated browser origins |
| `MAX_QUESTION_CHARS` | `500` | Maximum question length |
| `MAX_PERSONA_CHARS` | `200` | Maximum custom persona length |
| `DEFAULT_PERSONA` | Ask Jeeves-style butler | Used when a request omits `persona`; empty disables it |
| `MAX_SEARCH_RESULTS` | `5` | Results collected and offered to the model |
| `RATE_LIMIT_REQUESTS` | `10` | Requests allowed per client per window |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Rate-limit window in seconds |
| `SEARCH_TIMEOUT_SECONDS` | `10` | Web search timeout |
| `LLM_TIMEOUT_SECONDS` | `55` | Model timeout |
| `TRUST_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For`/`X-Real-IP` |

The front end's default request timeout is 120 seconds, comfortably longer than
the default backend search and model timeouts combined.

## Search providers

- **Brave** (`SEARCH_PROVIDER=brave`): uses the Brave Web Search API.
- **Serper** (`SEARCH_PROVIDER=serper`): uses Serper's Google search endpoint.

The backend normalizes both to `title`, `url`, and `snippet`, rejects non-HTTP
URLs, deduplicates links, and caps the list at `MAX_SEARCH_RESULTS`.

## Local model

With Ollama installed on the same VPS:

```bash
ollama pull qwen3.5:9b
ollama serve   # if it is not already running as a service
```

Ollama exposes an OpenAI-compatible API under `/v1`, hence
`LLM_BASE_URL=http://localhost:11434/v1`. The backend appends
`/chat/completions` itself. If you use vLLM, llama.cpp, or another compatible
server, change the base URL and model name accordingly.

### Second model for persona rewrites

If the rewrite model runs on another machine, point `REWRITE_BASE_URL` at it:

```dotenv
REWRITE_BASE_URL=http://100.64.0.5:11434/v1
REWRITE_MODEL=gemma2:9b
REWRITE_API_KEY=
REWRITE_REASONING_EFFORT=
```

The two machines should be connected over a private network such as Tailscale
or WireGuard, and the model server should listen only on that private
interface. From the backend machine, verify it first:

```bash
curl -sS http://100.64.0.5:11434/v1/models
```

For Ollama on the second machine, set `OLLAMA_HOST` to the private address (or
use a firewall if binding more broadly) and restart Ollama. Keep port 11434 off
the public internet. Leave `REWRITE_REASONING_EFFORT` empty for non-thinking
models such as Gemma 2.

When the rewrite endpoint differs from the main endpoint and
`REWRITE_WARMUP=true`, the backend sends a tiny background completion to the
rewrite model as soon as a question arrives. This wakes the machine and loads
the model while the main answer is being generated, reducing cold-start delay.

## Run it

Development:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Production without a process manager:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Keep `--workers 1` unless you add a shared rate limiter; the included limiter is
in-memory and per process.

Smoke test:

```bash
curl -sS http://127.0.0.1:8000/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"What causes the northern lights?"}'
```

A healthy response contains a non-empty `answer` and a `sources` array.

## HTTPS reverse proxy

Point a DNS record (for example `api.example.com`) at the VPS, allow ports 80
and 443 through the firewall, and keep the FastAPI process bound to
`127.0.0.1:8000`.

### Caddy

Install Caddy, then use `deploy/Caddyfile.example`:

```caddyfile
api.example.com {
	reverse_proxy 127.0.0.1:8000
}
```

Caddy provisions and renews TLS certificates automatically. Reload with
`sudo systemctl reload caddy`.

### Nginx

Use `deploy/nginx.conf.example` as a starting point. Obtain a certificate (for
example, `sudo certbot --nginx -d api.example.com`), check the config with
`sudo nginx -t`, and reload with `sudo systemctl reload nginx`.

When the API is only reachable through the proxy, set
`TRUST_PROXY_HEADERS=true`. The proxy must overwrite or sanitize the forwarded
headers (the Nginx example overwrites `X-Forwarded-For`). Never trust forwarded
headers when clients can reach the API directly, or they can spoof IP addresses
and dodge rate limits.

## Run as a service

Install `deploy/ask-allen.service`:

```bash
sudo cp deploy/ask-allen.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ask-allen
sudo journalctl -u ask-allen -f
```

Adjust paths and the `askallen` user in the unit if your layout differs. The
service reads `/opt/ask-allen/backend/.env`.

## Operational notes

- When a persona is active, the backend makes a second, short model call to
  restyle the grounded answer. It verifies that the rewrite keeps the same
  bracketed citations and falls back to the grounded answer if styling fails.
- The backend never returns upstream error bodies, API keys, or model details to
  the browser. It logs short upstream failures server-side.
- Answers are constrained by the prompt to the supplied search results. A
  small model can still make mistakes, which is why the UI shows the sources.
- In-memory rate limits reset when the process restarts. For multiple workers
  or hosts, replace `app/rate_limit.py` with a Redis-backed limiter.
- CORS controls browser access; it is not authentication. Do not put secrets in
  the front end.
