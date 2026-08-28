export function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remaining = total % 60;
  const mm = hours > 0 ? String(minutes).padStart(2, "0") : String(minutes);
  const ss = String(remaining).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

const QUALITY_TAGS =
  /\b(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|webrip|web-dl|x264|x265|hevc|dts|aac)\b/gi;

export function parseMediaInput(input: string): { title: string; source: string; year?: string } {
  const source = input.trim();
  if (!source) return { title: "", source: "" };

  let name = source;
  try {
    if (/^https?:\/\//i.test(source)) {
      const url = new URL(source);
      name = decodeURIComponent(url.pathname.split("/").filter(Boolean).pop() ?? url.hostname);
    } else if (source.includes("/")) {
      name = source.split("/").filter(Boolean).pop() ?? source;
    }
  } catch {
    name = source;
  }

  name = name.replace(/\.[a-z0-9]{2,4}$/i, "");
  name = name.replace(/[._+]+/g, " ");
  const yearMatch = name.match(/\b(19|20)\d{2}\b/);
  const year = yearMatch?.[0];
  name = name.replace(QUALITY_TAGS, " ");
  if (year) name = name.replace(year, " ");
  name = name.replace(/\s+/g, " ").trim();
  return { title: name || source, source, year };
}

export function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}
