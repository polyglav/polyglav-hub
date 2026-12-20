import { loadMessages, t } from "/static/js/i18n.js";
import { initInlineTitle } from "/static/js/inline-title.js";
import { showToast } from "/static/js/toast.js";
import { attributePayload, bindAttributeForm, populateAttributeForm } from "./databases-fields.js";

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
  const filterError = root.querySelector("[data-filter-error]");
  const sortError = root.querySelector("[data-sort-error]");

  const setError = (node, message) => {
    if (!node) return;
    node.textContent = message || "";
    node.hidden = !message;
  };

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
        showToast(error.message);
      }
    });
  }

  const filterForm = root.querySelector("[data-filter-form]");
  const filterField = root.querySelector("[data-filter-field]");
  const filterOperator = root.querySelector("[data-filter-operator]");
  const filterValue = root.querySelector("[data-filter-value]");
  filterForm?.addEventListener("input", () => setError(filterError, ""));
  filterForm?.addEventListener("change", () => setError(filterError, ""));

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
    setError(filterError, "");
    try {
      const field = filterField?.value || "title";
      const operator = filterOperator?.value || "is";
      const value = parseFilterValue(field, operator);
      const filters = Array.isArray(config.filters) ? config.filters.slice() : [];
      filters.push({ field, operator, value });
      await patchView({ filters });
    } catch (error) {
      setError(filterError, error.message);
    }
  });

  for (const button of root.querySelectorAll("[data-filter-remove]")) {
    button.addEventListener("click", async () => {
      const filters = Array.isArray(config.filters) ? config.filters.slice() : [];
      filters.splice(Number(button.dataset.filterRemove), 1);
      try {
        await patchView({ filters });
      } catch (error) {
        setError(filterError, error.message);
      }
    });
  }

  const sortForm = root.querySelector("[data-sort-form]");
  sortForm?.addEventListener("input", () => setError(sortError, ""));
  sortForm?.addEventListener("change", () => setError(sortError, ""));
  sortForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    setError(sortError, "");
    try {
      const field = root.querySelector("[data-sort-field]")?.value || "title";
      const direction = root.querySelector("[data-sort-direction]")?.value || "asc";
      const sorts = Array.isArray(config.sorts) ? config.sorts.slice() : [];
      sorts.push({ field, direction });
      await patchView({ sorts });
    } catch (error) {
      setError(sortError, error.message);
    }
  });
  for (const button of root.querySelectorAll("[data-sort-remove]")) {
    button.addEventListener("click", async () => {
      const sorts = Array.isArray(config.sorts) ? config.sorts.slice() : [];
      sorts.splice(Number(button.dataset.sortRemove), 1);
      try {
        await patchView({ sorts });
      } catch (error) {
        setError(sortError, error.message);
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
  const titleWrapper = root.querySelector(".inline-title");
  const iconSelect = root.querySelector('[data-database-field="icon"]');
  if (!titleWrapper && !iconSelect) return;
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const csrf = root.dataset.csrf || "";
  const slug = root.dataset.slug || "";
  const status = root.querySelector("[data-database-status]");
  const say = (message) => {
    if (status) status.textContent = message;
  };

  async function saveField(field, value) {
    if (field === "title" && !value.trim()) {
      throw new Error(t("databases.title_required"));
    }
    say(t("databases.saving"));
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
      say(t("databases.saved"));
      return nextTitle;
    }
    say(t("databases.saved"));
    return true;
  }

  initInlineTitle(titleWrapper, {
    requiredMessage: t("databases.title_required"),
    onSave: (value) => saveField("title", value),
    onError: (error) => say(error.message || t("databases.title_required")),
  });
  if (iconSelect) {
    iconSelect.addEventListener("change", async () => {
      try {
        await saveField("icon", iconSelect.value);
      } catch (error) {
        say(error.message);
      }
    });
  }
}

function initQuickPopoverPositioning(root) {
  if (!root) return;
  const popovers = root.querySelectorAll(".db-add-column, .db-view-add, .db-field-manager-popover");
  const position = (details) => {
    if (!details.open) return;
    const summary = details.querySelector(":scope > summary");
    const menu = details.querySelector(":scope > .popover-menu");
    if (!summary || !menu) return;
    const rect = summary.getBoundingClientRect();
    const menuWidth = menu.offsetWidth || 240;
    const menuHeight = menu.offsetHeight || 0;
    const gap = 6;
    const rightAligned = details.classList.contains("db-field-manager-popover");
    const preferredLeft = rightAligned ? rect.right - menuWidth : rect.left;
    const left = Math.min(Math.max(8, preferredLeft), window.innerWidth - Math.min(menuWidth, window.innerWidth - 16) - 8);
    const below = rect.bottom + gap;
    const top = Math.min(Math.max(8, below), Math.max(8, window.innerHeight - Math.min(menuHeight, window.innerHeight - 16) - 8));
    menu.style.position = "fixed";
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    menu.style.right = "auto";
  };
  for (const details of popovers) {
    details.addEventListener("toggle", () => position(details));
  }
  const reposition = () => {
    for (const details of popovers) position(details);
  };
  window.addEventListener("resize", reposition);
  document.addEventListener("scroll", reposition, true);
}

function clearQuickFormError(form) {
  const errorNode = form.querySelector("[data-quick-form-error]");
  if (!errorNode) return;
  errorNode.textContent = "";
  errorNode.hidden = true;
}

function showQuickFormError(form, message) {
  const errorNode = form.querySelector("[data-quick-form-error]");
  if (!errorNode) return;
  errorNode.textContent = message;
  errorNode.hidden = false;
}

function syncQuickConfig(form, selector, dataKey, type) {
  for (const node of form.querySelectorAll(selector)) {
    const values = (node.dataset[dataKey] || "").split(" ").filter(Boolean);
    node.hidden = !values.includes(type);
  }
}

function columnQuickPayload(form) {
  const type = form.querySelector("[data-column-quick-type]")?.value || "text";
  const name = form.querySelector('input[name="name"]')?.value.trim() || "";
  const config = {};
  if (["select", "multi_select"].includes(type)) {
    config.options = (form.querySelector('textarea[name="options"]')?.value || "")
      .split(/[\n,]+/)
      .map((item) => item.trim())
      .filter(Boolean);
  } else if (type === "relation") {
    config.database_id = form.querySelector('select[name="database_id"]')?.value || "";
    config.multiple = Boolean(form.querySelector('input[name="multiple"]')?.checked);
  } else if (type === "page_reference") {
    config.multiple = Boolean(form.querySelector('input[name="multiple"]')?.checked);
  }
  return { name, type, config };
}

function viewQuickConfig(form) {
  const type = form.querySelector("[data-view-quick-type]")?.value || "table";
  const config = {};
  if (type === "board") {
    const groupBy = form.querySelector('select[name="group_by"]')?.value || "";
    if (!groupBy) throw new Error(t("databases.group_field_required"));
    config.group_by = groupBy;
  } else if (type === "calendar") {
    const dateField = form.querySelector('select[name="date_field"]')?.value || "";
    if (!dateField) throw new Error(t("databases.date_field_required"));
    config.date_field = dateField;
  }
  return config;
}

function initDatabaseQuickForms(root) {
  if (!root) return;
  initQuickPopoverPositioning(root);
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const viewId = root.dataset.viewId;
  const slug = root.dataset.slug || "";
  const csrf = root.dataset.csrf || "";
  const viewForm = root.querySelector("[data-view-quick-form]");
  const viewType = viewForm?.querySelector("[data-view-quick-type]");
  const syncView = () => {
    if (!viewForm) return;
    syncQuickConfig(viewForm, "[data-view-quick-config]", "viewQuickConfig", viewType?.value || "table");
  };
  viewType?.addEventListener("change", syncView);
  syncView();
  viewForm?.addEventListener("input", () => clearQuickFormError(viewForm));
  viewForm?.addEventListener("change", () => clearQuickFormError(viewForm));
  viewForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearQuickFormError(viewForm);
    const name = viewForm.querySelector('input[name="name"]')?.value.trim() || "";
    const type = viewType?.value || "table";
    if (!name) {
      showQuickFormError(viewForm, t("databases.view_name_required"));
      viewForm.querySelector('input[name="name"]')?.focus();
      return;
    }
    let config = {};
    try {
      config = viewQuickConfig(viewForm);
    } catch (error) {
      showQuickFormError(viewForm, error.message);
      return;
    }
    try {
      const result = await dbRequest(
        appId,
        `/databases/${databaseId}/views`,
        "POST",
        { name, type, config },
        csrf,
      );
      const view = result.data.view;
      window.location.href = `/a/${slug}/databases/${databaseId}?view=${view.id}`;
    } catch (error) {
      showQuickFormError(viewForm, error.message);
    }
  });
  const columnForm = root.querySelector("[data-column-quick-form]");
  const columnType = columnForm?.querySelector("[data-column-quick-type]");
  const syncColumn = () => {
    if (!columnForm) return;
    syncQuickConfig(columnForm, "[data-column-config]", "columnConfig", columnType?.value || "text");
  };
  columnType?.addEventListener("change", syncColumn);
  syncColumn();
  columnForm?.addEventListener("input", () => clearQuickFormError(columnForm));
  columnForm?.addEventListener("change", () => clearQuickFormError(columnForm));
  columnForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearQuickFormError(columnForm);
    const payload = columnQuickPayload(columnForm);
    if (!payload.name) {
      showQuickFormError(columnForm, t("databases.field_name_required"));
      columnForm.querySelector('input[name="name"]')?.focus();
      return;
    }
    try {
      const result = await dbRequest(
        appId,
        `/databases/${databaseId}/attributes`,
        "POST",
        payload,
        csrf,
      );
      const key = result?.data?.attribute?.key;
      if (key) {
        const managerRows = Array.from(root.querySelectorAll(".db-field-row"));
        const order = managerRows.map((row) => row.dataset.fieldKey);
        const visible = managerRows
          .filter((row) => row.dataset.fieldVisible === "1")
          .map((row) => row.dataset.fieldKey);
        if (!order.includes(key)) order.push(key);
        if (!visible.includes(key)) visible.push(key);
        await dbRequest(
          appId,
          `/databases/${databaseId}/views/${viewId}`,
          "PATCH",
          { config: { fields: ["title", ...visible], field_order: order } },
          csrf,
        );
      }
      window.location.reload();
    } catch (error) {
      showQuickFormError(columnForm, error.message);
    }
  });
}

