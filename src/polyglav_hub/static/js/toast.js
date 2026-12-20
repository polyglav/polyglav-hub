export function showToast(message) {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  stack.append(toast);
  window.setTimeout(() => toast.remove(), 5000);
}
