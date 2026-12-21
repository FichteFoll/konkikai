import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { konkikaiApi } from "@/lib/player/api";
import { parseServerAddress } from "@/lib/player/server-address";
import {
  SYNCPLAY_SETTINGS_IMPORTED,
  type SyncplaySettingsImported,
} from "@/lib/player/syncplay-import";
import { SYNCPLAY_LISTS_CHANGED } from "@/lib/player/syncplay-lists";
import { cn } from "@/lib/utils";

type JoinStatus =
  | { kind: "idle" }
  | { kind: "busy" }
  | { kind: "done"; text: string }
  | { kind: "error"; text: string };

const STATUS_CLEAR_MS = 4000;

const hasFocusedField = (form: HTMLFormElement | null) => {
  const active = document.activeElement;
  return (
    !!form &&
    (active instanceof HTMLInputElement || active instanceof HTMLSelectElement) &&
    form.contains(active)
  );
};

export type RoomJoinControlProps = {
  /** Room the host is in, as streamed by the room panel; applied while no field is focused. */
  liveRoom?: string;
  /** Server the host is connected to, applied like `liveRoom`. */
  liveServer?: string;
};

/**
 * Server dropdown of configured servers only, and a room dropdown of every
 * configured room (with a free-form custom room field). Joining never adds
 * the server to the saved lists; a custom room is persisted when joining.
 */
