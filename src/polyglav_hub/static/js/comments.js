import { loadMessages, t } from "./i18n.js";

await loadMessages("en");

const draftFiles = new WeakMap();

async function request(panel, method, path, body, csrf) {
  const response = await fetch(`/api/v1/apps/${panel.dataset.appId}${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload?.error?.message || t("comments.request_failed"));
  }
  return response.json();
}

function status(panel, message) {
  const node = panel.querySelector("[data-comments-status]");
  if (node) node.textContent = message;
}

function resize(textarea) {
  if (!textarea) return;
  textarea.style.height = "auto";
  textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`;
}

function filesFor(form) {
  return draftFiles.get(form) || [];
}

function syncComposer(form) {
  const textarea = form.querySelector("[data-comment-input]");
  const send = form.querySelector("[data-comment-send]");
  const chips = form.querySelector("[data-comment-chips]");
  const files = filesFor(form);
  const hasContent = Boolean(textarea?.value.trim()) || files.length > 0;
  form.classList.toggle("has-content", hasContent);
  if (send) send.disabled = !hasContent;
  if (chips) {
    chips.hidden = files.length === 0;
    chips.replaceChildren();
    files.forEach((file, index) => {
      const chip = document.createElement("span");
      chip.className = "comment-chip";
      const name = document.createElement("span");
      name.textContent = file.name;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "comment-chip-remove";
      remove.dataset.removeCommentFile = String(index);
      remove.setAttribute("aria-label", t("comments.remove_attachment", "Remove {name}", { name: file.name }));
      remove.textContent = "×";
      chip.append(name, remove);
      chips.append(chip);
    });
  }
  resize(textarea);
}

function selectReply(panel, reply) {
  const form = panel.querySelector("[data-comment-form]");
  const replyId = form?.querySelector("[data-comment-reply-id]");
  const target = form?.querySelector("[data-comment-reply-target]");
  const label = form?.querySelector("[data-comment-reply-label]");
  const textarea = form?.querySelector("[data-comment-input]");
  if (!form || !replyId || !target || !label || !textarea) return;
  const id = reply?.dataset.replyId || "";
  const author = reply?.dataset.replyAuthor || "";
  replyId.value = id;
  target.hidden = !id;
  label.textContent = id
    ? t("comments.replying_to", "Replying to {name}", { name: author })
    : "";
  for (const button of panel.querySelectorAll("[data-comment-reply]")) {
    button.setAttribute("aria-pressed", String(button.dataset.replyId === id));
  }
  if (id) {
    const mention = author ? `@${author} ` : "";
    if (mention && !textarea.value.trim()) {
      textarea.value = mention;
    } else if (mention && !textarea.value.includes(mention.trim())) {
      textarea.value = `${mention}${textarea.value}`;
    }
    syncComposer(form);
    const caret = textarea.value.length;
    textarea.setSelectionRange(caret, caret);
  }
  textarea.focus();
  form.scrollIntoView({
    block: "nearest",
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
  });
}

async function uploadAttachments(panel, form, csrf) {
  const ids = [];
  for (const file of filesFor(form)) {
    const data = new FormData();
    data.append("file", file);
    const upload = await fetch(`/api/v1/apps/${panel.dataset.appId}/files`, {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
      body: data,
    });
    const payload = await upload.json().catch(() => ({}));
    if (!upload.ok) throw new Error(payload?.error?.message || t("comments.upload_failed"));
    ids.push(payload.data.file.id);
  }
  return ids;
}

document.addEventListener("input", (event) => {
  const textarea = event.target.closest?.("[data-comment-input]");
  if (!textarea) return;
  resize(textarea);
  const form = textarea.closest("[data-comment-form]");
  if (form) syncComposer(form);
});

document.addEventListener("keydown", (event) => {
  const textarea = event.target.closest?.("[data-comment-input]");
  if (!textarea || event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  textarea.closest("form")?.requestSubmit();
});

document.addEventListener("click", async (event) => {
  const form = event.target.closest("[data-comment-form]");
  if (form) {
    const attach = event.target.closest("[data-comment-attach]");
    if (attach) {
      form.querySelector("[data-comment-file]")?.click();
      return;
    }
    const removeFile = event.target.closest("[data-remove-comment-file]");
    if (removeFile) {
      const files = filesFor(form).slice();
      files.splice(Number(removeFile.dataset.removeCommentFile), 1);
      draftFiles.set(form, files);
      syncComposer(form);
      return;
    }
    const mention = event.target.closest("[data-mention-value]");
    if (mention) {
      event.preventDefault();
      const textarea = form.querySelector("[data-comment-input]");
      if (!textarea) return;
      const start = textarea.selectionStart;
      const end = textarea.selectionEnd;
      const before = textarea.value.slice(0, start);
      const after = textarea.value.slice(end);
      const spacer = before && !/\s$/.test(before) ? " " : "";
      const value = mention.dataset.mentionValue || "";
      textarea.value = `${before}${spacer}${value} ${after}`;
      const caret = (before + spacer + value + " ").length;
      textarea.setSelectionRange(caret, caret);
      const popover = mention.closest("details[data-popover]");
      if (popover) popover.open = false;
      syncComposer(form);
      textarea.focus();
      return;
    }
  }
});

document.addEventListener("click", (event) => {
  const reply = event.target.closest("[data-comment-reply]");
  const cancel = event.target.closest("[data-comment-reply-cancel]");
  if (!reply && !cancel) return;
  const panel = event.target.closest("[data-comments-panel]");
  if (!panel) return;
  event.preventDefault();
  selectReply(panel, cancel ? null : reply);
});

document.addEventListener("change", (event) => {
  const input = event.target.closest?.("[data-comment-file]");
  if (!input) return;
  const form = input.closest("[data-comment-form]");
  if (!form) return;
  draftFiles.set(form, filesFor(form).concat(Array.from(input.files || [])));
  input.value = "";
  syncComposer(form);
  form.querySelector("[data-comment-input]")?.focus();
});

document.addEventListener("submit", async (event) => {
  const editForm = event.target.closest("[data-comment-edit-form]");
  const form = event.target.closest("[data-comment-form]");
  if (!editForm && !form) return;
  event.preventDefault();
  const panel = (editForm || form).closest("[data-comments-panel]");
  const csrf = (editForm || form).querySelector('input[name="_csrf"]')?.value || "";
  try {
    if (editForm) {
      const article = editForm.closest("[data-comment-id]");
      await request(
        panel,
        "PATCH",
        `/comments/${article.dataset.commentId}`,
        { body: editForm.querySelector('textarea[name="body"]').value },
        csrf,
      );
      status(panel, t("comments.updated"));
      window.location.reload();
      return;
    }
    const attachmentIds = await uploadAttachments(panel, form, csrf);
    const parentId = form.querySelector("[data-comment-reply-id]")?.value || "";
    const body = {
      target_type: panel.dataset.targetType,
      target_id: panel.dataset.targetId,
      body: form.querySelector("[data-comment-input]").value,
      attachment_ids: attachmentIds,
    };
    if (parentId) body.parent_id = parentId;
    await request(panel, "POST", "/comments", body, csrf);
    status(panel, t(parentId ? "comments.reply_added" : "comments.added"));
    window.location.reload();
  } catch (error) {
    status(panel, error.message);
  }
});

document.addEventListener("click", async (event) => {
  const panel = event.target.closest("[data-comments-panel]");
  if (!panel) return;
  const article = event.target.closest("[data-comment-id]");
  if (!article) return;
  const commentId = article.dataset.commentId;
  const csrf = panel.querySelector('input[name="_csrf"]')?.value || "";
  const editForm = article.querySelector(":scope > [data-comment-edit-form]");
  try {
    const editToggle = event.target.closest("[data-comment-edit-toggle]");
    if (editToggle && editForm) {
      editForm.hidden = !editForm.hidden;
      editToggle.setAttribute("aria-expanded", String(!editForm.hidden));
      if (!editForm.hidden) editForm.querySelector("textarea")?.focus();
      return;
    }
    if (event.target.closest("[data-comment-edit-cancel]") && editForm) {
      editForm.hidden = true;
      article.querySelector("[data-comment-edit-toggle]")?.setAttribute("aria-expanded", "false");
      article.querySelector("[data-comment-edit-toggle]")?.focus();
      return;
    }
    if (event.target.closest("[data-comment-resolve]")) {
      const button = event.target.closest("[data-comment-resolve]");
      await request(
        panel,
        "POST",
        `/comments/${commentId}/resolve`,
        { resolved: button.dataset.resolved === "true" },
        csrf,
      );
      status(panel, t("comments.state_updated"));
      window.location.reload();
    } else if (event.target.closest("[data-comment-delete]")) {
      await request(panel, "DELETE", `/comments/${commentId}`, undefined, csrf);
      status(panel, t("comments.deleted"));
      window.location.reload();
    } else if (event.target.closest("[data-comment-detach]")) {
      const fileId = event.target.closest("[data-comment-detach]").dataset.commentDetach;
      await request(panel, "DELETE", `/comments/${commentId}/attachments/${fileId}`, undefined, csrf);
      status(panel, t("comments.attachment_removed"));
      window.location.reload();
    }
  } catch (error) {
    status(panel, error.message);
  }
});
