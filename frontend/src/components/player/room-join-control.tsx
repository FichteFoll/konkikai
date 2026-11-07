import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { playerctlApi } from "@/lib/player/api";
import { parseServerAddress } from "@/lib/player/server-address";
import { cn } from "@/lib/utils";

type JoinStatus =
  | { kind: "idle" }
  | { kind: "busy" }
  | { kind: "done"; text: string }
  | { kind: "error"; text: string };

const STATUS_CLEAR_MS = 4000;

const hasFocusedField = (form: HTMLFormElement | null) => {
  const active = document.activeElement;
  return active instanceof HTMLInputElement && !!form?.contains(active);
};

export type RoomJoinControlProps = {
  /** Room the host is in, as streamed by the room panel; applied while no field is focused. */
  liveRoom?: string;
  /** Server the host is connected to, applied like `liveRoom`. */
  liveServer?: string;
};

/**
 * Free-text server and room fields that make the host join them.
 * Joining never adds the server or room to the saved lists; those are only suggested.
 */
export function RoomJoinControl({ liveRoom, liveServer }: RoomJoinControlProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const serverListId = useId();
  const roomListId = useId();
  const [server, setServer] = useState("");
  const [room, setRoom] = useState("");
  const [servers, setServers] = useState<string[]>([]);
  const [rooms, setRooms] = useState<string[]>([]);
  const [connected, setConnected] = useState(false);
  const [serverError, setServerError] = useState("");
  const [status, setStatus] = useState<JoinStatus>({ kind: "idle" });

  useEffect(() => {
    let cancelled = false;
    void playerctlApi.syncplayRoom().then(
      (r) => {
        if (cancelled || hasFocusedField(formRef.current)) return;
        setRoom(r.room ?? "");
        setConnected(!!r.connected);
        const roomServer = r.server;
        if (roomServer) setServer((prev) => prev || roomServer);
      },
      () => {},
    );
    void playerctlApi.syncplayServers().then(
      (r) => {
        if (cancelled) return;
        setServers(Array.isArray(r?.servers) ? r.servers : []);
        if (r?.current && !hasFocusedField(formRef.current)) setServer(r.current);
      },
      () => {},
    );
    void playerctlApi.syncplayRooms().then(
      (r) => {
        if (!cancelled) setRooms(Array.isArray(r?.rooms) ? r.rooms : []);
      },
      () => {},
    );
    return () => {
      cancelled = true;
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
    const serverValue = server.trim();
    if (!roomValue) return;
    if (!parseServerAddress(serverValue)) {
      setServerError("Server must be host:port");
      return;
    }
    setServerError("");
    setStatus({ kind: "busy" });
    const r = await playerctlApi.setSyncplayRoom(roomValue, serverValue);
    if (!r.ok) {
      setStatus({ kind: "error", text: r.error });
      return;
    }
    const joinedServer = r.server || serverValue;
    setRoom(r.room);
    setServer(joinedServer);
    setConnected(r.connected);
    setStatus({ kind: "done", text: `Joined ${r.room} on ${joinedServer}` });
  };

  const leave = async () => {
    setStatus({ kind: "busy" });
    const r = await playerctlApi.setSyncplayRoom("");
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
          <Input
            list={serverListId}
            value={server}
            placeholder="host:port"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!serverError}
            className="h-9 font-mono"
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => {
              setServer(e.target.value);
              setServerError("");
            }}
          />
        </label>
        <label className="flex min-w-[8rem] flex-1 flex-col gap-1 text-xs text-muted-foreground">
          Room
          <Input
            list={roomListId}
            value={room}
            autoComplete="off"
            spellCheck={false}
            className="h-9 font-mono"
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => setRoom(e.target.value)}
          />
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
      <datalist id={serverListId}>
        {servers.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
      <datalist id={roomListId}>
        {rooms.map((r) => (
          <option key={r} value={r} />
        ))}
      </datalist>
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
