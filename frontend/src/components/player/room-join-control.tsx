import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { konkikaiApi } from "@/lib/player/api";
import {
  filterRecentRooms,
  formatRoomAddress,
  parseRoomAddress,
  ROOM_ADDRESS_ERROR,
  type RecentRoom,
} from "@/lib/player/room-address";
import {
  SYNCPLAY_SETTINGS_IMPORTED,
  type SyncplaySettingsImported,
} from "@/lib/player/syncplay-import";
import { cn } from "@/lib/utils";

type JoinStatus =
  | { kind: "idle" }
  | { kind: "busy" }
  | { kind: "done"; text: string }
  | { kind: "error"; text: string };

const STATUS_CLEAR_MS = 4000;

export type RoomJoinControlProps = {
  /** Room the host is in, as streamed by the room panel; applied while the field is not focused. */
  liveRoom?: string;
  /** Server the host is connected to, applied like `liveRoom`. */
  liveServer?: string;
};

/**
 * One `host[:port]/room` field with a dropdown of the recently joined rooms.
 * The server saves a pair once it accepts the join, so joining here never writes the list.
 */
export function RoomJoinControl({ liveRoom, liveServer }: RoomJoinControlProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const groupRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const [value, setValue] = useState("");
  // The value from before the current edit, which Escape brings back.
  const restoreRef = useRef("");
  const [edited, setEdited] = useState(false);
  const [open, setOpen] = useState(false);
  const [pairs, setPairs] = useState<RecentRoom[] | null>(null);
  const [highlight, setHighlight] = useState(-1);
  const [connected, setConnected] = useState(false);
  const [addressError, setAddressError] = useState("");
  const [status, setStatus] = useState<JoinStatus>({ kind: "idle" });

  const isFocused = useCallback(() => document.activeElement === inputRef.current, []);

  /** Show the pair unless the user is typing. */
  const showPair = useCallback(
    (server: string | undefined, room: string | undefined) => {
      if (!server || !room || isFocused()) return;
      setValue(formatRoomAddress({ server, room }));
    },
    [isFocused],
  );

  useEffect(() => {
    let cancelled = false;
    void konkikaiApi.syncplayRoom().then(
      (r) => {
        if (cancelled) return;
        showPair(r.server, r.room);
        if (!isFocused()) setConnected(!!r.connected);
      },
      () => {},
    );
    // The live room and server keep reporting the current connection,
    // so the imported ones are taken from the import itself.
    const onImported = (event: Event) => {
      const imported = (event as CustomEvent<SyncplaySettingsImported>).detail;
      showPair(imported.server, imported.room);
    };
    window.addEventListener(SYNCPLAY_SETTINGS_IMPORTED, onImported);
    return () => {
      cancelled = true;
      window.removeEventListener(SYNCPLAY_SETTINGS_IMPORTED, onImported);
    };
  }, [isFocused, showPair]);

  useEffect(() => {
    if (liveRoom === undefined || isFocused()) return;
    setConnected(!!liveRoom);
    showPair(liveServer, liveRoom);
  }, [liveRoom, liveServer, isFocused, showPair]);

  useEffect(() => {
    if (status.kind !== "done") return;
    const id = window.setTimeout(() => setStatus({ kind: "idle" }), STATUS_CLEAR_MS);
    return () => window.clearTimeout(id);
  }, [status]);

  const entries = pairs ? filterRecentRooms(pairs, value, edited) : [];
  // Until the first fetch answers there is nothing to show, not even the empty hint.
  const listOpen = open && pairs !== null && (entries.length > 0 || pairs.length === 0);
  // A fetch reply can shrink the list under a highlight made on the previous opening's list.
  const active = listOpen && highlight < entries.length ? highlight : -1;
  const optionId = (index: number) => `${listId}-option-${index}`;
  const busy = status.kind === "busy";

  useEffect(() => {
    if (active < 0) return;
    document.getElementById(optionId(active))?.scrollIntoView({ block: "nearest" });
  });

  const showPairs = (next: RecentRoom[]) => {
    setPairs(next);
    // The reply may reorder the list, so an index into the old one would name another pair.
    setHighlight(-1);
  };

  // Fetched on every opening instead of following change events: the settings edit the list.
  const openList = () => {
    setOpen(true);
    void konkikaiApi.syncplayRecentRooms().then(
      (r) => showPairs(Array.isArray(r?.rooms) ? r.rooms : []),
      () => setPairs((prev) => prev ?? []),
    );
  };

  const closeList = () => {
    setOpen(false);
    setHighlight(-1);
  };

  const restore = () => {
    setValue(restoreRef.current);
    setEdited(false);
    closeList();
  };

  const joinPair = async (pair: RecentRoom) => {
    closeList();
    if (busy) return;
    setAddressError("");
    setStatus({ kind: "busy" });
    const r = await konkikaiApi.setSyncplayRoom(pair.room, pair.server);
    if (!r.ok) {
      setStatus({ kind: "error", text: r.error });
      return;
    }
    const address = formatRoomAddress({ server: r.server || pair.server, room: r.room });
    setValue(address);
    restoreRef.current = address;
    setEdited(false);
    setConnected(r.connected);
    setStatus({ kind: "done", text: `Joined ${address}` });
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const pair = parseRoomAddress(value);
    if (!pair) {
      closeList();
      setAddressError(ROOM_ADDRESS_ERROR);
      return;
    }
    void joinPair(pair);
  };

  const leave = async () => {
    setStatus({ kind: "busy" });
    const r = await konkikaiApi.setSyncplayRoom("");
    if (!r.ok) {
      setStatus({ kind: "error", text: r.error });
      return;
    }
    setConnected(false);
    setStatus({ kind: "done", text: "Left the room" });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        if (!open) {
          openList();
          return;
        }
        const step = event.key === "ArrowDown" ? 1 : -1;
        setHighlight(Math.min(Math.max(active + step, -1), entries.length - 1));
        return;
      }
      case "Enter": {
        const pair = entries[active];
        if (!pair) return;
        event.preventDefault();
        void joinPair(pair);
        return;
      }
      case "Escape":
        // While the list is open, Radix handles Escape first, see `onEscapeKeyDown`.
        if (!listOpen) restore();
        return;
      case "Tab":
        closeList();
        return;
    }
  };

  const toggleList = () => {
    if (open) {
      closeList();
      return;
    }
    // Focusing opens the list; an already focused field needs opening by hand.
    if (isFocused()) openList();
    else inputRef.current?.focus();
  };

  return (
    <form onSubmit={submit} className="flex min-w-0 flex-1 flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <Popover open={listOpen} onOpenChange={(next) => (next ? openList() : closeList())}>
          <PopoverAnchor asChild>
            <div
              ref={groupRef}
              className="flex h-9 min-w-[14rem] flex-1 items-center rounded-md border border-input bg-background focus-within:ring-2 focus-within:ring-ring/70"
            >
              <Input
                ref={inputRef}
                value={value}
                role="combobox"
                aria-label="Server and room"
                aria-expanded={listOpen}
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={active >= 0 ? optionId(active) : undefined}
                aria-invalid={!!addressError}
                placeholder="host[:port]/room"
                autoComplete="off"
                spellCheck={false}
                className="h-full min-w-0 flex-1 bg-transparent font-mono shadow-none focus-visible:ring-0"
                onFocus={(e) => {
                  e.currentTarget.select();
                  restoreRef.current = value;
                  setEdited(false);
                  setHighlight(-1);
                  openList();
                }}
                onBlur={closeList}
                onChange={(e) => {
                  setValue(e.target.value);
                  setEdited(true);
                  setHighlight(-1);
                  setAddressError("");
                  if (!open) openList();
                }}
                onKeyDown={onKeyDown}
              />
              <button
                type="button"
                tabIndex={-1}
                aria-label="Recent rooms"
                className="flex h-full shrink-0 items-center px-2 text-muted-foreground hover:text-foreground"
                // Keeps the focus in the field, which closes the list on blur.
                onMouseDown={(e) => e.preventDefault()}
                onClick={toggleList}
              >
                <ChevronDown className="size-4" />
              </button>
            </div>
          </PopoverAnchor>
          <PopoverContent
            align="start"
            sideOffset={4}
            className="w-[var(--radix-popover-trigger-width)] p-1"
            onOpenAutoFocus={(e) => e.preventDefault()}
            onCloseAutoFocus={(e) => e.preventDefault()}
            onInteractOutside={(e) => {
              if (e.target instanceof Node && groupRef.current?.contains(e.target)) e.preventDefault();
            }}
            onEscapeKeyDown={restore}
          >
            {pairs?.length === 0 ? (
              <p className="px-2 py-1.5 text-sm text-muted-foreground">Rooms you join appear here</p>
            ) : (
              <div id={listId} role="listbox" aria-label="Recent rooms" className="max-h-64 overflow-y-auto">
                {entries.map((pair, index) => (
                  <RoomOption
                    key={`${pair.server}/${pair.room}`}
                    id={optionId(index)}
                    pair={pair}
                    highlighted={index === active}
                    onHighlight={() => setHighlight(index)}
                    onPick={() => void joinPair(pair)}
                  />
                ))}
              </div>
            )}
          </PopoverContent>
        </Popover>
        <Button type="submit" size="sm" disabled={busy || !value.trim()}>
          Join
        </Button>
        {connected ? (
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={leave}>
            Leave
          </Button>
        ) : null}
      </div>
      {addressError ? <p className="text-xs text-destructive">{addressError}</p> : null}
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

type RoomOptionProps = {
  id: string;
  pair: RecentRoom;
  highlighted: boolean;
  onHighlight: () => void;
  onPick: () => void;
};

function RoomOption({ id, pair, highlighted, onHighlight, onPick }: RoomOptionProps) {
  // The options are not focusable and live in a portal: pressing one would blur the field,
  // which closes the list before the click arrives, so the press must not move the focus.
  const keepFocus = (e: { preventDefault: () => void }) => e.preventDefault();
  return (
    <div
      id={id}
      role="option"
      aria-selected={highlighted}
      className={cn(
        "cursor-pointer truncate rounded-md px-2 py-1.5 font-mono text-sm",
        highlighted && "bg-secondary",
      )}
      onMouseDown={keepFocus}
      onPointerDown={keepFocus}
      onMouseMove={onHighlight}
      onClick={onPick}
    >
      {formatRoomAddress(pair)}
    </div>
  );
}
