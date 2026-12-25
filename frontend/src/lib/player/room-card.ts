/**
 * The room card's view model: the shared file, one chip per user and the users with another file.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import { formatFileSize, formatTime } from "./format.ts";

export type RoomCardUser = {
  name: string;
  file?: string | null;
  file_size?: number | null;
  file_duration?: number | null;
  file_matches?: boolean | null;
  size_matches?: boolean | null;
  duration_matches?: boolean | null;
  paused?: boolean | null;
  is_self?: boolean;
};

export type RoomFileFacts = { file: string; duration: number | null; size: number | null };

export type RoomChip = {
  name: string;
  isSelf: boolean;
  state: "playing" | "paused" | null;
  /** Differing length and/or size, formatted; null when nothing differs. */
  note: string | null;
  /** Raw values behind `note`, for its tooltip; null when that value is not part of it. */
  noteDuration: number | null;
  noteSize: number | null;
  otherFile: boolean;
};

export type RoomCardModel = {
  shared: RoomFileFacts | null;
  chips: RoomChip[];
  others: Array<RoomFileFacts & { name: string }>;
};

/** A length or size counts only when it is positive; the backend sends 0 or null when unknown. */
function known(value: number | null | undefined): number | null {
  return typeof value === "number" && value > 0 ? value : null;
}

function fileFacts(user: RoomCardUser): RoomFileFacts {
  return { file: user.file ?? "", duration: known(user.file_duration), size: known(user.file_size) };
}

function chipFor(user: RoomCardUser): RoomChip {
  const otherFile = user.file_matches === false;
  const duration = known(user.file_duration);
  const size = known(user.file_size);
  const noteDuration = !otherFile && user.duration_matches === false ? duration : null;
  const noteSize = !otherFile && user.size_matches === false ? size : null;
  const note = formatFileFacts({ duration: noteDuration, size: noteSize });
  return {
    name: user.name,
    isSelf: !!user.is_self,
    state: user.paused === true ? "paused" : user.paused === false ? "playing" : null,
    note: note || null,
    noteDuration,
    noteSize,
    otherFile,
  };
}

/**
 * `showSharedFile` shows your own file once above the chips (host UI);
 * without it (remote UI, where now playing shows the file) only differing files are listed.
 */
export function roomCardModel(users: RoomCardUser[], opts: { showSharedFile: boolean }): RoomCardModel {
  const self = users.find((u) => u.is_self);
  const shared = opts.showSharedFile && self?.file ? fileFacts(self) : null;
  const others = users
    .filter((u) => u.file_matches === false && u.file && !(shared && u.is_self))
    .map((u) => ({ name: u.name, ...fileFacts(u) }));
  return { shared, chips: users.map(chipFor), others };
}

/** Known length and size as "23:40 · 1.29 GiB"; empty when neither is known. */
export function formatFileFacts(facts: { duration: number | null; size: number | null }): string {
  return [
    facts.duration != null ? formatTime(facts.duration) : null,
    facts.size != null ? formatFileSize(facts.size) : null,
  ]
    .filter(Boolean)
    .join(" · ");
}
