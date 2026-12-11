import { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  SegmentedSetting,
  SelectSetting,
  SettingBadge,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { usePlayerStore } from "@/lib/player/store";
import {
  disableNotifications,
  enableNotifications,
  notificationsEnabled,
  notificationsSupported,
  serviceWorkerMissing,
} from "@/lib/player/system-notifications";
import { SWIPE_ACTION_OPTIONS } from "@/lib/player/swipe-actions";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";
import { isFirefox } from "@/lib/player/use-media-session";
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
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
}: DeviceTabProps) {
  // The host UI runs next to mpv, so keeping the screen on is for phones only.
  const isLocal = usePlayerStore((s) => s.isLocal);
  const swipeLeft = usePlayerStore((s) => s.swipeLeft);
  const swipeRight = usePlayerStore((s) => s.swipeRight);
  const setSwipeAction = usePlayerStore((s) => s.setSwipeAction);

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
      <SelectSetting
        label="Swipe left"
        hint="What swiping a playlist row to the left does"
        value={swipeLeft}
        options={SWIPE_ACTION_OPTIONS}
        onChange={(action) => setSwipeAction("left", action)}
      />
      <SelectSetting
        label="Swipe right"
        hint="What swiping a playlist row to the right does"
        value={swipeRight}
        options={SWIPE_ACTION_OPTIONS}
        onChange={(action) => setSwipeAction("right", action)}
      />
      <ToggleRow
        label={isLocal ? "System media controls" : "Lock-screen controls"}
        hint={
          isLocal
            ? "Plays a silent audio loop so the browser offers media controls to the system, for example over MPRIS."
            : `Plays a silent audio loop so the system shows media controls. Uses some battery.${
                isFirefox() ? " Firefox keeps the screen on while it plays." : ""
              }`
        }
        badge={
          mediaSessionEnabled ? (
            <SettingBadge>
              {mediaSessionReady
                ? "Active"
                : isLocal
                  ? "Click anywhere to start"
                  : "Tap anywhere to start"}
            </SettingBadge>
          ) : null
        }
        checked={mediaSessionEnabled}
        onChange={onMediaSessionEnabled}
      />
      {!isLocal ? <KeepScreenOnRow keepAwake={keepAwake} onKeepAwake={onKeepAwake} /> : null}
      <NotifyRow />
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

function serviceWorkerHint(message: string | undefined): string {
  const reason = message ? ` (${message})` : "";
  return `System notifications may not appear: the service worker could not be registered${reason}. A certificate the browser does not trust prevents it.`;
}

function NotifyRow() {
  const [notify, setNotify] = useState(notificationsEnabled);
  const [serviceWorkerFailure, setServiceWorkerFailure] = useState<{ message?: string } | null>(
    null,
  );
  const supported = notificationsSupported();

  useEffect(() => {
    if (!notify) return;
    let cancelled = false;
    void serviceWorkerMissing().then((missing) => {
      if (!cancelled && missing) setServiceWorkerFailure((current) => current ?? {});
    });
    return () => {
      cancelled = true;
    };
  }, [notify]);

  const toggle = (on: boolean) => {
    if (!on) {
      disableNotifications();
      setNotify(false);
      setServiceWorkerFailure(null);
      return;
    }
    void enableNotifications().then(({ enabled, serviceWorkerError }) => {
      setNotify(enabled);
      setServiceWorkerFailure(serviceWorkerError ? { message: serviceWorkerError } : null);
      if (!enabled) toast.error("Notifications are blocked for this site");
    });
  };

  const hint = serviceWorkerFailure
    ? serviceWorkerHint(serviceWorkerFailure.message)
    : supported
      ? "Shows a system notification when a show's progress is updated or a download fails."
      : "Needs HTTPS or localhost and a browser with notifications.";

  return (
    <ToggleRow
      label="Notify on AniList updates and failed downloads"
      hint={hint}
      checked={notify}
      disabled={!supported}
      onChange={toggle}
    />
  );
}
