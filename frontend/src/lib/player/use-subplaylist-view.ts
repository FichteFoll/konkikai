import { useEffect, useState } from "react";
import { konkikaiApi } from "./api";
import { currentStreamId, subscribeOpen } from "./event-stream";
import { useSubplaylistStore } from "./subplaylist-store";
import { resolveSelectedList } from "./subplaylists";

/**
 * Tells the backend which list this page shows on its event stream,
 * so that it keeps that sub-playlist's room connected until the stream closes.
 * Posts again whenever the shown list or the stream changes;
 * without a stream, the fallback poll of `GET /api/subplaylists?view=` renews the view.
 */
export function useSubplaylistView(): void {
  const list = useSubplaylistStore((s) => resolveSelectedList(s.selectedList, s.snapshot));
  const [stream, setStream] = useState(currentStreamId);

  useEffect(() => subscribeOpen(() => setStream(currentStreamId())), []);

  useEffect(() => {
    if (!stream) return;
    void konkikaiApi.subplaylistView(stream, list === "main" ? null : list).catch(() => {});
  }, [stream, list]);
}
