import { useEffect, useState } from "react";
import {
  CommitTextarea,
  SettingRow,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { playerctlApi } from "@/lib/player/api";
import { usePlayerStore } from "@/lib/player/store";

export type RoomTabProps = {
  /** Shared server setting: Syncplay room autoplay. */
  autoplay: boolean;
  onAutoplay: (value: boolean) => void;
};

/** Settings of the Syncplay room, shared by everyone using this Simulplay. */
export function RoomTab({ autoplay, onAutoplay }: RoomTabProps) {
  const isLocal = usePlayerStore((s) => s.isLocal);

  return (
    <>
      <ToggleRow
        label="Autoplay when ready"
        hint="Starts playback once everyone in the room is ready, also when you watch alone."
        checked={autoplay}
        onChange={onAutoplay}
      />
      {isLocal ? <SavedLists /> : null}
    </>
  );
}

/** The host's saved rooms and servers, loaded from the raw `saved` lists. */
function SavedLists() {
  const [rooms, setRooms] = useState<string[]>();
  const [servers, setServers] = useState<string[]>();

  useEffect(() => {
    void playerctlApi.syncplayRooms().then(
      (r) => setRooms(r?.saved),
      () => {},
    );
    void playerctlApi.syncplayServers().then(
      (r) => setServers(r?.saved),
      () => {},
    );
  }, []);

  return (
    <>
      <SettingRow label="Saved rooms" hint="Offered when joining a room. One per line.">
        <CommitTextarea
          value={rooms}
          save={async (values) => {
            const r = await playerctlApi.setSyncplayRooms(values);
            // The response merges the active room into `rooms`; showing it would save that room too.
            return r.ok ? { ok: true, value: values } : r;
          }}
        />
      </SettingRow>
      <SettingRow
        label="Saved servers"
        hint={
          <>
            Offered when joining a server. One <code>host:port</code> per line.
          </>
        }
      >
        <CommitTextarea
          value={servers}
          placeholder="syncplay.pl:8999"
          save={async (values) => {
            const r = await playerctlApi.setSyncplayServers(values);
            return r.ok ? { ok: true, value: r.servers } : r;
          }}
        />
      </SettingRow>
    </>
  );
}
