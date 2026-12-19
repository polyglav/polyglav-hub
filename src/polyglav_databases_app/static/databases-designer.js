import { loadMessages, t } from "/static/js/i18n.js";

await loadMessages("en");

const root = document.querySelector("[data-designer]");
const appId = root?.dataset.appId;
const databaseId = root?.dataset.databaseId;
const csrf = root?.dataset.csrf || "";
const statusNode = root?.querySelector("[data-designer-status]");

function say(message) {
  if (statusNode) statusNode.textContent = message;
}

async function api(method, path, body) {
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

function syncConfigVisibility(form, selector, typeValue, dataAttr) {
  for (const node of form.querySelectorAll(selector)) {
    const values = (node.dataset[dataAttr] || "").split(" ").filter(Boolean);
    node.hidden = !values.includes(typeValue);
  }
}

function bindAttributeForm(form) {
  const typeSelect = form.querySelector("[data-attribute-type]");
  const sync = () => syncConfigVisibility(form, "[data-config-for]", typeSelect?.value || "text", "configFor");
  typeSelect?.addEventListener("change", sync);
  sync();
}

function attributePayload(form) {
  const type = form.querySelector("[data-attribute-type]")?.value || "text";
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
  const positionRaw = form.querySelector('input[name="position"]')?.value;
  const payload = { name, type, config };
  if (positionRaw) payload.position = Number(positionRaw);
  return payload;
}

for (const form of root?.querySelectorAll("[data-attribute-edit-form]") || []) {
  bindAttributeForm(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api(
        "PATCH",
        `/databases/${databaseId}/attributes/${form.dataset.attributeId}`,
        attributePayload(form),
      );
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}
for (const button of root?.querySelectorAll("[data-attribute-delete]") || []) {
  button.addEventListener("click", async () => {
    if (!window.confirm(t("databases.delete_field_confirm"))) return;
    try {
      await api(
        "DELETE",
        `/databases/${databaseId}/attributes/${button.dataset.attributeDelete}`,
      );
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}

const addAttributeForm = root?.querySelector("[data-attribute-add-form]");
if (addAttributeForm) {
  bindAttributeForm(addAttributeForm);
  addAttributeForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api(
        "POST",
        `/databases/${databaseId}/attributes`,
        attributePayload(addAttributeForm),
      );
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}

function selectedValues(select) {
  return Array.from(select?.selectedOptions || []).map((option) => option.value);
}

function bindViewForm(form) {
  const typeSelect = form.querySelector("[data-view-type]");
  const sync = () => syncConfigVisibility(form, "[data-view-config-for]", typeSelect?.value || "table", "viewConfigFor");
  typeSelect?.addEventListener("change", sync);
  sync();
}

function viewPayload(form) {
  const type = form.querySelector("[data-view-type]")?.value || "table";
  const name = form.querySelector('input[name="name"]')?.value.trim() || "";
  let existing = {};
  try {
    existing = JSON.parse(form.dataset.viewConfig || "{}");
  } catch (error) {
    existing = {};
  }
  const fields = selectedValues(form.querySelector('select[name="fields"]'));
  const config = {
    ...existing,
    fields,
    open_mode: form.querySelector('select[name="open_mode"]')?.value || "side",
  };
  if (type === "gallery") config.gallery_fields = fields;
  if (type === "board") config.group_by = form.querySelector('select[name="group_by"]')?.value || "";
  if (type === "calendar") config.date_field = form.querySelector('select[name="date_field"]')?.value || "";
  return { name, type, config };
}

for (const form of root?.querySelectorAll("[data-view-edit-form]") || []) {
  bindViewForm(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const payload = viewPayload(form);
      await api(
        "PATCH",
        `/databases/${databaseId}/views/${form.dataset.viewId}`,
        payload,
      );
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}
for (const button of root?.querySelectorAll("[data-view-delete]") || []) {
  button.addEventListener("click", async () => {
    if (!window.confirm(t("databases.delete_view_confirm"))) return;
    try {
      await api("DELETE", `/databases/${databaseId}/views/${button.dataset.viewDelete}`);
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}
const addViewForm = root?.querySelector("[data-view-add-form]");
if (addViewForm) {
  bindViewForm(addViewForm);
  addViewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("POST", `/databases/${databaseId}/views`, viewPayload(addViewForm));
      window.location.reload();
    } catch (error) {
      say(error.message);
    }
  });
}
