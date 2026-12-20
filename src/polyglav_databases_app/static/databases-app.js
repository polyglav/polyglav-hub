import { loadMessages, t } from "/static/js/i18n.js";

await loadMessages("en");

function jsonScript(root, selector) {
  const node = root?.querySelector(selector);
  if (!node) return null;
  try {
    return JSON.parse(node.textContent || "");
  } catch (error) {
    return null;
  }
}

async function dbRequest(appId, path, method, body, csrf) {
  const response = await fetch(`/api/v1/apps/${appId}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload?.error?.message || t("databases.request_failed"));
  }
  return payload;
}

function initViewControls(root) {
  if (!root || root.dataset.controlsBound === "true") return;
  root.dataset.controlsBound = "true";
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const viewId = root.dataset.viewId;
  const csrf = root.dataset.csrf || "";
  const config = jsonScript(root, "script[data-view-config]") || {};
  const operators = jsonScript(root, "script[data-filter-operators]") || {};

  async function patchView(patch, statusMessage = t("databases.view_updated")) {
    await dbRequest(
      appId,
      `/databases/${databaseId}/views/${viewId}`,
      "PATCH",
      { config: patch },
      csrf,
    );
    window.location.reload();
  }

  for (const button of root.querySelectorAll("[data-open-mode-choice]")) {
    button.addEventListener("click", async () => {
      try {
        await patchView({ open_mode: button.dataset.openModeChoice });
      } catch (error) {
        window.alert(error.message);
      }
    });
  }

  const filterForm = root.querySelector("[data-filter-form]");
  const filterField = root.querySelector("[data-filter-field]");
  const filterOperator = root.querySelector("[data-filter-operator]");
  const filterValue = root.querySelector("[data-filter-value]");

  function populateOperators() {
    if (!filterField || !filterOperator) return;
    const type = filterField.selectedOptions?.[0]?.dataset.fieldType || "text";
    const options = operators[type] || [["is", "is"]];
    filterOperator.replaceChildren();
    for (const [value, label] of options) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      filterOperator.append(option);
    }
  }
  filterField?.addEventListener("change", populateOperators);
  populateOperators();

  function parseFilterValue(field, operator) {
    if (operator === "is_empty" || operator === "is_not_empty") return null;
    const raw = filterValue?.value || "";
    const type = filterField?.selectedOptions?.[0]?.dataset.fieldType || "text";
    filterValue.disabled = ["is_empty", "is_not_empty"].includes(operator);
    if (type === "number") {
      const number = Number(raw);
      if (!Number.isFinite(number)) throw new Error(t("databases.enter_number"));
      return number;
    }
    if (type === "checkbox") {
      return ["true", "1", "yes", "checked"].includes(raw.trim().toLowerCase());
    }
    if (type === "page_reference") {
      try {
        const parsed = JSON.parse(raw);
        if (!parsed || !parsed.app_id || !parsed.page_id) throw new Error();
        return { app_id: String(parsed.app_id), page_id: String(parsed.page_id) };
      } catch (error) {
        throw new Error(t("databases.enter_page_json"));
      }
    }
    return raw;
  }
  filterOperator?.addEventListener("change", () => {
    if (filterValue) filterValue.disabled = ["is_empty", "is_not_empty"].includes(filterOperator.value);
  });

  filterForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const field = filterField?.value || "title";
      const operator = filterOperator?.value || "is";
      const value = parseFilterValue(field, operator);
      const filters = Array.isArray(config.filters) ? config.filters.slice() : [];
      filters.push({ field, operator, value });
      await patchView({ filters });
    } catch (error) {
      window.alert(error.message);
    }
  });

  for (const button of root.querySelectorAll("[data-filter-remove]")) {
    button.addEventListener("click", async () => {
      const filters = Array.isArray(config.filters) ? config.filters.slice() : [];
      filters.splice(Number(button.dataset.filterRemove), 1);
      try {
        await patchView({ filters });
      } catch (error) {
        window.alert(error.message);
      }
    });
  }

  const sortForm = root.querySelector("[data-sort-form]");
  sortForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const field = root.querySelector("[data-sort-field]")?.value || "title";
      const direction = root.querySelector("[data-sort-direction]")?.value || "asc";
      const sorts = Array.isArray(config.sorts) ? config.sorts.slice() : [];
      sorts.push({ field, direction });
      await patchView({ sorts });
    } catch (error) {
      window.alert(error.message);
    }
  });
  for (const button of root.querySelectorAll("[data-sort-remove]")) {
    button.addEventListener("click", async () => {
      const sorts = Array.isArray(config.sorts) ? config.sorts.slice() : [];
      sorts.splice(Number(button.dataset.sortRemove), 1);
      try {
        await patchView({ sorts });
      } catch (error) {
        window.alert(error.message);
      }
    });
  }
}

function fieldGroupValue(group) {
  const type = group.dataset.fieldType || "text";
  if (type === "checkbox") {
    return Boolean(group.querySelector("[data-record-checkbox]")?.checked);
  }
  if (type === "multi_select") {
    return Array.from(group.querySelectorAll("[data-record-option]:checked")).map(
      (input) => input.value,
    );
  }
  if (type === "relation") {
    if (group.dataset.multiple === "1") {
      return Array.from(group.querySelectorAll("[data-record-option]:checked")).map(
        (input) => input.value,
      );
    }
    const value = group.querySelector("[data-record-input]")?.value || "";
    return value ? [value] : [];
  }
  if (type === "page_reference") {
    if (group.dataset.multiple === "1") {
      return Array.from(group.querySelectorAll("[data-record-page-option]:checked")).map(
        (input) => ({ app_id: input.dataset.pageApp, page_id: input.dataset.pagePage }),
      );
    }
    const select = group.querySelector("[data-page-select]");
    const option = select?.selectedOptions?.[0];
    if (!option?.value) return [];
    return [{ app_id: option.dataset.pageApp, page_id: option.dataset.pagePage }];
  }
  if (type === "number") {
    const value = group.querySelector("[data-record-input]")?.value ?? "";
    return value === "" ? null : Number(value);
  }
  return group.querySelector("[data-record-input]")?.value ?? "";
}

function initRecordEditors() {
  for (const root of document.querySelectorAll("[data-record-editor]")) {
    if (root.dataset.editorBound === "true") continue;
    root.dataset.editorBound = "true";
    const appId = root.dataset.appId;
    const databaseId = root.dataset.databaseId;
    const recordId = root.dataset.recordId;
    const viewId = root.dataset.viewId;
    const openMode = root.dataset.openMode;
    const isNew = root.dataset.isNew === "1";
    const csrf = root.dataset.csrf || "";
    const slug = root.dataset.slug;
    const form = root.querySelector("[data-record-form]");
    const status = root.querySelector("[data-record-status]");
    const titleInput = root.querySelector('[data-record-field="title"]');
    if (titleInput) titleInput.dataset.initial = titleInput.value;
    const say = (message) => {
      if (status) status.textContent = message;
    };

    root.addEventListener("input", (event) => {
      const group = event.target.closest("[data-record-field-group]");
      if (group) group.dataset.dirty = "1";
      say(t("databases.unsaved"));
    });
    root.addEventListener("change", (event) => {
      const group = event.target.closest("[data-record-field-group]");
      if (group) group.dataset.dirty = "1";
      say(t("databases.unsaved"));
    });

    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const title = titleInput?.value.trim() || "";
      if (!title) {
        say(t("databases.title_required"));
        titleInput?.focus();
        return;
      }
      const values = {};
      for (const group of root.querySelectorAll("[data-record-field-group]")) {
        const key = group.dataset.fieldKey;
        if (!key) continue;
        if (!isNew && group.dataset.dirty !== "1") continue;
        values[key] = fieldGroupValue(group);
      }
      const titleChanged = titleInput && titleInput.value !== titleInput.dataset.initial;
      if (!isNew && !titleChanged && Object.keys(values).length === 0) {
        say(t("databases.no_changes"));
        return;
      }
      const payload = isNew ? { title, values } : { values };
      if (isNew || titleChanged) payload.title = title;
      say(t("databases.saving"));
      try {
        const result = isNew
          ? await dbRequest(appId, `/databases/${databaseId}/records`, "POST", payload, csrf)
          : await dbRequest(appId, `/records/${recordId}`, "PATCH", payload, csrf);
        const saved = result.data.record;
        say(t("databases.saved"));
        if (isNew) {
          if (openMode === "full") {
            window.location.href = `/a/${slug}/databases/${databaseId}/records/${saved.id}`;
          } else {
            window.location.href = `/a/${slug}/databases/${databaseId}?view=${viewId}&record=${saved.id}`;
          }
        } else {
          window.location.reload();
        }
      } catch (error) {
        say(error.message);
      }
    });

    root.querySelector("[data-record-delete]")?.addEventListener("click", async () => {
      if (!recordId) return;
      if (!window.confirm(t("databases.delete_record_confirm"))) return;
      try {
        await dbRequest(appId, `/records/${recordId}`, "DELETE", undefined, csrf);
        window.location.href = `/a/${slug}/databases/${databaseId}?view=${viewId}`;
      } catch (error) {
        say(error.message);
      }
    });
  }
}

function initDatabaseHeader(root) {
  if (!root) return;
  const titleInput = root.querySelector('[data-database-field="title"]');
  const titleTrigger = root.querySelector("[data-database-title-trigger]");
  const iconSelect = root.querySelector('[data-database-field="icon"]');
  if (!titleInput && !iconSelect) return;
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const csrf = root.dataset.csrf || "";
  const slug = root.dataset.slug || "";
  const status = root.querySelector("[data-database-status]");
  const say = (message) => {
    if (status) status.textContent = message;
  };
  if (titleInput) titleInput.dataset.previous = titleInput.value;
  let saveChain = Promise.resolve();

  function showTitleEditor() {
    if (!titleInput || !titleTrigger) return;
    titleTrigger.hidden = true;
    titleTrigger.setAttribute("aria-expanded", "true");
    titleInput.hidden = false;
    titleInput.focus();
    titleInput.select();
  }

  function showTitleDisplay(focusTrigger = false) {
    if (titleInput) titleInput.hidden = true;
    if (!titleTrigger) return;
    titleTrigger.textContent = titleInput?.dataset.previous || titleInput?.value || titleTrigger.textContent;
    titleTrigger.hidden = false;
    titleTrigger.setAttribute("aria-expanded", "false");
    if (focusTrigger) titleTrigger.focus();
  }

  async function saveField(field, value) {
    if (field === "title" && !value.trim()) {
      if (titleInput) titleInput.value = titleInput.dataset.previous || "";
      say(t("databases.title_required"));
      return;
    }
    if (field === "title" && value === (titleInput?.dataset.previous || "")) return;
    say(t("databases.saving"));
    saveChain = saveChain.then(async () => {
      try {
        const result = await dbRequest(
          appId,
          `/databases/${databaseId}`,
          "PATCH",
          { [field]: value },
          csrf,
        );
        const database = result.data.database || {};
        if (field === "title") {
          const nextTitle = database.title || value;
          if (titleInput) {
            titleInput.value = nextTitle;
            titleInput.dataset.previous = nextTitle;
          }
          if (titleTrigger) titleTrigger.textContent = nextTitle;
          const link = document.querySelector(
            `.db-sidebar a[href="/a/${slug}/databases/${databaseId}"] span:last-child`,
          );
          if (link) link.textContent = nextTitle;
          const crumbs = document.querySelector("#breadcrumbs");
          if (crumbs) {
            const parts = crumbs.querySelectorAll("span");
            const last = parts[parts.length - 1];
            if (last && !last.classList.contains("breadcrumb-sep")) last.textContent = nextTitle;
          }
          document.title = `${nextTitle} - ${root.dataset.appName || ""}`;
        }
        say(t("databases.saved"));
      } catch (error) {
        if (field === "title" && titleInput) {
          titleInput.value = titleInput.dataset.previous || "";
        }
        say(error.message);
      }
    });
    return saveChain;
  }

  if (titleInput) {
    titleTrigger?.addEventListener("click", showTitleEditor);
    titleInput.addEventListener("blur", async () => {
      if (titleInput.hidden) return;
      const value = titleInput.value.trim();
      if (!value) {
        titleInput.value = titleInput.dataset.previous || "";
        say(t("databases.title_required"));
        showTitleDisplay();
        return;
      }
      if (value !== (titleInput.dataset.previous || "")) {
        await saveField("title", value);
      }
      showTitleDisplay();
    });
    titleInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        titleInput.blur();
      } else if (event.key === "Escape") {
        event.preventDefault();
        titleInput.value = titleInput.dataset.previous || "";
        showTitleDisplay(true);
      }
    });
  }
  if (iconSelect) {
    iconSelect.addEventListener("change", () => saveField("icon", iconSelect.value));
  }
  if (new URLSearchParams(window.location.search).has("new") && titleInput) {
    titleInput.focus();
    titleInput.select();
  }
}

function initDatabaseQuickForms(root) {
  if (!root) return;
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const slug = root.dataset.slug || "";
  const csrf = root.dataset.csrf || "";
  const viewForm = root.querySelector("[data-view-quick-form]");
  viewForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = viewForm.querySelector('input[name="name"]')?.value.trim() || "";
    const type = viewForm.querySelector('select[name="type"]')?.value || "table";
    if (!name) return;
    try {
      const result = await dbRequest(
        appId,
        `/databases/${databaseId}/views`,
        "POST",
        { name, type, config: {} },
        csrf,
      );
      const view = result.data.view;
      window.location.href = `/a/${slug}/databases/${databaseId}?view=${view.id}`;
    } catch (error) {
      window.alert(error.message);
    }
  });
  const columnForm = root.querySelector("[data-column-quick-form]");
  columnForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = columnForm.querySelector('input[name="name"]')?.value.trim() || "";
    const type = columnForm.querySelector('select[name="type"]')?.value || "text";
    if (!name) return;
    try {
      await dbRequest(
        appId,
        `/databases/${databaseId}/attributes`,
        "POST",
        { name, type, config: {} },
        csrf,
      );
      window.location.reload();
    } catch (error) {
      window.alert(error.message);
    }
  });
}

const appRoot = document.querySelector("[data-db-app]");
initDatabaseHeader(appRoot);
initViewControls(appRoot);
initDatabaseQuickForms(appRoot);
initRecordEditors();
