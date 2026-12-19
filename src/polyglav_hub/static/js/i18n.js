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

export function formatTime(value, style = "relative") {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  if (style === "absolute") {
    const pattern = t("time.absolute_format", "%b %d, %Y %H:%M");
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return pattern
      .replace("%b", months[parsed.getUTCMonth()])
      .replace("%d", String(parsed.getUTCDate()).padStart(2, "0"))
      .replace("%Y", String(parsed.getUTCFullYear()))
      .replace("%H", String(parsed.getUTCHours()).padStart(2, "0"))
      .replace("%M", String(parsed.getUTCMinutes()).padStart(2, "0"));
  }
  const seconds = Math.abs(Math.round((parsed.getTime() - Date.now()) / 1000));
  const future = parsed.getTime() > Date.now();
  if (seconds < 60) return t("time.just_now", "just now");
  const units = [
    [31536000, "year", "years"],
    [2592000, "month", "months"],
    [604800, "week", "weeks"],
    [86400, "day", "days"],
    [3600, "hour", "hours"],
    [60, "minute", "minutes"],
  ];
  for (const [size, singular, plural] of units) {
    if (seconds >= size) {
      const count = Math.max(1, Math.floor(seconds / size));
      const key = `time.${future ? "in_" : ""}${count === 1 ? singular : plural}`;
      return t(key, key, { count });
    }
  }
  return t("time.just_now", "just now");
}
