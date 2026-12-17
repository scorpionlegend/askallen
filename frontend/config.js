/*
 * Ask Allen front-end configuration.
 *
 * This URL is the Instabox HTTPS publication of the backend's port 8000.
 * For local development, change it to "http://localhost:8000/ask".
 *
 * The backend must list this site's origin in ALLOWED_ORIGINS.
 * For a project page at https://username.github.io/ask-allen/, the origin is
 * still https://username.github.io (no path).
 */
window.ASK_ALLEN_CONFIG = {
  apiUrl: "https://8000-agriet4cbhwglzrq7rykuetvlu.instabox.tech/ask",
  requestTimeoutMs: 120000,
};
