export function syncConfigVisibility(form, selector, typeValue, dataAttr) {
  for (const node of form.querySelectorAll(selector)) {
    const values = (node.dataset[dataAttr] || "").split(" ").filter(Boolean);
    node.hidden = !values.includes(typeValue);
  }
}

export function bindAttributeForm(form) {
  const typeSelect = form.querySelector("[data-attribute-type]");
  const sync = () => syncConfigVisibility(form, "[data-config-for]", typeSelect?.value || "text", "configFor");
  typeSelect?.addEventListener("change", sync);
  sync();
}

export function attributePayload(form) {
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

export function populateAttributeForm(form, attribute) {
  if (!form || !attribute) return;
  const nameInput = form.querySelector('input[name="name"]');
  const typeSelect = form.querySelector("[data-attribute-type]");
  const optionsInput = form.querySelector('textarea[name="options"]');
  const relationTarget = form.querySelector('select[name="database_id"]');
  const multipleInput = form.querySelector('input[name="multiple"]');
  const positionInput = form.querySelector('input[name="position"]');
  if (nameInput) nameInput.value = attribute.name || "";
  if (typeSelect) typeSelect.value = attribute.type || "text";
  if (optionsInput) optionsInput.value = (attribute.config?.options || []).join("\n");
  if (relationTarget) relationTarget.value = attribute.config?.database_id || "";
  if (multipleInput) multipleInput.checked = Boolean(attribute.config?.multiple);
  if (positionInput) positionInput.value = attribute.position ?? "";
  bindAttributeForm(form);
}
