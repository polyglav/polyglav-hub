import { loadMessages, t } from "/static/js/i18n.js";

await loadMessages("en");

const popover = document.createElement("div");
popover.className = "card popover-menu projects-task-suggestion";
popover.hidden = true;
popover.setAttribute("role", "dialog");
popover.setAttribute("aria-label", t("projects.task_suggestion"));
document.body.append(popover);
let activeElement = null;

function closeSuggestion(restoreFocus = false) {
  popover.hidden = true;
  popover.replaceChildren();
  if (restoreFocus && activeElement) {
    const button = activeElement.querySelector("[data-block-menu]");
    button?.focus();
  }
  activeElement = null;
}

function positionSuggestion(element) {
  const rect = element.getBoundingClientRect();
  const width = Math.min(320, window.innerWidth - 24);
  popover.style.left = `${Math.max(12, Math.min(rect.left, window.innerWidth - width - 12))}px`;
  popover.style.top = `${Math.min(window.innerHeight - 180, rect.bottom + 8)}px`;
}

async function request(method, path, body) {
  const project = document.querySelector(".projects-project");
  const appId = project?.dataset.appId || "";
  const csrf = project?.dataset.csrf || "";
  const response = await fetch(`/api/v1/apps/${appId}${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload?.error?.message || t("projects.request_failed"));
  return payload;
}

function addButton(label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", handler);
  popover.append(button);
  return button;
}

async function createOrLink(projectId, blockId, taskId, linkKind = "reference") {
  const protocolId = document.querySelector(".projects-project")?.dataset.protocolId || "";
  const result = await request("POST", "/projects/task-blocks", {
    project_id: projectId,
    block_id: blockId,
    ...(taskId ? { task_id: taskId } : {}),
    link_kind: linkKind,
    ...(protocolId ? { protocol_id: protocolId } : {}),
  });
  if (activeElement) activeElement.dataset.linkedTaskId = result.data.task.id;
  closeSuggestion();
}

async function openSuggestion(element, block) {
  const project = document.querySelector(".projects-project");
  if (!project || project.dataset.taskLookup !== "1") return;
  const projectId = project.dataset.projectId;
  const title = String(block.text || "").trim();
  if (!title) return;
  if (activeElement && activeElement !== element) closeSuggestion();
  activeElement = element;
  popover.replaceChildren();
  const heading = document.createElement("p");
  heading.className = "menu-label";
  heading.textContent = t("projects.task_suggestion");
  popover.append(heading);
  try {
    const query = new URLSearchParams({ project_id: projectId, q: title });
    const result = await request("GET", `/projects/tasks/lookup?${query}`);
    for (const task of result.data.tasks) {
      const row = document.createElement("div");
      row.className = "row projects-task-suggestion-row";
      const link = document.createElement("button");
      link.type = "button";
      link.textContent = task.title;
      link.addEventListener("click", () => {
        createOrLink(projectId, block.id, task.id).catch(() => closeSuggestion());
      });
      const checklist = document.createElement("button");
      checklist.type = "button";
      checklist.textContent = `+ ${t("projects.add_checklist")}`;
      checklist.title = t("projects.add_checklist");
      checklist.addEventListener("click", () => {
        createOrLink(projectId, block.id, task.id, "checklist").catch(() => closeSuggestion());
      });
      row.append(link, checklist);
      popover.append(row);
    }
  } catch (error) {
    // Keep creation and ignore available when lookup fails.
  }
  addButton(t("projects.create_task"), () => {
    createOrLink(projectId, block.id, null).catch(() => closeSuggestion());
  });
  addButton(t("projects.ignore"), () => closeSuggestion(true));
  popover.hidden = false;
  positionSuggestion(element);
}

document.addEventListener("blocks:task-toggled", async (event) => {
  const { block, checked } = event.detail || {};
  if (!block?.id) return;
  try {
    const result = await request("GET", `/projects/task-blocks/${encodeURIComponent(block.id)}`);
    const link = result.data.link;
    if (!link || link.link_kind !== "reference") return;
    await request("PUT", `/projects/tasks/${link.task_id}/status`, {
      status: checked ? "finished" : "open",
    });
  } catch (error) {
    // The block toggle remains saved even when the task link is unavailable.
  }
});

document.addEventListener("blocks:created", (event) => {
  const { block, element } = event.detail || {};
  if (block?.type === "task" && element) openSuggestion(element, block);
});

document.addEventListener("click", (event) => {
  if (popover.hidden) return;
  if (!popover.contains(event.target) && !event.target.closest("[data-block-id]")) closeSuggestion();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !popover.hidden) closeSuggestion(true);
});

const accessSection = document.querySelector("#project-access");
if (accessSection && window.location.hash === "#project-access") accessSection.focus();

const projectRoot = document.querySelector(".projects-project");
if (projectRoot?.dataset.blocksEditorUrl) {
  import(projectRoot.dataset.blocksEditorUrl)
    .then((module) => module.initBlockEditors())
    .catch(() => {});
}
