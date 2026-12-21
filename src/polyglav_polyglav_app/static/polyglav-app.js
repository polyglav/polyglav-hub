import { loadMessages, t } from "/static/js/i18n.js";
import { initInlineTitle } from "/static/js/inline-title.js";

loadMessages("en").catch(() => {});

const EVENT_TYPES = [
  "turn.started", "token", "thinking", "tool.started", "tool.updated",
  "tool.finished", "permission.requested", "permission.resolved", "status",
  "usage", "footer", "error", "turn.cancelled", "turn.finished",
];

const search = document.querySelector("[data-session-search]");
if (search) {
  const rows = Array.from(document.querySelectorAll("[data-session-item]"));
  search.addEventListener("input", () => {
    const query = search.value.trim().toLowerCase();
    for (const row of rows) {
      row.hidden = query !== "" && !(row.dataset.title || "").includes(query);
    }
  });
}

const shell = document.querySelector("[data-shell-chat]");
if (shell) {
  const appId = shell.dataset.appId;
  const sessionId = shell.dataset.sessionId;
  const csrf = shell.dataset.csrf;
  const messages = shell.querySelector("[data-messages]");
  const composer = shell.querySelector("[data-chat-composer]");
  const input = shell?.querySelector("[data-chat-input]");
  const send = shell?.querySelector("[data-chat-send]");
  const stop = shell?.querySelector("[data-chat-stop]");
  const status = shell?.querySelector("[data-chat-status]");
  const attachments = shell?.querySelector("[data-chat-attachments]");
  const fileInput = shell?.querySelector("[data-chat-file]");
  const permissionDialog = shell.querySelector("[data-chat-permission]");
  const state = { running: false, turnId: null, source: null, files: [], pendingDecision: null };

  const titleWrapper = shell.querySelector("[data-chat-session-title] .inline-title");
  if (titleWrapper && sessionId) {
    initInlineTitle(titleWrapper, {
      requiredMessage: t("polyglav.title_required"),
      onSave: async (value) => {
        const response = await fetch(`/api/v1/apps/${appId}/chat/sessions/${sessionId}`, {
          method: "PATCH",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify({ title: value }),
        });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload?.error?.message || t("polyglav.title_required"));
        return payload?.data?.session?.title || value;
      },
      onSaved: (value) => {
        document.title = `${value} - ${document.title.split(" - ").slice(-1)[0]}`;
        const breadcrumb = document.querySelector("#breadcrumbs span:last-child");
        if (breadcrumb) breadcrumb.textContent = value;
        const link = document.querySelector(`.chat-session-row a[href$="/chat/${sessionId}"]`);
        if (link) link.textContent = value;
      },
    });
  }

  const copySession = shell.querySelector("[data-copy-session]");
  if (copySession) {
    copySession.addEventListener("click", () => {
      const text = copySession.textContent || "";
      if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(text).then(() => {
          copySession.title = t("polyglav.copied");
        }).catch(() => {});
      }
    });
  }
  messages.addEventListener("click", (event) => {
    const copy = event.target.closest("[data-copy-turn]");
    if (!copy) return;
    const article = copy.closest("[data-turn-id]");
    const body = article?.querySelector("[data-turn-content]")?.textContent || "";
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(body).catch(() => {});
    }
  });

  function syncComposer() {
    if (!input || !send) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
    send.disabled = state.running || (input.value.trim().length === 0 && state.files.length === 0);
    if (stop) stop.hidden = !state.running;
    if (attachments) {
      attachments.replaceChildren(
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
  }

  function appendUserMessage(prompt, files) {
    const article = document.createElement("article");
    article.className = "shell-turn";
    const bubble = document.createElement("div");
    bubble.className = "shell-user-message";
    bubble.textContent = prompt + (files.length ? `\n${files.map((file) => file.name).join(", ")}` : "");
    const assistant = document.createElement("div");
    assistant.className = "shell-assistant";
    const body = document.createElement("div");
    body.className = "shell-message-body";
    const paragraph = document.createElement("p");
    body.append(paragraph);
    const actions = document.createElement("div");
    actions.className = "shell-turn-actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "button button-sm button-ghost";
    copy.dataset.copyTurn = "";
    copy.textContent = t("polyglav.copy");
    actions.append(copy);
    assistant.append(body, actions);
    article.append(bubble, assistant);
    messages.append(article);
    messages.scrollTop = messages.scrollHeight;
    return { body: paragraph, assistant };
  }

  function postDecision(decision) {
    if (!state.turnId || !state.pendingDecision) return;
    const requestId = state.pendingDecision;
    state.pendingDecision = null;
    fetch(`/api/v1/apps/${appId}/chat/turns/${state.turnId}/decisions/${requestId}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ decision }),
    }).catch(() => {});
  }

  function handleEvent(event, ui) {
    if (event.type === "token") {
      ui.body.textContent += event.text || "";
      messages.scrollTop = messages.scrollHeight;
    } else if (event.type === "thinking") {
      let details = ui.assistant.querySelector("details[data-thinking]");
      if (!details) {
        details = document.createElement("details");
        details.dataset.thinking = "";
        const summary = document.createElement("summary");
        summary.textContent = t("chat.thinking");
        const pre = document.createElement("pre");
        details.append(summary, pre);
        ui.assistant.prepend(details);
      }
      details.querySelector("pre").textContent += event.text || "";
    } else if (event.type === "tool.started") {
      const line = document.createElement("p");
      line.className = "chat-activity";
      line.textContent = event.name || t("chat.tool");
      ui.assistant.querySelector("details[data-tools]")?.remove();
      const details = document.createElement("details");
      details.dataset.tools = "";
      const summary = document.createElement("summary");
      summary.textContent = t("polyglav.tools");
      details.append(summary, line);
      ui.assistant.prepend(details);
    } else if (event.type === "permission.requested") {
      state.pendingDecision = event.request_id;
      permissionDialog.querySelector("[data-chat-permission-label]").textContent = event.name || "";
      permissionDialog.querySelector("[data-chat-permission-question]").textContent = event.question || event.label || "";
      permissionDialog.showModal();
    } else if (event.type === "error") {
      const alert = document.createElement("p");
      alert.className = "alert alert-error";
      alert.setAttribute("role", "alert");
      alert.textContent = event.message || t("chat.failed");
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "button button-sm";
      retry.textContent = t("polyglav.retry");
      retry.dataset.retryTurn = "";
      retry.addEventListener("click", () => {
        if (!input) return;
        input.value = ui.promptText || "";
        syncComposer();
        input.focus();
      });
      alert.append(" ", retry);
      ui.assistant.append(alert);
    } else if (event.type === "turn.finished" || event.type === "turn.cancelled") {
      state.running = false;
      state.turnId = null;
      if (state.source) state.source.close();
      state.source = null;
      if (status) status.textContent = "";
      syncComposer();
    }
  }

  if (composer && input) {
    input.addEventListener("input", syncComposer);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        composer.requestSubmit();
      }
    });
    shell.querySelector("[data-chat-attach]")?.addEventListener("click", () => fileInput.click());
    fileInput?.addEventListener("change", () => {
      state.files.push(...Array.from(fileInput.files || []));
      fileInput.value = "";
      syncComposer();
      input.focus();
    });
    composer.addEventListener("submit", async (event) => {
      event.preventDefault();
      const prompt = input.value.trim() || (state.files.length ? t("chat.review_attachments") : "");
      if (!prompt || state.running) return;
      const files = state.files.slice();
      input.value = "";
      state.files = [];
      state.running = true;
      syncComposer();
      if (status) status.textContent = t("chat.thinking");
      const ui = appendUserMessage(prompt, files);
      ui.promptText = prompt;
      const response = await fetch(`/api/v1/apps/${appId}/chat/sessions/${sessionId}/turns`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ prompt, attachments: files.map((file) => file.name) }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        state.running = false;
        ui.body.textContent = payload?.error?.message || t("chat.failed");
        if (status) status.textContent = ui.body.textContent;
        syncComposer();
        return;
      }
      state.turnId = payload.data.turn.id;
      const source = new EventSource(`/api/v1/apps/${appId}/chat/turns/${state.turnId}/events`);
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
    });
    stop?.addEventListener("click", () => {
      if (!state.turnId) return;
      fetch(`/api/v1/apps/${appId}/chat/turns/${state.turnId}/cancel`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf },
      }).catch(() => {});
    });
  }
  if (permissionDialog) {
    permissionDialog.querySelector("[data-chat-allow]")?.addEventListener("click", () => {
      postDecision("allow");
      permissionDialog.close("allow");
    });
    permissionDialog.querySelector("[data-chat-deny]")?.addEventListener("click", () => {
      postDecision("deny");
      permissionDialog.close("deny");
    });
    permissionDialog.addEventListener("close", () => {
      if (state.pendingDecision) postDecision(permissionDialog.returnValue === "allow" ? "allow" : "deny");
    });
  }
  syncComposer();
}

const agentSettings = document.querySelector("[data-agent-settings]");
if (agentSettings) {
  const appId = agentSettings.dataset.appId;
  const testButton = agentSettings.querySelector("[data-agent-test]");
  const status = agentSettings.querySelector("[data-agent-status]");
  const form = agentSettings.querySelector("form");
  const modelsButton = agentSettings.querySelector("[data-agent-models]");
  const providerSelect = agentSettings.querySelector("[data-agent-provider]");
  const baseUrlField = agentSettings.querySelector("[data-agent-base-url-field]");
  const baseUrlInput = agentSettings.querySelector("#agent-base-url");
  const modelField = agentSettings.querySelector("[data-agent-model-field]");
  const modelSelect = agentSettings.querySelector("[data-agent-model]");
  const saveButton = agentSettings.querySelector("[data-agent-save]");
  let lastProvider = providerSelect?.value || "";

  function syncProviderFields() {
    if (!providerSelect || !baseUrlField || !baseUrlInput) return;
    const option = providerSelect.selectedOptions[0];
    const requiresBase = option?.dataset.requiresBaseUrl === "1";
    baseUrlField.hidden = !requiresBase;
    baseUrlInput.required = requiresBase;
    if (!requiresBase) {
      baseUrlInput.value = "";
      baseUrlInput.placeholder = option?.dataset.baseUrl || "";
    }
  }

  function hideModelField() {
    if (modelField) modelField.hidden = true;
    if (modelSelect) {
      modelSelect.disabled = true;
      modelSelect.required = false;
    }
    if (saveButton) saveButton.disabled = true;
  }

  function showModels(models) {
    if (!modelSelect || !Array.isArray(models) || models.length === 0) return;
    const current = modelSelect.value;
    const unique = Array.from(new Set(models.map((item) => String(item)).filter(Boolean)));
    if (unique.length === 0) return;
    modelSelect.replaceChildren(
      ...unique.map((model) => {
        const option = document.createElement("option");
        option.value = model;
        option.textContent = model;
        return option;
      }),
    );
    modelSelect.value = unique.includes(current) ? current : unique[0];
    modelSelect.disabled = false;
    modelSelect.required = true;
    if (modelField) modelField.hidden = false;
    if (saveButton) saveButton.disabled = false;
  }

  function setBusy(button, busy) {
    if (!button) return;
    const spinner = button.querySelector("[data-agent-spinner]");
    button.disabled = busy;
    button.setAttribute("aria-busy", String(busy));
    if (spinner) spinner.hidden = !busy;
  }

  async function connectAgent(button) {
    const csrf = form?.querySelector('input[name="_csrf"]')?.value || "";
    const body = {
      provider: providerSelect?.value || "",
      base_url: baseUrlField?.hidden ? "" : (baseUrlInput?.value || ""),
      api_key: form?.querySelector("#agent-api-key")?.value || "",
    };
    const buttons = [testButton, modelsButton].filter(Boolean);
    for (const item of buttons) setBusy(item, true);
    if (status) status.textContent = t("polyglav.connecting");
    let payload = {};
    try {
      const response = await fetch(`/api/v1/apps/${appId}/chat/profile/connect`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify(body),
      });
      payload = await response.json().catch(() => ({}));
    } catch (error) {
      payload = { error: { message: t("polyglav.connect_failed") } };
    } finally {
      for (const item of buttons) setBusy(item, false);
    }
    const result = payload?.data?.result || {};
    if (result.connected && Array.isArray(result.models) && result.models.length > 0) {
      showModels(result.models);
      if (status) status.textContent = result.message || t("polyglav.models_loaded");
    } else if (result.connected) {
      if (status) status.textContent = t("polyglav.no_models");
    } else if (status) {
      status.textContent = result.message || payload?.error?.message || t("polyglav.connect_failed");
    }
  }

  providerSelect?.addEventListener("change", () => {
    syncProviderFields();
    if (providerSelect.value !== lastProvider) {
      lastProvider = providerSelect.value;
      hideModelField();
    }
  });
  syncProviderFields();
  testButton?.addEventListener("click", () => connectAgent(testButton));
  modelsButton?.addEventListener("click", () => connectAgent(modelsButton));
}
