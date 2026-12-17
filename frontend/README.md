# Ask Allen front end

A dependency-free static site: `index.html`, `styles.css`, `app.js`, and
`config.js`. It is text-only and has no build step.

## Configure the API

Edit `config.js`:

```js
window.ASK_ALLEN_CONFIG = {
  apiUrl: "https://api.yourdomain.com/ask",
  requestTimeoutMs: 120000,
};
```

- `apiUrl` is the full URL of the backend's `POST /ask` endpoint.
- `requestTimeoutMs` controls how long the page waits before showing a
  timeout message. It should be longer than the backend's own timeouts.

For local development, use `http://localhost:8000/ask`.

## Preview locally

From the repository root:

```bash
python -m http.server 8080 --directory frontend
```

Open <http://localhost:8080>. Do not open `index.html` directly with a
`file://` URL: browser CORS rules will block the API request.

Add the preview origin to the backend's `ALLOWED_ORIGINS`, for example:

```dotenv
ALLOWED_ORIGINS=http://localhost:8080,https://YOUR_GITHUB_USERNAME.github.io
```

## Deploy to GitHub Pages

1. Create a GitHub repository for the site.
2. Copy the **contents** of `frontend/` (`index.html`, `styles.css`, `app.js`,
   `config.js`, `.nojekyll`) to the repository root.
3. Set `apiUrl` in `config.js` to your HTTPS backend endpoint and commit.
4. Push to GitHub.
5. In the repository, open **Settings → Pages**, choose **Deploy from a
   branch**, select your branch (usually `main`) and the `/ (root)` folder.

Alternatively, keep this whole project in one repository and configure GitHub
Pages to serve the `frontend/` folder using an Actions workflow or a `docs/`
folder.

Because GitHub Pages serves over HTTPS, the API must also be HTTPS or the
browser will block the request as mixed content. The page detects this and
shows a configuration error.

## CORS

The backend must allow the front end's origin:

```dotenv
ALLOWED_ORIGINS=https://YOUR_GITHUB_USERNAME.github.io
```

Origin means scheme + host (+ port), with no path. A custom domain is a
different origin, so add it too if you use one:

```dotenv
ALLOWED_ORIGINS=https://YOUR_GITHUB_USERNAME.github.io,https://ask.yourdomain.com
```

## Customization

- Branding and copy live in `index.html`.
- Colors, spacing, and type live in CSS custom properties at the top of
  `styles.css`.
- The optional persona field sends `persona` with the question and remembers
  the last value in `localStorage`. Leaving it empty lets the backend apply its
  default persona.
- `app.js` renders all model output with `textContent` (never `innerHTML`) and
  only makes links for `http`/`https` source URLs.
