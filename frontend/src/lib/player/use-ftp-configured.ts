import { useCallback, useEffect, useState } from "react";
import { konkikaiApi } from "@/lib/player/api";
import { isFtpHostConfigured } from "@/lib/player/ftp-configured";

export { isFtpHostConfigured };

type Listener = () => void;

let configured = false;
/** True only after a successful settings read; failures leave this false so we retry. */
let known = false;
let loading = false;
let inFlight = false;
const listeners = new Set<Listener>();

function emit() {
  for (const listener of listeners) listener();
}

function applyHost(host: string | undefined | null) {
  const next = isFtpHostConfigured(host);
  if (next === configured && known && !loading) return;
  configured = next;
  known = true;
  loading = false;
  emit();
}

function ensureFetch() {
  if (known || inFlight) return;
  inFlight = true;
  loading = true;
  emit();
  void konkikaiApi
    .appSettings()
    .then((res) => applyHost(res.ftpHost))
    .catch(() => {
      // Leave known=false so the next mount/subscriber can retry.
      loading = false;
      emit();
    })
    .finally(() => {
      inFlight = false;
    });
}

/** Call after Settings saves ftpHost so Download UI updates without a reload. */
export function refreshFtpConfigured(): void {
  inFlight = true;
  loading = true;
  emit();
  void konkikaiApi
    .appSettings()
    .then((res) => applyHost(res.ftpHost))
    .catch(() => {
      loading = false;
      emit();
    })
    .finally(() => {
      inFlight = false;
    });
}

/** Shared SFTP-configured flag (one appSettings fetch for all subscribers). */
export function useFtpConfigured(): {
  configured: boolean;
  loading: boolean;
  refresh: () => void;
} {
  const [, bump] = useState(0);
  useEffect(() => {
    const onChange = () => bump((n) => n + 1);
    listeners.add(onChange);
    ensureFetch();
    return () => {
      listeners.delete(onChange);
    };
  }, []);

  const refresh = useCallback(() => {
    refreshFtpConfigured();
  }, []);

  return { configured, loading, refresh };
}