function initFieldManager(root) {
  if (!root) return;
  const details = root.querySelector(".db-field-manager-popover");
  const list = details?.querySelector("[data-field-list]");
  if (!details || !list) return;
  const listView = details.querySelector("[data-field-list-view]");
  const form = details.querySelector("[data-field-edit-form]");
  const errorNode = details.querySelector("[data-field-manager-error]");
  const appId = root.dataset.appId;
  const databaseId = root.dataset.databaseId;
  const viewId = root.dataset.viewId;
  const csrf = root.dataset.csrf || "";
  let dragRow = null;

  const sayError = (message) => {
    if (!errorNode) return;
    errorNode.textContent = message || "";
    errorNode.hidden = !message;
  };
  const rows = () => Array.from(list.querySelectorAll("[data-field-key]"));
  const rowKeys = () => rows().map((row) => row.dataset.fieldKey);
  const visibleKeys = () => rows()
    .filter((row) => row.dataset.fieldVisible === "1")
    .map((row) => row.dataset.fieldKey);
  const syncTableVisibility = () => {
    const visible = new Set(["title", ...visibleKeys()]);
    for (const cell of root.querySelectorAll(".db-table thead th[data-field-key], .db-table tbody td[data-field-key]")) {
      cell.hidden = !visible.has(cell.dataset.fieldKey);
    }
  };
  const syncTableOrder = () => {
    const order = ["title", ...rowKeys()];
    for (const tr of root.querySelectorAll(".db-table tr")) {
      const byKey = new Map();
      for (const cell of tr.querySelectorAll(":scope > [data-field-key]")) byKey.set(cell.dataset.fieldKey, cell);
      const actions = tr.querySelector(":scope > .db-table-actions-cell");
      for (const key of order) {
        const cell = byKey.get(key);
        if (cell) tr.insertBefore(cell, actions || null);
      }
    }
  };
  const saveViewFields = () => dbRequest(
    appId,
    `/databases/${databaseId}/views/${viewId}`,
    "PATCH",
    { config: { fields: ["title", ...visibleKeys()], field_order: rowKeys() } },
    csrf,
  );
  const rollbackOrder = (previousOrder) => {
    const byKey = new Map(rows().map((row) => [row.dataset.fieldKey, row]));
    for (const key of previousOrder) {
      const row = byKey.get(key);
      if (row) list.append(row);
    }
  };
  const clearDropState = () => {
    for (const row of rows()) row.classList.remove("is-dragging", "is-drop-before", "is-drop-after");
  };

  details.addEventListener("toggle", () => {
    if (!details.open) {
      if (form) form.hidden = true;
      if (listView) listView.hidden = false;
    }
    sayError("");
  });

  list.addEventListener("click", (event) => {
    const visibility = event.target.closest("[data-field-visibility]");
    if (!visibility) return;
    const row = visibility.closest("[data-field-key]");
    if (!row) return;
    const key = row.dataset.fieldKey;
    const makeVisible = visibility.getAttribute("aria-pressed") !== "true";
    const nextVisible = rows()
      .filter((item) => (item.dataset.fieldKey === key ? makeVisible : item.dataset.fieldVisible === "1"))
      .map((item) => item.dataset.fieldKey);
    const previousVisible = row.dataset.fieldVisible;
    const applyVisibility = (visible) => {
      row.dataset.fieldVisible = visible ? "1" : "0";
      visibility.setAttribute("aria-pressed", String(visible));
      visibility.setAttribute("aria-label", `${t(visible ? "databases.hide_field" : "databases.show_field")} ${row.dataset.fieldName || ""}`.trim());
      visibility.title = t(visible ? "databases.hide_field" : "databases.show_field");
      for (const node of visibility.querySelectorAll("[data-eye-on]")) node.hidden = !visible;
      for (const node of visibility.querySelectorAll("[data-eye-off]")) node.hidden = visible;
      syncTableVisibility();
    };
    applyVisibility(makeVisible);
    dbRequest(
      appId,
      `/databases/${databaseId}/views/${viewId}`,
      "PATCH",
      { config: { fields: ["title", ...nextVisible], field_order: rowKeys() } },
      csrf,
    ).then(() => sayError("")).catch((error) => {
      applyVisibility(previousVisible === "1");
      sayError(error.message);
    });
  });

  list.addEventListener("dragstart", (event) => {
    const handle = event.target.closest("[data-field-drag]");
    if (!handle) return;
    const row = handle.closest("[data-field-key]");
    if (!row) return;
    dragRow = row;
    row.classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer?.setData("text/plain", row.dataset.fieldKey);
  });
  list.addEventListener("dragover", (event) => {
    if (!dragRow) return;
    const target = event.target.closest("[data-field-key]");
    if (!target || target === dragRow) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    for (const row of rows()) row.classList.remove("is-drop-before", "is-drop-after");
    const rect = target.getBoundingClientRect();
    target.classList.add(event.clientY > rect.top + rect.height / 2 ? "is-drop-after" : "is-drop-before");
  });
  list.addEventListener("drop", async (event) => {
    if (!dragRow) return;
    const target = event.target.closest("[data-field-key]");
    if (!target || target === dragRow) return;
    event.preventDefault();
    const previousOrder = rowKeys();
    const rect = target.getBoundingClientRect();
    list.insertBefore(dragRow, event.clientY > rect.top + rect.height / 2 ? target.nextSibling : target);
    clearDropState();
    dragRow = null;
    syncTableOrder();
    try {
      await saveViewFields();
      sayError("");
    } catch (error) {
      rollbackOrder(previousOrder);
      syncTableOrder();
      sayError(error.message);
    }
  });
  list.addEventListener("dragend", () => {
    dragRow = null;
    clearDropState();
  });
  list.addEventListener("keydown", async (event) => {
    if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
    const handle = event.target.closest("[data-field-drag]");
    if (!handle) return;
    const row = handle.closest("[data-field-key]");
    const sibling = event.key === "ArrowUp" ? row?.previousElementSibling : row?.nextElementSibling;
    if (!row || !sibling) return;
    event.preventDefault();
    const previousOrder = rowKeys();
    list.insertBefore(row, event.key === "ArrowUp" ? sibling : sibling.nextSibling);
    syncTableOrder();
    try {
      await saveViewFields();
      sayError("");
    } catch (error) {
      rollbackOrder(previousOrder);
      syncTableOrder();
      sayError(error.message);
    }
  });

  if (form) {
    bindAttributeForm(form);
    list.addEventListener("click", (event) => {
      const edit = event.target.closest("[data-field-edit]");
      if (!edit) return;
      const row = edit.closest("[data-field-key]");
      if (!row) return;
      let config = {};
      try {
        config = JSON.parse(row.dataset.fieldConfig || "{}");
      } catch (error) {
        config = {};
      }
      populateAttributeForm(form, {
        name: row.dataset.fieldName || "",
        type: row.dataset.fieldType || "text",
        config,
      });
      const idInput = form.querySelector("[data-field-edit-id]");
      if (idInput) idInput.value = row.dataset.attributeId || "";
      if (listView) listView.hidden = true;
      form.hidden = false;
      sayError("");
      form.querySelector('input[name="name"]')?.focus();
    });
    form.addEventListener("click", (event) => {
      if (!event.target.closest("[data-field-edit-cancel]")) return;
      form.hidden = true;
      if (listView) listView.hidden = false;
      sayError("");
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const id = form.querySelector("[data-field-edit-id]")?.value || "";
      const payload = attributePayload(form);
      if (!payload.name) {
        sayError(t("databases.field_name_required"));
        form.querySelector('input[name="name"]')?.focus();
        return;
      }
      const row = list.querySelector(`[data-attribute-id="${id}"]`);
      if (!row) return;
      const oldType = row.dataset.fieldType;
      try {
        const result = await dbRequest(
          appId,
          `/databases/${databaseId}/attributes/${id}`,
          "PATCH",
          payload,
          csrf,
        );
        const attribute = result.data.attribute || {};
        const nextName = attribute.name || payload.name;
        const nextType = attribute.type || payload.type;
        row.dataset.fieldName = nextName;
        row.dataset.fieldType = nextType;
        row.dataset.fieldConfig = JSON.stringify(attribute.config || payload.config || {});
        const nameNode = row.querySelector(".db-field-name");
        if (nameNode) nameNode.textContent = nextName;
        const badge = row.querySelector(".badge");
        if (badge) badge.textContent = t(`databases.type_${nextType}`);
        const header = root.querySelector(`.db-table th[data-field-key="${row.dataset.fieldKey}"]`);
        if (header) header.textContent = nextName;
        form.hidden = true;
        if (listView) listView.hidden = false;
        sayError("");
        if (oldType !== nextType) window.location.reload();
      } catch (error) {
        sayError(error.message);
      }
    });
  }
}

