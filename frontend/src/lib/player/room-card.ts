/**
 * The room card's view model: one chip per user and the users with another file,
 * and your own file's facts, which the host UI shows with now playing.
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

/** Names of the users whose file differs from the room's current item. */
export function mismatchedNames(users: RoomCardUser[]): Set<string> {
  return new Set(users.filter((u) => u.file_matches === false).map((u) => u.name));
}

/** The users, with the mismatch of everyone not in `settled` turned into an unknown one. */
export function hideUnsettledMismatches<User extends RoomCardUser>(
  users: User[],
  settled: ReadonlySet<string>,
): User[] {
  return users.map((u) =>
    u.file_matches === false && !settled.has(u.name) ? { ...u, file_matches: null } : u,
  );
}

/**
 * The chips and the users whose file differs from the room's current item, yours included.
 * Your own file is left out, since now playing shows it.
 */
export function roomCardModel(users: RoomCardUser[]): RoomCardModel {
  const others = users
    .filter((u) => u.file_matches === false && u.file)
    .map((u) => ({ name: u.name, ...fileFacts(u) }));
  return { chips: users.map(chipFor), others };
}

/** Your own file with its length and size, or null when you have none. */
export function ownFileFacts(users: RoomCardUser[]): RoomFileFacts | null {
  const self = users.find((u) => u.is_self);
  return self?.file ? fileFacts(self) : null;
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

/** The raw seconds and bytes behind formatted facts, for their tooltip. */
export function rawFactsTitle({ duration, size }: { duration: number | null; size: number | null }): string | undefined {
  const parts = [
    duration != null ? `${Math.round(duration)} s` : null,
    size != null ? `${size.toLocaleString()} bytes` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
}