export function RoomJoinControl({ liveRoom, liveServer }: RoomJoinControlProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const [server, setServer] = useState("");
  const [room, setRoom] = useState("");
  const [servers, setServers] = useState<string[]>([]);
  const [rooms, setRooms] = useState<string[]>([]);
  const [connected, setConnected] = useState(false);
  const [serverError, setServerError] = useState("");
  const [status, setStatus] = useState<JoinStatus>({ kind: "idle" });

  useEffect(() => {
    let cancelled = false;
    void konkikaiApi.syncplayRoom().then(
      (r) => {
        if (cancelled || hasFocusedField(formRef.current)) return;
        setRoom(r.room ?? "");
        setConnected(!!r.connected);
        const roomServer = r.server;
        if (roomServer) setServer((prev) => prev || roomServer);
      },
      () => {},
    );
    // `preferred` is an imported server, which replaces the live one as the selection.
    const loadLists = (preferred?: string) => {
      void konkikaiApi.syncplayServers().then(
        (r) => {
          if (cancelled) return;
          let list = Array.isArray(r?.servers) ? r.servers : [];
          if (preferred && !list.includes(preferred)) list = [preferred, ...list];
          setServers(list);
          if (hasFocusedField(formRef.current)) return;
          if (preferred) {
            setServer(preferred);
            return;
          }
          // Keep a still-listed pick across list edits, else fall back to the active server.
          const current = r?.current;
          setServer((prev) => {
            if (list.includes(prev)) return prev;
            if (current && list.includes(current)) return current;
            return list[0] ?? prev;
          });
        },
        () => {},
      );
      void konkikaiApi.syncplayRooms().then(
        (r) => {
          if (!cancelled) setRooms(Array.isArray(r?.rooms) ? r.rooms : []);
        },
        () => {},
      );
    };
    loadLists();

    // The live room and server keep reporting the current connection,
    // so the imported ones are taken from the import itself.
    const onImported = (event: Event) => {
      const imported = (event as CustomEvent<SyncplaySettingsImported>).detail;
      if (imported.room && !hasFocusedField(formRef.current)) setRoom(imported.room);
      loadLists(imported.server);
    };
    // The settings sheet edits the saved lists while this control stays mounted.
    const onListsChanged = () => loadLists();
    window.addEventListener(SYNCPLAY_SETTINGS_IMPORTED, onImported);
    window.addEventListener(SYNCPLAY_LISTS_CHANGED, onListsChanged);
    return () => {
      cancelled = true;
      window.removeEventListener(SYNCPLAY_SETTINGS_IMPORTED, onImported);
      window.removeEventListener(SYNCPLAY_LISTS_CHANGED, onListsChanged);
    };
  }, []);

  useEffect(() => {
    if (liveRoom === undefined || hasFocusedField(formRef.current)) return;
    setRoom(liveRoom);
    setConnected(!!liveRoom);
  }, [liveRoom]);

  useEffect(() => {
    if (!liveServer || hasFocusedField(formRef.current)) return;
    setServer(liveServer);
  }, [liveServer]);

  useEffect(() => {
    if (status.kind !== "done") return;
    const id = window.setTimeout(() => setStatus({ kind: "idle" }), STATUS_CLEAR_MS);
    return () => window.clearTimeout(id);
  }, [status]);

  const join = async (event: FormEvent) => {
    event.preventDefault();
    const roomValue = room.trim();
    const serverValue = (servers.includes(server) ? server : servers[0] ?? "").trim();
    if (!roomValue) return;
    if (!serverValue) {
      setServerError("Configure a server under Settings first");
      return;
    }
    if (!parseServerAddress(serverValue)) {
      setServerError("Server must be host:port");
      return;
    }
    setServerError("");
    setStatus({ kind: "busy" });
    const r = await konkikaiApi.setSyncplayRoom(roomValue, serverValue);
    if (!r.ok) {
      setStatus({ kind: "error", text: r.error });
      return;
    }
    const joinedServer = r.server || serverValue;
    setRoom(r.room);
    setServer(joinedServer);
    setConnected(r.connected);
    if (Array.isArray(r.rooms)) setRooms(r.rooms);
    setStatus({ kind: "done", text: `Joined ${r.room} on ${joinedServer}` });
  };

  const leave = async () => {
    setStatus({ kind: "busy" });
    const r = await konkikaiApi.setSyncplayRoom("");
    if (!r.ok) {
      setStatus({ kind: "error", text: r.error });
      return;
    }
    setRoom("");
    setConnected(false);
    setStatus({ kind: "done", text: "Left the room" });
  };

  const busy = status.kind === "busy";

  return (
    <form ref={formRef} onSubmit={join} className="flex min-w-0 flex-1 flex-col gap-1">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-[10rem] flex-1 flex-col gap-1 text-xs text-muted-foreground">
          Server
          <select
            value={servers.includes(server) ? server : (servers[0] ?? "")}
            className="h-9 rounded-md border border-input bg-background px-2 font-mono text-sm text-foreground"
            aria-invalid={!!serverError}
            aria-label="Server"
            onChange={(e) => {
              setServer(e.target.value);
              setServerError("");
            }}
          >
            {servers.length === 0 ? (
              <option value="">No servers configured</option>
            ) : (
              servers.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))
            )}
          </select>
        </label>
        <label className="flex min-w-[8rem] flex-1 flex-col gap-1 text-xs text-muted-foreground">
          Room
          <select
            value={rooms.includes(room) ? room : ""}
            className="h-9 rounded-md border border-input bg-background px-2 font-mono text-sm text-foreground"
            onChange={(e) => setRoom(e.target.value)}
            aria-label="Room"
          >
            <option value="">Custom…</option>
            {rooms.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
          {!rooms.includes(room) ? (
            <Input
              value={room}
              placeholder="Room name"
              autoComplete="off"
              spellCheck={false}
              className="mt-1 h-9 font-mono"
              onFocus={(e) => e.currentTarget.select()}
              onChange={(e) => setRoom(e.target.value)}
            />
          ) : null}
        </label>
        <Button type="submit" size="sm" disabled={busy || !room.trim()}>
          Join
        </Button>
        {connected ? (
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={leave}>
            Leave
          </Button>
        ) : null}
      </div>
      {serverError ? <p className="text-xs text-destructive">{serverError}</p> : null}
      {status.kind === "error" || status.kind === "done" ? (
        <p
          role="status"
          className={cn(
            "text-xs",
            status.kind === "error" ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {status.text}
        </p>
      ) : null}
    </form>
  );
}
