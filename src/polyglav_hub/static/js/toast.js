function bindToast(toast, timeout) {
  const close = toast.querySelector("[data-toast-close]");
  if (close) {
    close.addEventListener("click", () => toast.remove());
  }
  if (timeout > 0) {
    window.setTimeout(() => toast.remove(), timeout);
  }
}

for (const toast of document.querySelectorAll("#toast-stack .toast")) {
  const category = toast.dataset.toastCategory || "success";
  bindToast(toast, category === "error" ? 8000 : 5000);
}

export function showToast(message, category = "success", timeout = 5000) {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${category}`;
  toast.dataset.toastCategory = category;
  toast.setAttribute("role", category === "error" ? "alert" : "status");
  const text = document.createElement("span");
  text.className = "toast-message";
  text.textContent = message;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "icon-button toast-close";
  close.dataset.toastClose = "";
  close.setAttribute("aria-label", stack.dataset.dismissLabel || "Dismiss");
  close.title = stack.dataset.dismissLabel || "Dismiss";
  close.textContent = "×";
  toast.append(text, close);
  stack.append(toast);
  bindToast(toast, timeout);
}
