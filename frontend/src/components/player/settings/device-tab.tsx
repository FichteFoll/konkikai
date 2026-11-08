import { useState } from "react";
import { toast } from "sonner";
import {
  SegmentedSetting,
  SettingBadge,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { usePlayerStore } from "@/lib/player/store";
import {
  disableNotifications,
  enableNotifications,
  notificationsEnabled,
  notificationsSupported,
} from "@/lib/player/system-notifications";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";
import { isWakeLockSupported } from "@/lib/player/use-wake-lock";

const THEME_OPTIONS: readonly { value: ThemePreference; label: string }[] = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

const SEEK_OPTIONS: readonly { value: SkipSeconds; label: string }[] = [
  { value: 5, label: "5 s" },
  { value: 10, label: "10 s" },
  { value: 30, label: "30 s" },
];

export type DeviceTabProps = {
  theme: ThemePreference;
  skipSeconds: SkipSeconds;
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  anilistLoggedIn: boolean;
  onTheme: (theme: ThemePreference) => void;
  onSkip: (value: SkipSeconds) => void;
  onKeepAwake: (value: boolean) => void;
  onMediaSessionEnabled: (value: boolean) => void;
};

/** Settings stored in this browser only. */
export function DeviceTab({
  theme,
  skipSeconds,
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  anilistLoggedIn,
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
}: DeviceTabProps) {
  // The host UI runs next to mpv without a transport bar; both power settings are for phones.
  const isLocal = usePlayerStore((s) => s.isLocal);

  return (
    <>
      <SegmentedSetting label="Theme" value={theme} options={THEME_OPTIONS} onChange={onTheme} />
      <SegmentedSetting
        label="Seek step"
        hint="How far the seek buttons and arrow keys jump"
        value={skipSeconds}
        options={SEEK_OPTIONS}
        onChange={onSkip}
      />
      {!isLocal ? (
        <>
          <ToggleRow
            label="Lock-screen controls"
            hint="Plays a silent audio loop so the system shows media controls. Uses some battery."
            badge={
              mediaSessionEnabled ? (
                <SettingBadge>
                  {mediaSessionReady ? "Active" : "Tap anywhere to start"}
                </SettingBadge>
              ) : null
            }
            checked={mediaSessionEnabled}
            onChange={onMediaSessionEnabled}
          />
          <KeepScreenOnRow keepAwake={keepAwake} onKeepAwake={onKeepAwake} />
        </>
      ) : null}
      {anilistLoggedIn ? <NotifyRow /> : null}
    </>
  );
}

function KeepScreenOnRow({
  keepAwake,
  onKeepAwake,
}: {
  keepAwake: boolean;
  onKeepAwake: (value: boolean) => void;
}) {
  const supported = isWakeLockSupported();
  const secure = typeof window !== "undefined" && window.isSecureContext;
  const hint = supported
    ? "While this page is open."
    : secure
      ? "Not available in this browser."
      : "Needs HTTPS or localhost.";

  return (
    <ToggleRow
      label="Keep screen on"
      hint={hint}
      checked={keepAwake}
      disabled={!supported}
      onChange={onKeepAwake}
    />
  );
}

function NotifyRow() {
  const [notify, setNotify] = useState(notificationsEnabled);
  const supported = notificationsSupported();

  const toggle = (on: boolean) => {
    if (!on) {
      disableNotifications();
      setNotify(false);
      return;
    }
    void enableNotifications().then((ok) => {
      setNotify(ok);
      if (!ok) toast.error("Notifications are blocked for this site");
    });
  };

  return (
    <ToggleRow
      label="Notify on AniList updates"
      hint={
        supported
          ? "Shows a system notification when a show's progress is updated."
          : "Needs HTTPS or localhost and a browser with notifications."
      }
      checked={notify}
      disabled={!supported}
      onChange={toggle}
    />
  );
}
