import { loadMessages, t } from "/static/js/i18n.js";

const EVENT_TYPES = [
  "turn.started", "token", "thinking", "tool.started", "tool.updated",
  "tool.finished", "permission.requested", "permission.resolved", "status",
  "usage", "footer", "error", "turn.cancelled", "turn.finished",
];

loadMessages("en").catch(() => {});

const root = document.querySelector("[data-chat-assistant]");
if (root) {
  const panel = root.querySelector("#assistant-panel");
  const fab = root.querySelector("[data-assistant-toggle]");
  const form = root.querySelector("[data-assistant-form]");
  const input = root.querySelector("[data-assistant-input]");
  const send = root.querySelector("[data-assistant-send]");
  const stop = root.querySelector("[data-assistant-stop]");
  const status = root.querySelector("[data-assistant-status]");
  const turnsEl = root.querySelector("[data-assistant-turns]");
  const emptyEl = root.querySelector("[data-assistant-empty]");
  const attachmentsEl = root.querySelector("[data-assistant-attachments]");
  const fileInput = root.querySelector("[data-assistant-file]");
  const permissionDialog = root.querySelector("[data-assistant-permission]");
  const csrf = form.querySelector('input[name="_csrf"]')?.value || "";
  const appId = root.dataset.appId || "";
  const appSlug = root.dataset.appSlug || "";
  const appName = root.dataset.appName || "";
  const scopeRadios = Array.from(root.querySelectorAll("[data-assistant-scope]"));
  const state = { running: false, turnId: null, source: null, files: [], pendingDecision: null, turns: [] };

  function selectedScope() {
    return scopeRadios.find((radio) => radio.checked)?.value || "all";
  }

  function setStatus(message) {
    status.textContent = message || "";
  }

  function syncComposer() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
    const hasContent = input.value.trim().length > 0 || state.files.length > 0;
    send.disabled = !hasContent || state.running;
    stop.hidden = !state.running;
    attachmentsEl.replaceChildren(
      ...state.files.map((file, index) => {
        const chip = document.createElement("span");
        chip.className = "comment-chip";
        const name = document.createElement("span");
        name.textContent = file.name;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "×";
        remove.setAttribute("aria-label", `${t("chat.remove_attachment")} ${file.name}`);
        remove.addEventListener("click", () => {
          state.files.splice(index, 1);
          syncComposer();
        });
        chip.append(name, remove);
        return chip;
      }),
    );
  }

  function updateContextCopy() {
    const scope = selectedScope();
    const label = root.querySelector("[data-assistant-context]");
    const title = root.querySelector("[data-assistant-title]");
    const copy = root.querySelector("[data-assistant-copy]");
    if (scope === "app") {
      label.textContent = appName || appSlug || root.dataset.contextLabel || t("chat.scope_app");
      title.textContent = t("chat.ask_about_app");
      copy.textContent = t("chat.app_context_copy");
    } else if (scope === "web") {
      label.textContent = t("chat.scope_web");
      title.textContent = t("chat.ask_web");
      copy.textContent = t("chat.web_context_copy");
    } else {
      label.textContent = root.dataset.contextLabel || t("chat.scope_all");
      title.textContent = t("chat.ask_about_context");
      copy.textContent = t("chat.context_copy");
    }
  }

  function resetTransient() {
    if (state.source) {
      state.source.close();
      state.source = null;
    }
    state.running = false;
    state.turnId = null;
    state.pendingDecision = null;
    state.turns = [];
    state.files = [];
    turnsEl.replaceChildren();
    if (permissionDialog?.open) permissionDialog.close("deny");
    emptyEl.hidden = false;
    updateContextCopy();
    syncComposer();
  }

  function setOpen(open) {
    panel.hidden = !open;
    const shell = root.closest(".app-shell") || document.getElementById("app-shell");
    shell?.classList.toggle("assistant-open", open);
    fab.setAttribute("aria-expanded", String(open));
    if (open) input.focus();
  }

  function appendUserTurn(prompt, files) {
    const article = document.createElement("div");
    article.className = "assistant-turn";
    const bubble = document.createElement("div");
    bubble.className = "assistant-prompt";
    bubble.textContent = prompt + (files.length ? `\n${files.map((file) => file.name).join(", ")}` : "");
    article.append(bubble);
    turnsEl.append(article);
  }

  function appendAssistantTurn() {
    const article = document.createElement("div");
    article.className = "assistant-turn";
    const answer = document.createElement("div");
    answer.className = "assistant-answer";
    const body = document.createElement("p");
    body.dataset.assistant-answer = "";
    answer.append(body);
    article.append(answer);
    turnsEl.append(article);
    return { article, answer, body };
  }

  function postDecision(decision) {
    if (!state.turnId || !state.pendingDecision) return;
    const requestId = state.pendingDecision;
    state.pendingDecision = null;
    fetch(`/api/v1/chat/assistant/turns/${state.turnId}/decisions/${requestId}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ decision }),
    }).catch(() => {});
  }

  function handleEvent(event, ui) {
    if (event.type === "token") {
      ui.body.textContent += event.text || "";
      turnsEl.scrollTop = turnsEl.scrollHeight;
    } else if (event.type === "thinking") {
      let details = ui.answer.querySelector("details[data-thinking]");
      if (!details) {
        details = document.createElement("details");
        details.dataset.thinking = "";
        const summary = document.createElement("summary");
        summary.textContent = t("chat.thinking");
        const pre = document.createElement("pre");
        details.append(summary, pre);
        ui.answer.prepend(details);
      }
      details.querySelector("pre").textContent += event.text || "";
    } else if (event.type === "tool.started" || event.type === "tool.finished") {
      const line = document.createElement("p");
      line.className = "muted";
      line.textContent = `${event.name || t("chat.tool")} ${event.type === "tool.finished" ? event.status || "" : ""}`.trim();
      ui.answer.append(line);
    } else if (event.type === "permission.requested") {
      state.pendingDecision = event.request_id;
      permissionDialog.querySelector("[data-assistant-permission-label]").textContent = event.name || event.label || "";
      permissionDialog.querySelector("[data-assistant-permission-question]").textContent = event.question || event.label || "";
      permissionDialog.showModal();
    } else if (event.type === "error") {
      const alert = document.createElement("p");
      alert.className = "alert alert-error";
      alert.setAttribute("role", "alert");
      alert.textContent = event.message || t("chat.failed");
      ui.answer.append(alert);
    } else if (event.type === "turn.finished" || event.type === "turn.cancelled") {
      state.running = false;
      if (state.source) state.source.close();
      state.source = null;
      setStatus("");
      syncComposer();
    }
  }

  function startEventStream(turnId, ui) {
    const source = new EventSource(`/api/v1/chat/assistant/turns/${turnId}/events`);
    state.source = source;
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (message) => {
        try {
          handleEvent(JSON.parse(message.data), ui);
        } catch (error) {
          /* ignore malformed event */
        }
      });
    }
    source.onerror = () => {
      if (state.source === source && !state.running) source.close();
    };
  }

  async function submitTurn(prompt, files) {
    const scope = selectedScope();
    const body = { prompt, scope, attachments: files.map((file) => file.name) };
    if (scope === "app" && appId) body.app_id = appId;
    state.running = true;
    emptyEl.hidden = true;
    appendUserTurn(prompt, files);
    const ui = appendAssistantTurn();
    setStatus(t("chat.thinking"));
    syncComposer();
    const response = await fetch("/api/v1/chat/assistant/turns", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      state.running = false;
      ui.body.textContent = payload?.error?.message || t("chat.failed");
      setStatus(ui.body.textContent);
      syncComposer();
      return;
    }
    state.turnId = payload.data.turn.id;
    startEventStream(state.turnId, ui);
  }

  fab.addEventListener("click", () => setOpen(panel.hidden));
  root.querySelector("[data-assistant-close]").addEventListener("click", () => {
    setOpen(false);
    fab.focus();
  });
  input.addEventListener("input", syncComposer);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const prompt = input.value.trim() || (state.files.length ? t("chat.review_attachments") : "");
    if (!prompt || state.running) return;
    const files = state.files.slice();
    input.value = "";
    state.files = [];
    syncComposer();
    submitTurn(prompt, files);
  });
  stop.addEventListener("click", () => {
    if (!state.turnId) return;
    fetch(`/api/v1/chat/assistant/turns/${state.turnId}/cancel`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRF-Token": csrf },
    }).catch(() => {});
  });
  root.querySelector("[data-assistant-attach]").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    state.files.push(...Array.from(fileInput.files || []));
    fileInput.value = "";
    syncComposer();
    input.focus();
  });
  for (const radio of scopeRadios) {
    radio.addEventListener("change", () => {
      if (state.running && state.turnId) {
        fetch(`/api/v1/chat/assistant/turns/${state.turnId}/cancel`, {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRF-Token": csrf },
        }).catch(() => {});
      }
      resetTransient();
    });
  }
  for (const suggestion of root.querySelectorAll("[data-assistant-suggestion]")) {
    suggestion.addEventListener("click", () => {
      input.value = suggestion.dataset.assistantSuggestion || "";
      syncComposer();
      input.focus();
    });
  }
  permissionDialog.querySelector("[data-assistant-allow]").addEventListener("click", () => {
    postDecision("allow");
    permissionDialog.close("allow");
  });
  permissionDialog.querySelector("[data-assistant-deny]").addEventListener("click", () => {
    postDecision("deny");
    permissionDialog.close("deny");
  });
  permissionDialog.addEventListener("close", () => {
    if (state.pendingDecision) postDecision(permissionDialog.returnValue === "allow" ? "allow" : "deny");
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden && !permissionDialog.open) {
      setOpen(false);
      fab.focus();
    }
  });
  updateContextCopy();
  syncComposer();
}
