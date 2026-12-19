import { formatTime, loadMessages, t } from "/static/js/i18n.js";

await loadMessages("en");

const root = document.querySelector("[data-page-editor]");
const statusNode = () => root?.querySelector("[data-block-status]");
const timing = new Map();
let saveChain = Promise.resolve();
let currentTitle = "";

function status(message) {
  const node = statusNode();
  if (node) node.textContent = message;
}

async function api(method, path, body) {
  const response = await fetch(`/api/v1/apps/${root.dataset.apiApp}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": root.dataset.csrf || "",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload?.error?.message || t("pages.request_failed"));
  return payload;
}

function updateMeta(page, revision) {
  const updatedNode = root.querySelector("[data-page-updated]");
  if (updatedNode) updatedNode.textContent = `${t("pages.updated")} ${formatTime(page.updated_at)}`;
  const versionNode = root.querySelector("[data-page-version]");
  if (versionNode && revision) versionNode.textContent = `${t("pages.version")} ${revision.revision_number}`;
}

function updateTreeTitle(title) {
  const link = document.querySelector(".pages-sidebar a[aria-current='page']");
  if (!link) return;
  const label = link.querySelector("span:last-child");
  if (label) label.textContent = title;
  const crumbs = document.querySelector("#breadcrumbs");
  if (crumbs) {
    const spans = crumbs.querySelectorAll("span");
    if (spans.length) spans[spans.length - 1].textContent = title;
  }
  document.title = `${title} - ${document.title.split(" - ").slice(-1)[0]}`;
}

async function saveField(field, value) {
  if (field === "title" && !value.trim()) {
    const input = root.querySelector("[data-page-field='title']");
    if (input) input.value = currentTitle;
    status(t("pages.title_required"));
    return;
  }
  status(t("pages.saving"));
  saveChain = saveChain.then(async () => {
    try {
      const updated = await api("PATCH", `/pages/${root.dataset.pageId}`, { [field]: value });
      const page = updated.data.page;
      if (field === "title") {
        currentTitle = page.title;
        const input = root.querySelector("[data-page-field='title']");
        if (input) input.dataset.previous = page.title;
        updateTreeTitle(page.title);
      }
      const snapshot = await api("POST", `/pages/${root.dataset.pageId}/snapshot`, {
        coalesce: true,
        reason: "autosave",
      });
      updateMeta(page, snapshot?.data?.revision);
      status(t("pages.saved"));
    } catch (error) {
      status(error.message);
    }
  });
  return saveChain;
}

function scheduleSave(input) {
  const field = input.dataset.pageField;
  window.clearTimeout(timing.get(field));
  status(t("pages.unsaved"));
  timing.set(
    field,
    window.setTimeout(() => saveField(field, input.value), 600),
  );
}

function bindPageField(input) {
  const field = input.dataset.pageField;
  if (field === "icon") {
    input.addEventListener("change", () => saveField(field, input.value));
    return;
  }
  input.addEventListener("input", () => scheduleSave(input));
  input.addEventListener("blur", () => {
    window.clearTimeout(timing.get(field));
    saveField(field, input.value);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      input.blur();
    } else if (event.key === "Escape") {
      event.preventDefault();
      input.value = currentTitle;
      input.blur();
    }
  });
}

let activeCommentButton = null;

function closeBlockComments() {
  const popover = root?.querySelector("[data-block-comment-popover]");
  if (!popover) return;
  popover.hidden = true;
  popover.replaceChildren();
  popover.dataset.blockId = "";
  if (activeCommentButton) activeCommentButton.setAttribute("aria-expanded", "false");
  activeCommentButton = null;
}

function positionBlockPopover(popover, button) {
  popover.style.left = "";
  popover.style.top = "";
  const rect = button.getBoundingClientRect();
  const width = Math.min(430, window.innerWidth - 24);
  const left = Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 12));
  const below = window.innerHeight - rect.bottom - 12;
  const top = below > 260
    ? rect.bottom + 10
    : Math.max(12, rect.top - Math.min(380, window.innerHeight - 24));
  popover.style.left = `${left}px`;
  popover.style.top = `${top}px`;
}

function openBlockComments(blockId, button) {
  const popover = root?.querySelector("[data-block-comment-popover]");
  const template = root?.querySelector(`template[data-block-comment-template="${blockId}"]`);
  if (!popover || !template) return;
  if (!popover.hidden && popover.dataset.blockId === blockId) {
    closeBlockComments();
    return;
  }
  closeBlockComments();
  popover.dataset.blockId = blockId;
  const header = document.createElement("div");
  header.className = "block-comment-popover-header";
  const title = document.createElement("strong");
  title.textContent = t("pages.block_comments");
  const close = document.createElement("button");
  close.type = "button";
  close.className = "icon-button";
  close.dataset.closeBlockComments = "";
  close.setAttribute("aria-label", t("pages.close_block_comments"));
  close.title = t("pages.close");
  close.textContent = "×";
  header.append(title, close);
  const fragment = template.content.cloneNode(true);
  popover.replaceChildren(header, fragment);
  popover.hidden = false;
  activeCommentButton = button;
  button.setAttribute("aria-expanded", "true");
  positionBlockPopover(popover, button);
  close.addEventListener("click", () => {
    const focusTarget = button;
    closeBlockComments();
    focusTarget.focus();
  });
  popover.querySelector("textarea")?.focus();
}

if (root) {
  const titleInput = root.querySelector("[data-page-field='title']");
  if (titleInput) {
    currentTitle = titleInput.value;
    titleInput.dataset.previous = currentTitle;
  }
  for (const input of root.querySelectorAll("[data-page-field]")) {
    bindPageField(input);
  }
  root.addEventListener("blocks:comment", (event) => {
    openBlockComments(event.detail.blockId, event.detail.button);
  });
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-close-block-comments]")) {
      closeBlockComments();
      return;
    }
    const popover = root.querySelector("[data-block-comment-popover]");
    if (!popover || popover.hidden) return;
    if (!event.target.closest("[data-block-comment-popover]") && !event.target.closest("[data-block-comment]")) {
      closeBlockComments();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const popover = root.querySelector("[data-block-comment-popover]");
    if (!popover || popover.hidden) return;
    const focusTarget = activeCommentButton;
    closeBlockComments();
    focusTarget?.focus();
  });
  window.addEventListener("resize", () => {
    const popover = root.querySelector("[data-block-comment-popover]");
    if (popover && !popover.hidden && activeCommentButton) {
      positionBlockPopover(popover, activeCommentButton);
    }
  });
  const editorUrl = root.dataset.blocksEditorUrl;
  if (editorUrl) {
    import(editorUrl).then((module) => {
      module.initBlockEditors(root);
    }).catch(() => {
      status(t("pages.editor_load_failed"));
    });
  }
}