function initCalendarFocus(root) {
  if (!root) return;
  const calendar = root.querySelector("[data-calendar]");
  if (!calendar) return;
  const focusDate = calendar.dataset.focusDate || "";
  if (!focusDate) return;
  const day = calendar.querySelector(`[data-calendar-date="${focusDate}"]`);
  if (!day) return;
  day.classList.add("is-focused");
  day.setAttribute("tabindex", "-1");
  day.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function initBoardMovement(root) {
  if (!root) return;
  const board = root.querySelector("[data-board]");
  if (!board) return;
  const appId = root.dataset.appId;
  const csrf = root.dataset.csrf || "";
  const groupField = board.dataset.groupField || "";
  if (!groupField) return;
  let dragCard = null;
  let dragOrigin = null;

  const moveRecord = async (recordId, value) => {
    await dbRequest(
      appId,
      `/records/${recordId}`,
      "PATCH",
      { values: { [groupField]: value || null } },
      csrf,
    );
    window.location.reload();
  };
  const clearTargets = () => {
    for (const column of board.querySelectorAll("[data-board-column]")) column.classList.remove("is-drop-target");
  };

  board.addEventListener("dragstart", (event) => {
    const card = event.target.closest("[data-board-card]");
    if (!card) return;
    dragCard = card;
    dragOrigin = card.parentElement;
    card.classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer?.setData("text/plain", card.dataset.recordId || "");
  });
  board.addEventListener("dragover", (event) => {
    if (!dragCard) return;
    const column = event.target.closest("[data-board-column]");
    if (!column) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    clearTargets();
    column.classList.add("is-drop-target");
  });
  board.addEventListener("drop", async (event) => {
    if (!dragCard) return;
    const column = event.target.closest("[data-board-column]");
    if (!column) return;
    event.preventDefault();
    clearTargets();
    dragCard.classList.remove("is-dragging");
    const card = dragCard;
    const origin = dragOrigin;
    const value = column.dataset.groupValue || "";
    dragCard = null;
    dragOrigin = null;
    if (origin === column.querySelector(".stack")) return;
    column.querySelector(".stack")?.append(card);
    try {
      await moveRecord(card.dataset.recordId, value);
    } catch (error) {
      origin?.append(card);
      showToast(error.message);
    }
  });
  board.addEventListener("dragend", () => {
    if (dragCard) dragCard.classList.remove("is-dragging");
    dragCard = null;
    dragOrigin = null;
    clearTargets();
  });
  board.addEventListener("change", async (event) => {
    const select = event.target.closest("[data-board-move]");
    if (!select) return;
    try {
      await moveRecord(select.dataset.recordId, select.value);
    } catch (error) {
      showToast(error.message);
    }
  });
}

const appRoot = document.querySelector("[data-db-app]");
initDatabaseHeader(appRoot);
initViewControls(appRoot);
initDatabaseQuickForms(appRoot);
initFieldManager(appRoot);
initCalendarFocus(appRoot);
initBoardMovement(appRoot);
initRecordEditors();
