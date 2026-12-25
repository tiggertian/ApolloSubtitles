export function formatClock(ms: number, withMs = true): string {
  if (!Number.isFinite(ms)) return "—";
  const sign = ms < 0 ? "-" : "";
  const value = Math.abs(Math.round(ms));
  const hours = Math.floor(value / 3600000);
  const minutes = Math.floor((value % 3600000) / 60000);
  const seconds = Math.floor((value % 60000) / 1000);
  const millis = value % 1000;
  if (withMs) {
    const hh = hours > 0 ? `${String(hours).padStart(2, "0")}:` : "";
    return `${sign}${hh}${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}.${String(millis).padStart(3, "0")}`;
  }
  return `${sign}${String(hours * 60 + minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function formatDuration(ms: number): string {
  const seconds = ms / 1000;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds - minutes * 60;
  return `${String(minutes).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}

export function parseTimeInput(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  if (/^-?\d+(\.\d+)?$/.test(text)) {
    return Math.round(parseFloat(text) * 1000);
  }
  const match = text.match(/^(\d+):(\d{1,2})(?::(\d{1,2}))?(?:[.,](\d{1,3}))?$/);
  if (!match) return null;
  const parts = [match[1], match[2], match[3] ?? "0"].map((p) => parseInt(p, 10));
  let [a, b, c] = parts;
  let hours = 0;
  let minutes = a;
  let seconds = b;
  if (match[3] !== undefined) {
    hours = a;
    minutes = b;
    seconds = c;
  }
  const millis = match[4] ? parseInt(match[4].padEnd(3, "0"), 10) : 0;
  return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis;
}

export function basename(path: string | null | undefined): string {
  if (!path) return "";
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

export function stem(path: string | null | undefined): string {
  return basename(path).replace(/\.[^.]+$/, "");
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes && bytes !== 0) return "";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(index ? 1 : 0)} ${units[index]}`;
}

export function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function roleLabel(role: string): string {
  switch (role) {
    case "primary": return "Primary";
    case "secondary": return "Secondary";
    case "translation": return "Translation";
    case "caption": return "Captions";
    default: return role;
  }
}

export function provenanceLabel(provenance: string): string {
  switch (provenance) {
    case "script": return "Script aligned";
    case "transcription": return "Generated";
    case "import": return "Imported";
    case "translation": return "Translated";
    case "edited": return "Edited";
    default: return provenance;
  }
}

export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}
