async function request(panel, method, path, body, csrf) {
  const response = await fetch(`/api/v1/apps/${panel.dataset.appId}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload?.error?.message || "Comment request failed");
  }
  return response.json();
}

document.addEventListener("submit", async (event) => {
  const form = event.target.closest("[data-comment-form]");
  if (!form) return;
  event.preventDefault();
  const panel = form.closest("[data-comments-panel]");
  const csrf = form.querySelector('input[name="_csrf"]')?.value || "";
  try {
    let attachmentIds = [];
    const fileInput = form.querySelector('input[type="file"]');
    if (fileInput?.files?.[0]) {
      const data = new FormData();
      data.append("file", fileInput.files[0]);
      const upload = await fetch(`/api/v1/apps/${panel.dataset.appId}/files`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: data,
      });
      if (!upload.ok) throw new Error("Attachment upload failed");
      const payload = await upload.json();
      attachmentIds = [payload.data.file.id];
    }
    await request(
      panel,
      "POST",
      "/comments",
      {
        target_type: panel.dataset.targetType,
        target_id: panel.dataset.targetId,
        body: form.querySelector('textarea[name="body"]').value,
        attachment_ids: attachmentIds,
      },
      csrf,
    );
    window.location.reload();
  } catch (error) {
    window.alert(error.message);
  }
});

document.addEventListener("click", async (event) => {
  const panel = event.target.closest("[data-comments-panel]");
  if (!panel) return;
  const article = event.target.closest("[data-comment-id]");
  if (!article) return;
  const commentId = article.dataset.commentId;
  const csrf = panel.querySelector('input[name="_csrf"]')?.value || "";
  try {
    if (event.target.closest("[data-comment-resolve]")) {
      const button = event.target.closest("[data-comment-resolve]");
      await request(
        panel,
        "POST",
        `/comments/${commentId}/resolve`,
        { resolved: button.dataset.resolved === "true" },
        csrf,
      );
      window.location.reload();
    } else if (event.target.closest("[data-comment-delete]")) {
      await request(panel, "DELETE", `/comments/${commentId}`, undefined, csrf);
      window.location.reload();
    }
  } catch (error) {
    window.alert(error.message);
  }
});
