const messages = new Map();
let loaded = false;
let loading = null;

export async function loadMessages(locale = "en") {
  if (loaded) return messages;
  if (loading) return loading;
  loading = (async () => {
    const response = await fetch(`/locale/${locale}.json`, { credentials: "same-origin" });
    if (!response.ok) return messages;
    const data = await response.json();
    for (const [key, value] of Object.entries(data)) messages.set(key, value);
    loaded = true;
    return messages;
  })();
  try {
    return await loading;
  } finally {
    loading = null;
  }
}

export function t(key, fallback = "", params = {}) {
  let text = messages.get(key) ?? (fallback || key);
  for (const [name, value] of Object.entries(params || {})) {
    text = text.replaceAll(`{${name}}`, String(value));
  }
  return text;
}
