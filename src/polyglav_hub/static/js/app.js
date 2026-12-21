import { loadMessages, t } from "./i18n.js";
import { showToast } from "./toast.js";

export { showToast };

const root = document.documentElement;
const dialog = document.getElementById("confirm-dialog");
let pendingForm = null;
let confirmTrigger = null;

function applyTheme(theme) {
  root.dataset.theme = theme;
  try {
    localStorage.setItem("polyglav-hub-theme", theme);
  } catch (error) {
    /* storage may be unavailable */
  }
  for (const button of document.querySelectorAll("[data-theme-toggle]")) {
    const label = t(theme === "dark" ? "theme.light" : "theme.dark");
    button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    button.setAttribute("aria-label", label);
    button.setAttribute("title", label);
  }
}

function closeDialogs() {
  if (dialog?.open) dialog.close();
}

document.addEventListener("click", (event) => {
  const option = event.target.closest("[data-icon-choice]");
  if (!option) return;
  const picker = option.closest("[data-icon-picker]");
  const input = picker?.querySelector("[data-icon-picker-input]");
  const summary = picker?.querySelector("summary");
  if (!picker || !input || !summary) return;
  const value = option.dataset.iconChoice || "";
  input.value = value;
  const svg = option.querySelector("svg")?.cloneNode(true);
  if (svg) summary.replaceChildren(svg);
  for (const choice of picker.querySelectorAll("[data-icon-choice]")) {
    const selected = choice === option;
    choice.classList.toggle("is-selected", selected);
    choice.setAttribute("aria-selected", String(selected));
  }
  picker.querySelector("details")?.removeAttribute("open");
  input.dispatchEvent(new Event("change", { bubbles: true }));
  summary.focus();
});

document.addEventListener("click", (event) => {
  const scopeButton = event.target.closest("[data-search-scope]");
  if (!scopeButton) return;
  const popover = scopeButton.closest(".search-popover");
  const input = popover?.querySelector("[data-search-scope-input]");
  if (!popover || !input) return;
  input.value = scopeButton.dataset.searchScope;
  for (const button of popover.querySelectorAll("[data-search-scope]")) {
    const active = button === scopeButton;
    button.setAttribute("aria-pressed", String(active));
  }
});

function syncOptionInput(group, value) {
  const input = group.nextElementSibling?.matches?.("[data-icon-option-input]")
    ? group.nextElementSibling
    : null;
  if (!input) return;
  input.value = value || "none";
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

function selectOption(group, button) {
  const buttons = Array.from(group.querySelectorAll('[role="radio"]'));
  const currentlySelected = buttons.find(
    (item) => item.getAttribute("aria-checked") === "true",
  );
  const deselect = currentlySelected === button;
  let selectedButton = null;
  for (const item of buttons) {
    const selected = !deselect && item === button;
    item.setAttribute("aria-checked", String(selected));
    item.setAttribute("tabindex", String(selected ? "0" : "-1"));
    if (selected) selectedButton = item;
  }
  if (!selectedButton && buttons.length) {
    const fallback = deselect ? button : buttons[0];
    fallback.setAttribute("tabindex", "0");
  }
  syncOptionInput(group, selectedButton?.dataset.iconOptionValue || "none");
}

function bindIconOptionGroups() {
  for (const group of document.querySelectorAll('[data-icon-option-group][data-mode="radio"]')) {
    if (group.dataset.iconOptionBound === "true") continue;
    group.dataset.iconOptionBound = "true";
    group.addEventListener("click", (event) => {
      const button = event.target.closest('[role="radio"]');
      if (!button || !group.contains(button)) return;
      selectOption(group, button);
    });
    group.addEventListener("keydown", (event) => {
      const buttons = Array.from(group.querySelectorAll('[role="radio"]'));
      const current = event.target.closest('[role="radio"]');
      if (!current || !buttons.includes(current)) return;
      const index = buttons.indexOf(current);
      let next = null;
      if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        next = buttons[(index + 1) % buttons.length];
      } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
        next = buttons[(index - 1 + buttons.length) % buttons.length];
      } else if (event.key === "Home") {
        next = buttons[0];
      } else if (event.key === "End") {
        next = buttons[buttons.length - 1];
      } else if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        selectOption(group, current);
        return;
      }
      if (!next) return;
      event.preventDefault();
      selectOption(group, next);
      next.focus();
    });
  }
}

bindIconOptionGroups();

function syncSearchSubmit(form) {
  const input = form?.querySelector("[data-search-input]");
  const submit = form?.querySelector(".search-submit");
  if (!input || !submit) return;
  submit.disabled = !input.value.trim();
}

