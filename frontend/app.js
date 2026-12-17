(() => {
  "use strict";

  const DEFAULT_TIMEOUT_MS = 75000;
  const MAX_SOURCES = 10;
  const PERSONA_STORAGE_KEY = "askallen.persona";

  const config = window.ASK_ALLEN_CONFIG || {};
  const apiUrl = typeof config.apiUrl === "string" ? config.apiUrl.trim() : "";
  const configuredTimeout = Number(config.requestTimeoutMs);
  const timeoutMs =
    Number.isFinite(configuredTimeout) && configuredTimeout > 0
      ? configuredTimeout
      : DEFAULT_TIMEOUT_MS;

  const form = document.getElementById("ask-form");
  const input = document.getElementById("question");
  const button = document.getElementById("ask-button");
  const status = document.getElementById("status");
  const statusText = document.getElementById("status-text");
  const errorBox = document.getElementById("error");
  const result = document.getElementById("result");
  const resultQuestion = document.getElementById("result-question");
  const answerBox = document.getElementById("answer");
  const sourcesSection = document.getElementById("sources-section");
  const sourcesList = document.getElementById("sources");
  const personaInput = document.getElementById("persona");
  const personaPanel = document.getElementById("persona-panel");

  let activeRequest = null;

  try {
    const savedPersona = window.localStorage.getItem(PERSONA_STORAGE_KEY);
    if (savedPersona) {
      personaInput.value = savedPersona.slice(0, 200);
      personaPanel.open = true;
    }
  } catch {
    // Storage can be unavailable in privacy-restricted browser contexts.
  }

  function isHttpUrl(value) {
    try {
      const parsed = new URL(value);
      return parsed.protocol === "http:" || parsed.protocol === "https:";
    } catch {
      return false;
    }
  }

  function configurationError() {
    if (!apiUrl) {
      return "The answer service is not configured yet. Set apiUrl in config.js.";
    }
    if (!isHttpUrl(apiUrl)) {
      return "The answer service URL in config.js is not valid. Use an http or https URL.";
    }
    if (window.location.protocol === "https:" && apiUrl.startsWith("http:")) {
      return "This page is served over HTTPS, so the answer service must use HTTPS too. Update apiUrl in config.js.";
    }
    return "";
  }

  function setBusy(isBusy) {
    form.setAttribute("aria-busy", String(isBusy));
    input.disabled = isBusy;
    button.disabled = isBusy;
    button.textContent = isBusy ? "Asking\u2026" : "Ask";
  }

  function hideStatus() {
    status.hidden = true;
  }

  function clearOutput() {
    errorBox.hidden = true;
    errorBox.textContent = "";
    result.hidden = true;
    resultQuestion.textContent = "";
    answerBox.replaceChildren();
    sourcesSection.hidden = true;
    sourcesList.replaceChildren();
    input.removeAttribute("aria-invalid");
  }

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
    input.setAttribute("aria-invalid", "true");
  }

  function showStatus(message) {
    statusText.textContent = message;
    status.hidden = false;
  }

  function renderAnswer(answer) {
    const paragraphs = answer
      .split(/\n{2,}/)
      .map((part) => part.trim())
      .filter(Boolean);

    if (paragraphs.length === 0) {
      paragraphs.push(answer);
    }

    for (const paragraph of paragraphs) {
      const element = document.createElement("p");
      element.textContent = paragraph;
      answerBox.append(element);
    }
  }

  function normalizeSources(rawSources) {
    if (!Array.isArray(rawSources)) {
      return [];
    }

    const seen = new Set();
    const sources = [];

    for (const item of rawSources) {
      if (!item || typeof item !== "object") {
        continue;
      }

      const url = typeof item.url === "string" ? item.url.trim() : "";
      if (!isHttpUrl(url) || seen.has(url)) {
        continue;
      }

      const rawTitle = typeof item.title === "string" ? item.title.trim() : "";
      const title = (rawTitle || new URL(url).hostname).slice(0, 300);

      seen.add(url);
      sources.push({ title, url });

      if (sources.length >= MAX_SOURCES) {
        break;
      }
    }

    return sources;
  }

  function renderSources(sources) {
    sourcesList.replaceChildren();

    if (sources.length === 0) {
      sourcesSection.hidden = true;
      return;
    }

    for (const source of sources) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      const host = document.createElement("span");

      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = source.title;

      host.className = "source-host";
      host.textContent = new URL(source.url).hostname.replace(/^www\./, "");

      item.append(link, host);
      sourcesList.append(item);
    }

    sourcesSection.hidden = false;
  }

  function renderResult(question, answer, sources) {
    resultQuestion.textContent = question;
    answerBox.replaceChildren();
    renderAnswer(answer);
    renderSources(sources);
    result.hidden = false;
  }

  function fallbackHttpMessage(statusCode) {
    if (statusCode === 413) {
      return "That question is too long. Please shorten it and try again.";
    }
    if (statusCode === 429) {
      return "You are asking a little too quickly. Please wait a moment and try again.";
    }
    if (statusCode === 504) {
      return "Allen took too long to answer. Please try again.";
    }
    if (statusCode >= 500) {
      return "Allen is having a spot of trouble reaching his sources. Please try again shortly.";
    }
    return "Allen could not understand that request. Please rephrase your question.";
  }

  async function messageFromResponse(response) {
    try {
      const data = await response.json();
      if (typeof data.detail === "string" && data.detail.trim()) {
        return data.detail.trim().slice(0, 400);
      }
    } catch {
      // The response was not JSON; use the friendly fallback below.
    }
    return fallbackHttpMessage(response.status);
  }

  async function ask(question) {
    const configProblem = configurationError();
    if (configProblem) {
      showError(configProblem);
      return;
    }

    clearOutput();
    setBusy(true);
    showStatus("Allen is consulting the web\u2026");

    const controller = new AbortController();
    activeRequest = controller;
    const timeoutId = window.setTimeout(() => controller.abort("timeout"), timeoutMs);

    const requestBody = { question };
    const persona = personaInput.value.trim();
    if (persona) {
      requestBody.persona = persona;
    }

    try {
      const response = await fetch(apiUrl, {
        method: "POST",
        mode: "cors",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(requestBody),
        signal: controller.signal,
      });

      if (!response.ok) {
        throw new Error(await messageFromResponse(response));
      }

      let data;
      try {
        data = await response.json();
      } catch {
        throw new Error("Allen sent back an unreadable reply. Please try again.");
      }

      if (typeof data.detail === "string" && !data.answer) {
        throw new Error(data.detail);
      }

      const answer = typeof data.answer === "string" ? data.answer.trim() : "";
      if (!answer) {
        throw new Error("Allen returned an empty answer. Please try again.");
      }

      hideStatus();
      renderResult(question, answer, normalizeSources(data.sources));
    } catch (error) {
      hideStatus();

      if (error && error.name === "AbortError") {
        showError(
          "Allen took too long to answer. The service may be busy, or the question may be too broad. Please try again."
        );
      } else if (error instanceof TypeError) {
        showError(
          "Allen could not reach the answer service. Check your connection, or try again in a moment."
        );
      } else {
        showError(
          error && typeof error.message === "string" && error.message
            ? error.message
            : "Something went wrong. Please try again."
        );
      }
    } finally {
      window.clearTimeout(timeoutId);
      if (activeRequest === controller) {
        activeRequest = null;
      }
      setBusy(false);
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();

    if (form.getAttribute("aria-busy") === "true") {
      return;
    }

    const question = input.value.trim();
    if (!question) {
      clearOutput();
      showError("Please ask Allen a question first.");
      input.focus();
      return;
    }

    input.value = question;
    ask(question);
  });

  input.addEventListener("input", () => {
    if (!errorBox.hidden && input.hasAttribute("aria-invalid")) {
      input.removeAttribute("aria-invalid");
    }
  });

  personaInput.addEventListener("change", () => {
    const persona = personaInput.value.trim();
    try {
      if (persona) {
        window.localStorage.setItem(PERSONA_STORAGE_KEY, persona);
      } else {
        window.localStorage.removeItem(PERSONA_STORAGE_KEY);
      }
    } catch {
      // Saving the preference is optional.
    }
  });
})();
