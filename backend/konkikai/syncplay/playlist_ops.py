import logging

from konkikai.syncplay.playlist_markers import close_sections, name_section_ends

logger = logging.getLogger(__name__)


def unique_playlist_first_wins(files: list) -> list:
    """Keep first occurrence of each playlist entry; drop later duplicates.

    Matches official Syncplay GUI (`PlaylistWidget.updatePlaylist`): when a
    playlist is applied, later exact duplicates are discarded. Add paths
    already reject duplicates; inbound playlistChange did not, so peers
    (or a full replace) could leave repeated rows in the room list.
    """
    seen: set[str] = set()
    out: list = []
    for raw in files:
        if raw is None:
            continue
        s = str(raw)
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def normalize_playlist(files: list) -> list:
    """Drop duplicate entries, close every section explicitly,
    and name closing markers after their sections."""
    return name_section_ends(close_sections(unique_playlist_first_wins(files)))


def apply_ops(
    files: list[str], ops: list, current_item: str | None = None
) -> tuple[list[str], str | None]:
    """Apply playlist ops to a copy of `files`.

    Returns the new list (not yet normalized) and the current item,
    which `replace` of the current item changes to the new path.

    Supported ops (dict):
      {"op": "add", "paths": [...], "at": optional index}
      {"op": "remove", "paths": [...]}
      {"op": "move_paths", "paths": [...], "to": index_in_list_after_removal}
      {"op": "replace", "old": path, "new": path}
      {"op": "set", "files": [...]}   # full replace (legacy escape hatch)
    """
    files = list(files)
    if not isinstance(ops, list):
        return files, current_item
    for raw in ops:
        if not isinstance(raw, dict):
            continue
        kind = (raw.get("op") or "").strip().lower()
        if kind == "set":
            files = [str(x) for x in (raw.get("files") or []) if x is not None and str(x)]
        elif kind == "add":
            paths = raw.get("paths")
            if not paths and raw.get("path"):
                paths = [raw["path"]]
            paths = [str(p) for p in (paths or []) if p is not None and str(p).strip()]
            at = raw.get("at", None)
            if at is not None:
                try:
                    at = int(at)
                except TypeError, ValueError:
                    at = None
            for pth in paths:
                if pth in files:
                    continue  # exact-path dedupe
                if at is None:
                    files.append(pth)
                else:
                    at_i = max(0, min(int(at), len(files)))
                    files.insert(at_i, pth)
                    at = at_i + 1
        elif kind == "remove":
            paths = {str(p) for p in (raw.get("paths") or []) if p is not None}
            if paths:
                files = [f for f in files if f not in paths]
        elif kind == "move_paths":
            paths = [str(p) for p in (raw.get("paths") or []) if p is not None and str(p).strip()]
            if not paths:
                continue
            selected = set(paths)
            # Extract in current playlist order, then optionally re-order
            # to match the paths[] sequence the client sent.
            moving = [f for f in files if f in selected]
            rest = [f for f in files if f not in selected]
            order = {p: i for i, p in enumerate(paths)}
            moving.sort(key=lambda p: order.get(p, 10**9))
            try:
                to = int(raw.get("to", 0))
            except TypeError, ValueError:
                to = 0
            to = max(0, min(to, len(rest)))
            files = rest[:to] + moving + rest[to:]
        elif kind == "replace":
            old_p = raw.get("old")
            new_p = raw.get("new")
            if old_p is None or new_p is None:
                continue
            old_p, new_p = str(old_p), str(new_p)
            files = [new_p if f == old_p else f for f in files]
            if current_item == old_p:
                current_item = new_p
        else:
            logger.warning("unknown playlist op %r — ignored", kind)
    return files, current_item