function resizeSearchInput(input) {
  if (!input) return;
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

for (const form of document.querySelectorAll(".search-popover-form")) syncSearchSubmit(form);

document.addEventListener("input", (event) => {
  const input = event.target.closest?.("[data-search-input]");
  if (!input) return;
  resizeSearchInput(input);
  syncSearchSubmit(input.closest(".search-popover-form"));
});

document.addEventListener("keydown", (event) => {
  const input = event.target.closest?.("[data-search-input]");
  if (!input || event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  if (!input.value.trim()) return;
  input.form?.requestSubmit();
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest?.(".search-popover-form");
  if (!form) return;
  const input = form.querySelector("[data-search-input]");
  if (!input) return;
  input.value = input.value.replace(/\s+/g, " ").trim();
  if (!input.value) event.preventDefault();
  syncSearchSubmit(form);
  resizeSearchInput(input);
});

document.addEventListener("click", (event) => {
  const themeToggle = event.target.closest("[data-theme-toggle]");
  if (themeToggle) {
    applyTheme(root.dataset.theme === "dark" ? "light" : "dark");
    return;
  }
  const toggle = event.target.closest("details[data-popover]");
  for (const item of document.querySelectorAll("details[data-popover]")) {
    if (item !== toggle) item.open = false;
  }
});

document.addEventListener("click", (event) => {
  const assistantToggle = event.target.closest("[data-assistant-toggle]");
  if (assistantToggle) {
    const panel = document.getElementById("assistant-panel");
    setAssistantOpen(Boolean(panel?.hidden));
    return;
  }
  const assistantClose = event.target.closest("[data-assistant-close]");
  if (assistantClose) {
    setAssistantOpen(false, "close");
  }
});

document.addEventListener("click", (event) => {
  const panel = document.getElementById("assistant-panel");
  if (!panel || panel.hidden) return;
  if (event.target.closest("[data-chat-assistant]")) return;
  setAssistantOpen(false);
});

document.addEventListener("click", (event) => {
  if (!event.target.closest(".sidebar a")) return;
  const shell = document.getElementById("app-shell");
  if (shell?.classList.contains("sidebar-open")) setSidebar(false);
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const open = Array.from(document.querySelectorAll("details[data-popover]")).find(
    (item) => item.open,
  );
  if (open) {
    open.open = false;
    open.querySelector("summary")?.focus();
    return;
  }
  const panel = document.getElementById("assistant-panel");
  if (panel && !panel.hidden && !document.querySelector("dialog[open]")) {
    setAssistantOpen(false, "close");
  }
});

function setAssistantOpen(open, trigger) {
  const panel = document.getElementById("assistant-panel");
  const root = panel?.closest("[data-chat-assistant]");
  if (!panel || !root) return;
  panel.hidden = !open;
  const shell = root.closest(".app-shell") || document.getElementById("app-shell");
  shell?.classList.toggle("assistant-open", open);
  const fab = root.querySelector("[data-assistant-toggle]");
  fab?.setAttribute("aria-expanded", String(open));
  if (open) {
    panel.querySelector("[data-assistant-input]")?.focus();
  } else if (trigger === "close") {
    fab?.focus();
  }
}

function setSidebar(open) {
  const shell = document.getElementById("app-shell");
  if (!shell) return;
  shell.classList.toggle("sidebar-open", open);
  for (const button of document.querySelectorAll(".sidebar-toggle")) {
    button.setAttribute("aria-expanded", String(open));
  }
  const backdrop = document.querySelector(".sidebar-backdrop");
  if (backdrop) backdrop.hidden = !open;
  if (open) {
    shell.querySelector(".sidebar a, .sidebar button")?.focus();
  }
}

document.addEventListener("click", (event) => {
  const toggle = event.target.closest("[data-sidebar-toggle]");
  if (!toggle) return;
  const shell = document.getElementById("app-shell");
  if (!shell) return;
  const open = !shell.classList.contains("sidebar-open");
  setSidebar(open);
  if (!open) {
    document.querySelector(".sidebar-toggle")?.focus();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const shell = document.getElementById("app-shell");
  if (!shell?.classList.contains("sidebar-open")) return;
  setSidebar(false);
  document.querySelector(".sidebar-toggle")?.focus();
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("form[data-confirm]");
  if (!form || form.dataset.confirmed === "true") {
    if (form) delete form.dataset.confirmed;
    return;
  }
  if (!dialog) return;
  event.preventDefault();
  pendingForm = form;
  confirmTrigger = event.submitter || document.activeElement;
  const title = form.dataset.confirmTitle || t("common.confirm_title");
  const body = form.dataset.confirm || t("common.confirm_body");
  dialog.querySelector("[data-confirm-title]").textContent = title;
  dialog.querySelector("[data-confirm-body]").textContent = body;
  dialog.showModal();
  dialog.querySelector("[data-confirm-accept]").focus();
});

if (dialog) {
  dialog.addEventListener("close", () => {
    if (pendingForm) {
      pendingForm = null;
    }
    if (confirmTrigger instanceof HTMLElement) confirmTrigger.focus();
  });
  dialog.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => {
    pendingForm = null;
    dialog.close();
  });
  dialog.querySelector("[data-confirm-accept]")?.addEventListener("click", () => {
    const form = pendingForm;
    pendingForm = null;
    dialog.close();
    if (!form) return;
    form.dataset.confirmed = "true";
    form.requestSubmit();
  });
  dialog.addEventListener("cancel", () => {
    pendingForm = null;
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  await loadMessages("en");
  applyTheme(root.dataset.theme === "dark" ? "dark" : "light");
});
