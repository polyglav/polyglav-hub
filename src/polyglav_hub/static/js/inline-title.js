export function initInlineTitle(wrapper, options = {}) {
  if (!wrapper || wrapper.dataset.inlineTitleBound === "true") return null;
  const heading = wrapper.querySelector(".inline-title-heading");
  const trigger = wrapper.querySelector("[data-inline-title-trigger]");
  const input = wrapper.querySelector("[data-inline-title-input]");
  if (!trigger || !input) return null;
  wrapper.dataset.inlineTitleBound = "true";
  let previous = input.value;
  let saving = false;

  function showEditor() {
    if (saving) return;
    if (heading) heading.hidden = true;
    trigger.hidden = true;
    trigger.setAttribute("aria-expanded", "true");
    input.hidden = false;
    input.focus();
    input.select();
  }

  function showDisplay(focusTrigger = false) {
    input.hidden = true;
    if (heading) heading.hidden = false;
    trigger.hidden = false;
    trigger.textContent = previous;
    trigger.setAttribute("aria-expanded", "false");
    if (focusTrigger) trigger.focus();
  }

  async function commit() {
    if (input.hidden || saving) return;
    const value = input.value.trim();
    if (!value) {
      input.value = previous;
      showDisplay();
      options.onError?.(new Error(options.requiredMessage || ""));
      return;
    }
    if (value === previous) {
      showDisplay();
      return;
    }
    saving = true;
    try {
      const saved = await options.onSave?.(value);
      const next = typeof saved === "string" && saved.trim() ? saved : value;
      previous = next;
      input.value = next;
      trigger.textContent = next;
      options.onSaved?.(next);
    } catch (error) {
      input.value = previous;
      options.onError?.(error);
    } finally {
      saving = false;
      showDisplay();
    }
  }

  trigger.addEventListener("click", showEditor);
  input.addEventListener("blur", () => {
    commit();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      input.blur();
    } else if (event.key === "Escape") {
      event.preventDefault();
      input.value = previous;
      showDisplay(true);
    }
  });
  if (!input.hidden) {
    input.focus();
    input.select();
  }
  return {
    showEditor,
    showDisplay,
    setValue(value) {
      previous = value;
      input.value = value;
      trigger.textContent = value;
    },
  };
}
