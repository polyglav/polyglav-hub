const messages = new Map();
let loaded = false;

export async function loadMessages(locale = "en") {
  if (!loaded) {
    const response = await fetch(`/locale/${locale}.json`, { credentials: "same-origin" });
    if (!response.ok) return messages;
    const data = await response.json();
    for (const [key, value] of Object.entries(data)) messages.set(key, value);
    loaded = true;
  }
  return messages;
}

export function t(key, fallback = "") {
  return messages.get(key) ?? (fallback || key);
}
