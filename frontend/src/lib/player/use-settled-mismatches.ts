import { useEffect, useRef, useState } from "react";
import { hideUnsettledMismatches, mismatchedNames, type RoomCardUser } from "@/lib/player/room-card";

/** Enough to load a file; whoever takes longer, as with a link, is worth showing. */
const SETTLE_MS = 1500;

/**
 * The users, with another file than the room's current item only once that has lasted a while:
 * when the item changes, everyone has another file until their player loaded the new one.
 * What the first snapshot shows counts at once.
 */
export function useSettledMismatches<User extends RoomCardUser>(users: User[]): User[] {
  /** Names whose mismatch is shown; null before the first snapshot. */
  const [settled, setSettled] = useState<ReadonlySet<string> | null>(null);
  const timers = useRef(new Map<string, number>());

  useEffect(() => {
    if (users.length === 0) return;
    const names = mismatchedNames(users);
    setSettled((prev) => {
      if (prev === null) return names;
      const kept = [...prev].filter((name) => names.has(name));
      return kept.length === prev.size ? prev : new Set(kept);
    });
    if (settled === null) return;
    for (const [name, id] of timers.current) {
      if (names.has(name)) continue;
      window.clearTimeout(id);
      timers.current.delete(name);
    }
    for (const name of names) {
      if (settled.has(name) || timers.current.has(name)) continue;
      const id = window.setTimeout(() => {
        timers.current.delete(name);
        setSettled((prev) => new Set(prev).add(name));
      }, SETTLE_MS);
      timers.current.set(name, id);
    }
  }, [users, settled]);

  useEffect(() => {
    const pending = timers.current;
    return () => {
      pending.forEach((id) => window.clearTimeout(id));
      pending.clear();
    };
  }, []);

  return settled === null ? users : hideUnsettledMismatches(users, settled);
}
