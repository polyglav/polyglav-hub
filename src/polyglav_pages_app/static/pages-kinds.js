const template = document.querySelector("[data-kind-field-template]");
for (const button of document.querySelectorAll("[data-add-kind-field]")) {
  button.addEventListener("click", () => {
    const form = button.closest("[data-kind-form]");
    const container = form?.querySelector("[data-kind-fields]");
    if (!template || !container) return;
    const row = template.content.firstElementChild.cloneNode(true);
    container.append(row);
    row.querySelector('input[name="field_key"]')?.focus();
  });
}
