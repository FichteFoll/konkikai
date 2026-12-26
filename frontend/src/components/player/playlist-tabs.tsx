import {
  Fragment,
  useCallback,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import {
  ArrowLeft,
  ArrowRight,
  Eraser,
  FolderPlus,
  House,
  Pencil,
  Plus,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  konkikaiApi,
  type SubplaylistAction,
  type SubplaylistActionResult,
} from "@/lib/player/api";
import { vibrate } from "@/lib/player/feedback";
import { useShownList, useSubplaylistStore } from "@/lib/player/subplaylist-store";
import {
  actionErrorText,
  type SubplaylistsSnapshot,
} from "@/lib/player/subplaylists";
import { cn } from "@/lib/utils";

/** Hold a tab this long on a touch screen to open its menu. */
const LONG_PRESS_MS = 500;
/** A pointer that moves farther than this scrolls the tab row instead. */
const LONG_PRESS_SLOP_PX = 8;
const NAME_MAX_LENGTH = 60;
/** Width of the fade at an edge of the tab row that hides more tabs. */
const EDGE_FADE_PX = 40;
/**
 * Fades the tabs out at the edges, as wide as `updateEdgeFades` says.
 * Grey text that fades into black is hard to notice, so the dark theme lights up the edges instead.
 * The glow rises from the line below the tabs and ends before the top of the row, which has no line.
 */
const EDGE_FADE_CLASS = cn(
  "[mask-image:linear-gradient(to_right,transparent,black_var(--fade-left,0px),black_calc(100%-var(--fade-right,0px)),transparent)]",
  "[--edge-glow:color-mix(in_oklab,var(--fg)_16%,transparent)]",
  "dark:[mask-image:none] dark:bg-[radial-gradient(var(--fade-left,0px)_100%_at_0_100%,var(--edge-glow),transparent),radial-gradient(var(--fade-right,0px)_100%_at_100%_100%,var(--edge-glow),transparent)]",
);

const PERSISTENCE_WARNING =
  "Sub-playlists are lost once no konkikai is in the room: this server does not keep rooms";

type SubplaylistList = SubplaylistsSnapshot["lists"][number];

/**
 * A pressed sub-playlist tab; `armed` once it may be dragged, `active` once it is.
 * `order` is the sub-playlists' order while it is dragged, `base` the snapshot's order before.
 */
type TabDrag = {
  id: string;
  x: number;
  y: number;
  touch: boolean;
  armed: boolean;
  active: boolean;
  order: string[];
  base: string;
};

/** How far a pointer moves before a pressed tab follows it. */
const DRAG_START_PX = 6;

/** `lists` in the order of `ids`. */
function orderLists(lists: readonly SubplaylistList[], ids: readonly string[]): SubplaylistList[] {
  const byId = new Map(lists.map((list) => [list.id, list]));
  return ids.flatMap((id) => byId.get(id) ?? []);
}

/** Sizes the fades at the edges of the tab row `el` beyond which it can scroll. */
function updateEdgeFades(el: HTMLElement) {
  const left = el.scrollLeft;
  const right = el.scrollWidth - el.clientWidth - left;
  // Growing with the distance to the end, the fades need no transition.
  el.style.setProperty("--fade-left", `${Math.min(Math.max(left, 0), EDGE_FADE_PX)}px`);
  el.style.setProperty("--fade-right", `${Math.min(Math.max(right, 0), EDGE_FADE_PX)}px`);
}

type ActionOk = Extract<SubplaylistActionResult, { ok: true }>;

/** Runs a sub-playlist action; on failure shows why and returns null. */
async function runAction(body: SubplaylistAction): Promise<ActionOk | null> {
  try {
    const res = await konkikaiApi.subplaylistAction(body);
    if (res.ok) return res;
    toast.error(actionErrorText(res.error));
  } catch {
    toast.error("Could not reach the backend");
  }
  return null;
}

/** Why sub-playlists cannot be created, or null when they can. */
function createBlockedReason(snapshot: SubplaylistsSnapshot): string | null {
  if (snapshot.reason === "room_name_too_long") {
    return `Sub-playlists need a room name of at most ${snapshot.maxRoomNameLength - 4} characters`;
  }
  if (snapshot.state !== "ready") return "Sub-playlists are not available right now";
  return null;
}

/** What the confirmation of a deletion says about the rows, `count` when they are known. */
function deletionMessage(count: number | undefined): string {
  if (count === undefined) return "Its entries are removed with it.";
  if (count === 1) return "Its entry is removed with it.";
  return `Its ${count} entries are removed with it.`;
}

/** Asks for the name of a new sub-playlist, creates it and shows it. */
function CreateSubplaylistDialog({ onClose }: { onClose: () => void }) {
  const selectList = useSubplaylistStore((s) => s.selectList);
  return (
    <MarkerDialog
      title="New sub-playlist"
      description="A list of its own next to the room's playlist, to collect entries in."
      allowSeparator={false}
      placeholder="Name"
      maxLength={NAME_MAX_LENGTH}
      saveLabel="Create"
      onClose={onClose}
      onSave={(name) => {
        void runAction({ action: "create", name }).then((res) => {
          if (res?.id) selectList(res.id);
        });
      }}
    />
  );
}

/**
 * The playlist header's button that creates the first sub-playlist, shown while there is none.
 * In a room whose name is too long it stays visible, disabled, and its tooltip says why.
 */
export function NewSubplaylistButton() {
  const snapshot = useSubplaylistStore((s) => s.snapshot);
  const [creating, setCreating] = useState(false);
  const tooLong = snapshot.reason === "room_name_too_long";
  if (snapshot.lists.length > 0 || (snapshot.state !== "ready" && !tooLong)) return null;
  const blocked = createBlockedReason(snapshot);
  return (
    <>
      <span className="shrink-0" title={blocked ?? "New sub-playlist"}>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={blocked != null}
          onClick={() => setCreating(true)}
          aria-label="New sub-playlist"
        >
          <FolderPlus className="size-4" />
        </Button>
      </span>
      {creating ? <CreateSubplaylistDialog onClose={() => setCreating(false)} /> : null}
    </>
  );
}

/**
 * The tab row above the playlist: the room's playlist, every sub-playlist and "+".
 * Hidden while there is no sub-playlist.
 * Each sub-playlist tab has a menu on right click or long press.
 */
export function PlaylistTabs() {
  const snapshot = useSubplaylistStore((s) => s.snapshot);
  const shown = useShownList();
  const selectList = useSubplaylistStore((s) => s.selectList);
  const [creating, setCreating] = useState(false);
  /** Id of the sub-playlist whose tab menu is open. */
  const [menuId, setMenuId] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<SubplaylistList | null>(null);
  const [deleting, setDeleting] = useState<SubplaylistList | null>(null);
  const longPress = useRef<{ timer: number; x: number; y: number } | null>(null);
  const tabRefs = useRef(new Map<string, HTMLButtonElement>());
  const drag = useRef<TabDrag | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  /** The sub-playlists' order while a tab is dragged. */
  const [dragOrder, setDragOrder] = useState<string[] | null>(null);
  /** The dropped order, shown until the snapshot's order `base` changes. */
  const [droppedOrder, setDroppedOrder] = useState<{ ids: string[]; base: string } | null>(null);
  /** Set by a drag, so that the click that may follow does not select the tab. */
  const suppressClick = useRef(false);
  const rowRef = useCallback((el: HTMLDivElement | null) => {
    if (!el) return;
    // The row scrolls by touch (touch-action pan-x), and only a non-passive listener
    // can keep it from scrolling while a held tab is dragged.
    const onTouchMove = (e: TouchEvent) => {
      if (drag.current?.touch && drag.current.armed) e.preventDefault();
    };
    // React's wheel listeners are passive, so they could not keep the page from scrolling as well.
    const onWheel = (e: WheelEvent) => {
      // Ctrl zooms, and sideways scrolling works natively.
      if (e.ctrlKey || Math.abs(e.deltaX) >= Math.abs(e.deltaY)) return;
      if (el.scrollWidth <= el.clientWidth) return;
      e.preventDefault();
      // In pixels in Firefox as well, as long as `deltaMode` is not read first.
      el.scrollLeft += e.deltaY;
    };
    el.addEventListener("touchmove", onTouchMove, { passive: false });
    el.addEventListener("wheel", onWheel, { passive: false });
    const onScroll = () => updateEdgeFades(el);
    el.addEventListener("scroll", onScroll, { passive: true });
    // Reports the initial sizes as well; the content's width changes with the tabs.
    const resizeObserver = new ResizeObserver(onScroll);
    resizeObserver.observe(el);
    if (el.firstElementChild) resizeObserver.observe(el.firstElementChild);
    return () => {
      resizeObserver.disconnect();
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("wheel", onWheel);
    };
  }, []);

  const { lists } = snapshot;
  if (lists.length === 0) return null;

  const listsKey = lists.map((list) => list.id).join("\n");
  const order = dragOrder ?? (droppedOrder?.base === listsKey ? droppedOrder.ids : null);
  const ordered = order ? orderLists(lists, order) : lists;
  const tabs = [{ id: "main", name: "Main" }, ...ordered];
  const blocked = createBlockedReason(snapshot);

  const cancelLongPress = () => {
    if (longPress.current) window.clearTimeout(longPress.current.timer);
    longPress.current = null;
  };

  /**
   * A sub-playlist tab follows the mouse once it moves a little.
   * By touch it has to be held first: then moving drags it and lifting opens its menu.
   */
  const onTabPointerDown = (id: string, e: PointerEvent<HTMLButtonElement>) => {
    // Keeps the menu trigger from opening on a plain press: a click selects the tab.
    e.preventDefault();
    cancelLongPress();
    drag.current = null;
    suppressClick.current = false;
    if (id === "main" || e.button > 0) return;
    const touch = e.pointerType === "touch";
    drag.current = {
      id,
      x: e.clientX,
      y: e.clientY,
      touch,
      armed: !touch,
      active: false,
      order: [],
      base: listsKey,
    };
    if (!touch) return;
    const timer = window.setTimeout(() => {
      longPress.current = null;
      if (drag.current?.id !== id) return;
      drag.current.armed = true;
      vibrate(10);
    }, LONG_PRESS_MS);
    longPress.current = { timer, x: e.clientX, y: e.clientY };
  };

  const onTabPointerMove = (e: PointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    if (!d || d.active) return;
    const moved = Math.hypot(e.clientX - d.x, e.clientY - d.y);
    if (!d.armed) {
      // Moved before the long press: the row scrolls instead.
      if (moved > LONG_PRESS_SLOP_PX) {
        cancelLongPress();
        drag.current = null;
      }
      return;
    }
    if (moved > DRAG_START_PX) startTabDrag(d, e.clientX);
  };

  /**
   * Follows the pointer on the window: the tabs reorder under it,
   * and moving its button in the DOM releases any pointer capture.
   */
  const startTabDrag = (d: TabDrag, x: number) => {
    d.active = true;
    d.order = ordered.map((list) => list.id);
    setDraggingId(d.id);
    setDragOrder(d.order);
    const onMove = (ev: globalThis.PointerEvent) => moveTabDrag(d, ev.clientX);
    const onEnd = (ev: globalThis.PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onEnd);
      finishTabDrag(d, ev.type === "pointercancel");
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onEnd);
    moveTabDrag(d, x);
  };

  /** Puts the dragged tab between the tabs whose middles are left and right of `x`. */
  const moveTabDrag = (d: TabDrag, x: number) => {
    const others = d.order.filter((id) => id !== d.id);
    const before = others.filter((id) => {
      const rect = tabRefs.current.get(id)?.getBoundingClientRect();
      return rect !== undefined && rect.left + rect.width / 2 < x;
    }).length;
    const next = [...others];
    next.splice(before, 0, d.id);
    if (next.join("\n") === d.order.join("\n")) return;
    d.order = next;
    setDragOrder(next);
  };

  /** Ends a drag; unless `cancelled`, a changed order is saved. */
  const finishTabDrag = (d: TabDrag, cancelled: boolean) => {
    if (drag.current === d) drag.current = null;
    suppressClick.current = true;
    setDragOrder(null);
    setDraggingId(null);
    if (cancelled || d.order.join("\n") === d.base) return;
    setDroppedOrder({ ids: d.order, base: d.base });
    void runAction({ action: "reorder", ids: d.order }).then((res) => {
      if (!res) setDroppedOrder(null);
    });
  };

  /** Ends a press that did not become a drag: a held touch opens the tab's menu. */
  const endTabPress = (cancelled: boolean) => {
    cancelLongPress();
    const d = drag.current;
    if (!d || d.active) return;
    drag.current = null;
    if (!cancelled && d.touch && d.armed) setMenuId(d.id);
  };

  const onTabKeyDown = (index: number, e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "Enter" || e.key === " ") {
      // Selects instead of letting the menu trigger open the menu.
      e.preventDefault();
      selectList(tabs[index].id);
      return;
    }
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = tabs[(index + step + tabs.length) % tabs.length];
    selectList(next.id);
    tabRefs.current.get(next.id)?.focus();
  };

  const move = (id: string, step: -1 | 1) => {
    const ids = ordered.map((list) => list.id);
    const from = ids.indexOf(id);
    const to = from + step;
    if (from < 0 || to < 0 || to >= ids.length) return;
    [ids[from], ids[to]] = [ids[to], ids[from]];
    void runAction({ action: "reorder", ids });
  };

  const clearPlayed = (list: SubplaylistList) => {
    void runAction({ action: "clear_played", id: list.id }).then((res) => {
      if (!res) return;
      toast(res.removed ? `Cleared the played section of ${list.name}` : "Nothing played to clear");
    });
  };

  const remove = (list: SubplaylistList) => {
    void runAction({ action: "delete", id: list.id }).then((res) => {
      if (!res) return;
      const { name = list.name, index = 0, playlist = [] } = res;
      toast(`Deleted ${name}`, {
        action: {
          label: "Undo",
          onClick: () => void runAction({ action: "restore", id: list.id, name, index, playlist }),
        },
      });
    });
  };

  const askToRemove = (list: SubplaylistList) => {
    const rows = useSubplaylistStore.getState().items[list.id];
    // Unknown contents count as not empty.
    if (rows && rows.length === 0) remove(list);
    else setDeleting(list);
  };

  const deletingRows = deleting ? useSubplaylistStore.getState().items[deleting.id] : undefined;

  return (
    <>
      <div
        ref={rowRef}
        data-playlist-tabs
        // Where scrollbars are not overlays, one would add almost half the row's height.
        className={cn(
          "-mx-4 flex touch-pan-x overflow-x-auto px-4 [scrollbar-width:none] md:-mx-6 md:px-6",
          EDGE_FADE_CLASS,
        )}
      >
        {/* Underlined like the now playing info tabs; the rule spans the content width. */}
        <div className="flex min-w-full shrink-0 items-center gap-2 border-b border-border">
          <div role="tablist" aria-label="Playlists" className="flex shrink-0 gap-[18px] sm:gap-5">
            {tabs.map((tab, index) => {
              const selected = tab.id === shown;
              const button = (
                <button
                  ref={(el) => {
                    if (el) tabRefs.current.set(tab.id, el);
                    else tabRefs.current.delete(tab.id);
                  }}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  // A drop target for dragged playlist rows, see `usePlaylistDrag`.
                  data-playlist-tab={tab.id}
                  className={cn(
                    "-mb-px inline-flex max-w-48 shrink-0 items-center border-b-2 py-2 text-sm whitespace-nowrap transition-colors focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-ring/70 focus-visible:outline-none data-[drop-over]:border-playing data-[drop-over]:text-foreground",
                    selected
                      ? "border-foreground font-bold text-foreground"
                      : "border-transparent font-medium text-muted-foreground hover:text-foreground",
                    draggingId === tab.id && "cursor-grabbing opacity-60",
                  )}
                  onClick={() => {
                    if (suppressClick.current) {
                      suppressClick.current = false;
                      return;
                    }
                    selectList(tab.id);
                  }}
                  onPointerDown={(e) => onTabPointerDown(tab.id, e)}
                  onPointerMove={onTabPointerMove}
                  onPointerUp={() => endTabPress(false)}
                  onPointerCancel={() => endTabPress(true)}
                  onKeyDown={(e) => onTabKeyDown(index, e)}
                  onContextMenu={(e) => {
                    if (tab.id === "main") return;
                    e.preventDefault();
                    // A held tab opens its menu when lifted, unless it was dragged.
                    if (drag.current?.touch) return;
                    cancelLongPress();
                    setMenuId(tab.id);
                  }}
                  title={
                    tab.id === "main"
                      ? `The room's playlist${snapshot.room ? ` (${snapshot.room})` : ""}`
                      : tab.name
                  }
                >
                  {tab.id === "main" ? <House className="mr-1.5 size-3.5 shrink-0" /> : null}
                  <span className="truncate">{tab.name}</span>
                </button>
              );
              if (tab.id === "main") {
                return (
                  <Fragment key={tab.id}>
                    <span>{button}</span>
                    {/* Sets the room's playlist apart from the sub-playlists. */}
                    <span aria-hidden="true" className="h-4 w-px self-center bg-border" />
                  </Fragment>
                );
              }
              const list = tab;
              const position = index - 1;
              return (
                <DropdownMenu
                  key={tab.id}
                  open={menuId === tab.id}
                  onOpenChange={(open) => setMenuId(open ? tab.id : null)}
                  modal={false}
                >
                  <DropdownMenuTrigger asChild>{button}</DropdownMenuTrigger>
                  <DropdownMenuContent align="start" className="w-44">
                    <DropdownMenuItem className="gap-2" onSelect={() => setRenaming(list)}>
                      <Pencil className="size-3.5" />
                      Rename
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      className="gap-2"
                      disabled={position === 0}
                      onSelect={() => move(list.id, -1)}
                    >
                      <ArrowLeft className="size-3.5" />
                      Move left
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      className="gap-2"
                      disabled={position === ordered.length - 1}
                      onSelect={() => move(list.id, 1)}
                    >
                      <ArrowRight className="size-3.5" />
                      Move right
                    </DropdownMenuItem>
                    <DropdownMenuItem className="gap-2" onSelect={() => clearPlayed(list)}>
                      <Eraser className="size-3.5" />
                      Clear played
                    </DropdownMenuItem>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      className="gap-2 text-destructive focus:text-destructive"
                      onSelect={() => askToRemove(list)}
                    >
                      <Trash2 className="size-3.5" />
                      Delete
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              );
            })}
          </div>
          {/* The disabled button takes no pointer events, so the wrapper carries the tooltip. */}
          <span className="shrink-0" title={blocked ?? "New sub-playlist"}>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={blocked != null}
              onClick={() => setCreating(true)}
              aria-label="New sub-playlist"
            >
              <Plus className="size-4" />
            </Button>
          </span>
          {!snapshot.persistent ? (
            <span
              role="img"
              className="shrink-0 text-amber-700 dark:text-amber-300"
              aria-label={PERSISTENCE_WARNING}
              title={PERSISTENCE_WARNING}
            >
              <TriangleAlert className="size-4" />
            </span>
          ) : null}
        </div>
      </div>

      {creating ? <CreateSubplaylistDialog onClose={() => setCreating(false)} /> : null}
      {renaming ? (
        <MarkerDialog
          title="Rename sub-playlist"
          description="Changes the name of this sub-playlist for everyone in the room."
          allowSeparator={false}
          initialName={renaming.name}
          placeholder="Name"
          maxLength={NAME_MAX_LENGTH}
          saveLabel="Rename"
          onClose={() => setRenaming(null)}
          onSave={(name) => {
            void runAction({ action: "rename", id: renaming.id, name }).then((res) => {
              if (res) toast("Renamed");
            });
          }}
        />
      ) : null}
      {deleting ? (
        <ConfirmDialog
          title={`Delete ${deleting.name}?`}
          message={deletionMessage(deletingRows?.length)}
          confirmLabel="Delete"
          onConfirm={() => remove(deleting)}
          onClose={() => setDeleting(null)}
        />
      ) : null}
    </>
  );
}
