import type { playerctlApi } from "@/lib/player/api";
import { formatFileSize, formatTime } from "@/lib/player/format";

type RoomPayload = Awaited<ReturnType<typeof playerctlApi.room>>;
export type RoomUser = RoomPayload["users"][number];
export type LastPause = NonNullable<RoomPayload["last_pause"]>;

function hasLength(u: RoomUser): u is RoomUser & { file_duration: number } {
  return typeof u.file_duration === "number" && u.file_duration > 0;
}

/** The Syncplay room's users with their file, its length and size and their play state. */
export function RoomUsers({
  users,
  lastPause,
}: {
  users: RoomUser[];
  lastPause: LastPause | null;
}) {
  return (
    <div className="shrink-0 rounded-xl border border-border bg-secondary/40 p-4">
      <h3 className="mb-2 text-sm font-medium">
        Users in room
        <span className="ml-2 font-mono text-xs font-normal opacity-70">{users.length}</span>
      </h3>
      {users.length === 0 ? (
        <p className="text-xs text-muted-foreground">No peers yet (or still connecting).</p>
      ) : (
        <ul className="space-y-2">
          {users.map((u) => (
            <li
              key={u.name}
              className="flex flex-col gap-0.5 rounded-lg bg-background/60 px-2.5 py-1.5 text-sm"
            >
              <div className="flex items-center gap-2">
                <span className="font-medium">
                  {u.name}
                  {u.is_self ? (
                    <span className="ml-1 text-xs font-normal text-muted-foreground">(you)</span>
                  ) : null}
                </span>
                {hasLength(u) || u.file_size ? (
                  <span className="ml-auto shrink-0 font-mono text-xs">
                    {hasLength(u) ? (
                      <span
                        className={
                          u.duration_matches === false
                            ? "text-destructive"
                            : "text-muted-foreground"
                        }
                        title={`${Math.round(u.file_duration)} s`}
                      >
                        {formatTime(u.file_duration)}
                      </span>
                    ) : null}
                    {hasLength(u) && u.file_size ? (
                      <span className="text-muted-foreground"> · </span>
                    ) : null}
                    {u.file_size ? (
                      <span
                        className={
                          u.size_matches === false ? "text-destructive" : "text-muted-foreground"
                        }
                        title={`${u.file_size.toLocaleString()} bytes`}
                      >
                        {formatFileSize(u.file_size)}
                      </span>
                    ) : null}
                  </span>
                ) : null}
              </div>
              <span
                className="truncate font-mono text-xs text-muted-foreground"
                title={u.file ?? undefined}
              >
                <span className={u.file_matches === false ? "text-destructive" : undefined}>
                  {u.file || "—"}
                </span>
                {u.paused === true ? " · paused" : u.paused === false ? " · playing" : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      {lastPause ? <LastPauseLine pause={lastPause} /> : null}
    </div>
  );
}

function LastPauseLine({ pause }: { pause: LastPause }) {
  const at = new Date(pause.at * 1000);
  return (
    <p className="mt-2 text-xs text-muted-foreground">
      Last paused by <span className="font-medium text-foreground">{pause.by}</span> at{" "}
      <span className="font-mono">{formatTime(pause.position)}</span>
      <span title={at.toLocaleString()}>
        {" "}
        · {at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </span>
    </p>
  );
}
