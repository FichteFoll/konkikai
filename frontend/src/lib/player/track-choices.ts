import type { MpvEdition, MpvTracks } from "./api";

export type TrackChoice = {
  id: number;
  label: string;
  lang?: string | null;
  /** Heading the picker shows above the first choice of a run with the same heading. */
  heading?: string;
  /** Further text the filter matches, also shown as a tooltip. */
  detail?: string;
};

export type TrackKind = "edition" | "video" | "audio" | "sub";

export type TrackGroupModel = {
  kind: TrackKind;
  label: string;
  choices: TrackChoice[];
  value: number | null;
  canTurnOff: boolean;
};

/** More entries than this do not fit as buttons. */
const MAX_BUTTONS = 6;

export function usesPicker(choices: readonly TrackChoice[]): boolean {
  return choices.length > MAX_BUTTONS;
}

/** The choices containing every word of the query, ignoring case. */
export function filterChoices(choices: readonly TrackChoice[], query: string): TrackChoice[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return choices.filter(({ label, lang, detail }) => {
    // Words contain no whitespace, so none can match across the line breaks.
    const text = [label, lang, detail].filter(Boolean).join("\n").toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** yt-dlp: `<format id> - <width>x<height> ...`; its format ids contain no whitespace. */
const YTDLP_RESOLUTION = /^\S+ - (\d+)x(\d+)\b/;

/** HLS: `Bitrate: <number> <unit> (<video codec> ... <width>x<height> ...) ...`. */
const HLS_TITLE = /^Bitrate: ([\d.]+) ([kM])bps\b.*?\([^()]*?\b(\d+)x(\d+)\b/;

/**
 * `(1080p60)`, `(1080p, AI-upscaled)` or `(2160p60 HDR)`:
 * the name of the resolution and a further note.
 */
const RESOLUTION_NOTE = /\((\d+p)\d*(?:(?:, *| +)([^()]+))?\)/;

/** yt-dlp marks the better 1080p of YouTube without naming the resolution. */
const PREMIUM_NOTE = /\((Premium)\)/;

/**
 * The parenthesis of the audio codec, which mpv puts after that of the video codec
 * at the end of the title when an edition brings its own audio.
 * For yt-dlp it then also adds `muxed-<number>` before both.
 * Without that, the parenthesis before the last one is a note of yt-dlp.
 */
const AUDIO_CODEC = /((?:^Bitrate: [\d.]+ [kM]bps|muxed-\d+) \([^()]*\)) \((\w+)[^()]*\)$/;

/**
 * `(<codec> [<profile>] <width>x<height> <fps> fps <kbps> kbps)`, all but the codec optional.
 * Only at the end, since the notes of yt-dlp are free text and can look the same.
 */
const VIDEO_CODEC =
  /\(([a-z]\w*)(?: \[[^\]]*\])?(?: \d+x\d+)?(?: ([\d.]+) fps)?(?: ([\d.]+) kbps)?\)$/;

/** Codecs whose usual name is not just mpv's name in upper case. */
const CODEC_NAMES: Partial<Record<string, string>> = { h264: "H.264", hevc: "H.265" };

const codecName = (codec: string) => CODEC_NAMES[codec] ?? codec.toUpperCase();

type Quality = {
  edition: MpvEdition;
  width: number;
  height: number;
  /** The name of the resolution by the title's own note, such as `1080p`. */
  name?: string;
  note?: string;
  codec?: string;
  fps?: number;
  kbps?: number;
  isHls: boolean;
};

const toNumber = (text: string | undefined) => (text ? Number(text) : undefined);

function parseQuality(edition: MpvEdition): Quality | null {
  const { title } = edition;
  const hls = HLS_TITLE.exec(title);
  const [width, height] = hls?.slice(3) ?? YTDLP_RESOLUTION.exec(title)?.slice(1) ?? [];
  if (!width || !height) return null;

  const [, name, note = PREMIUM_NOTE.exec(title)?.[1]] = RESOLUTION_NOTE.exec(title) ?? [];
  const [, codec, fps, kbps] = VIDEO_CODEC.exec(title.replace(AUDIO_CODEC, "$1")) ?? [];
  return {
    edition,
    width: Number(width),
    height: Number(height),
    name,
    note,
    // mpv writes `null` for a codec it does not know.
    codec: codec === "null" ? undefined : codec,
    fps: toNumber(fps),
    kbps: hls ? Number(hls[1]) * (hls[2] === "M" ? 1000 : 1) : toNumber(kbps),
    isHls: hls !== null,
  };
}

function qualityLabel({ codec, fps, kbps, note }: Quality, name: string): string {
  const roundedFps = Math.round(fps ?? 0);
  return [
    // Like YouTube, name only the frame rates above the usual ones.
    roundedFps > 30 ? `${name}${roundedFps}` : name,
    codec && codecName(codec),
    kbps && (kbps >= 1000 ? `${(kbps / 1000).toFixed(1)} Mbps` : `${Math.round(kbps)} kbps`),
    note,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The choices for qualities of one resolution. */
function resolutionChoices(qualities: readonly Quality[]): TrackChoice[] {
  const { width, height } = qualities[0];
  // Some formats lack the note, so any of the same resolution names them all.
  const name = qualities.find((quality) => quality.name)?.name ?? `${Math.min(width, height)}p`;
  // mpv lists the formats of yt-dlp best first, but the variants of HLS as in the playlist.
  const sorted = qualities[0].isHls
    ? [...qualities].sort((a, b) => (b.kbps ?? 0) - (a.kbps ?? 0))
    : qualities;
  return sorted.map((quality) => ({
    id: quality.edition.id,
    label: qualityLabel(quality, name),
    heading: name,
    detail: quality.edition.title,
  }));
}

/** What tells qualities with the same label apart: the audio codec of HLS, else the format id. */
function distinction(title: string): string | undefined {
  if (!HLS_TITLE.test(title)) return title.split(" ", 1)[0];
  const audioCodec = AUDIO_CODEC.exec(title)?.[2];
  return audioCodec && codecName(audioCodec);
}

function distinguishEqualLabels(choices: readonly TrackChoice[]): TrackChoice[] {
  const counts = new Map<string, number>();
  for (const { label } of choices) counts.set(label, (counts.get(label) ?? 0) + 1);
  return choices.map((choice) => {
    const extra = counts.get(choice.label)! > 1 && distinction(choice.detail ?? "");
    return extra ? { ...choice, label: `${choice.label} · ${extra}` } : choice;
  });
}

/** mpv's editions of a link as qualities, by resolution and best first. */
export function qualityChoices(editions: readonly MpvEdition[]): TrackChoice[] {
  const byResolution = new Map<string, Quality[]>();
  const unparsed: TrackChoice[] = [];
  for (const edition of editions) {
    const quality = parseQuality(edition);
    if (!quality) {
      unparsed.push({ id: edition.id, label: edition.title });
      continue;
    }
    const key = `${quality.width}x${quality.height}`;
    byResolution.set(key, [...(byResolution.get(key) ?? []), quality]);
  }
  if (byResolution.size === 0) return unparsed;

  const pixels = ([{ width, height }]: Quality[]) => width * height;
  return [
    ...distinguishEqualLabels(
      [...byResolution.values()]
        .sort((a, b) => pixels(b) - pixels(a))
        .flatMap(resolutionChoices),
    ),
    ...unparsed.map((choice) => ({ ...choice, heading: "Other" })),
  ];
}

/** The groups of the Tracks tab; qualities and video tracks only when there is a choice. */
export function trackGroups(tracks: MpvTracks): TrackGroupModel[] {
  const { editions, edition, video, vid, audio, aid, sub, sid } = tracks;
  const groups: TrackGroupModel[] = [];
  if (editions.length >= 2) {
    groups.push({
      kind: "edition",
      label: "Quality",
      choices: qualityChoices(editions),
      value: edition,
      canTurnOff: false,
    });
  }
  if (video.length >= 2) {
    groups.push({ kind: "video", label: "Video", choices: video, value: vid, canTurnOff: true });
  }
  groups.push(
    { kind: "audio", label: "Audio", choices: audio, value: aid, canTurnOff: true },
    { kind: "sub", label: "Subtitles", choices: sub, value: sid, canTurnOff: true },
  );
  return groups;
}
