"""
System playback devices.

On Linux: via pactl (PulseAudio / PipeWire) — list sinks, set default sink
(and move active streams onto it), get/set sink volume.

On Windows: not implemented yet (no system-wide device API without extra
deps). The endpoints return available=false with a clear message so the UI
can show “unavailable” instead of a pactl-specific error.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
from typing import Any

from flask import Flask, jsonify

from konkikai import winproc
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
PACTL = None if _IS_WINDOWS else shutil.which("pactl")


def _unavailable_message() -> str:
    if _IS_WINDOWS:
        return (
            "System audio device control is not yet implemented on Windows "
            "(pactl is Linux-only). Use the OS sound settings or mpv’s "
            "audio-device property for now."
        )
    return "pactl unavailable (PulseAudio/PipeWire not reachable)"


def _run(args: list[str], timeout: float = 8.0) -> tuple[int, str, str]:
    if not PACTL:
        return 127, "", "pactl not found"
    try:
        proc = winproc.run(
            [PACTL, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "", "pactl timed out"
    except OSError as e:
        return 1, "", str(e)


def _available() -> bool:
    if not PACTL:
        return False
    code, _, _ = _run(["info"])
    return code == 0


def _default_sink() -> str | None:
    code, out, _ = _run(["get-default-sink"])
    if code != 0 or not out:
        return None
    return out.splitlines()[0].strip() or None


def _parse_volume_percent(text: str) -> int | None:
    """Parse first percentage from `pactl get-sink-volume` output."""
    m = re.search(r"(\d+)%", text)
    if not m:
        return None
    return max(0, min(150, int(m.group(1))))


def _sink_volume(name: str) -> int | None:
    code, out, _ = _run(["get-sink-volume", name])
    if code != 0:
        return None
    return _parse_volume_percent(out)


def _sink_muted(name: str) -> bool | None:
    code, out, _ = _run(["get-sink-mute", name])
    if code != 0:
        return None
    return "yes" in out.lower()


def _list_sinks() -> list[dict[str, Any]]:
    """
    Prefer `pactl --format=json list sinks` when available; fall back to short list.
    """
    code, out, _ = _run(["--format=json", "list", "sinks"], timeout=12.0)
    sinks: list[dict[str, Any]] = []
    default = _default_sink()

    if code == 0 and out.startswith("["):
        import json

        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                if not isinstance(name, str) or not name:
                    continue
                desc = entry.get("description") or name
                # volume may be under volume["front-left"] etc.
                vol_pct = None
                vol = entry.get("volume")
                if isinstance(vol, dict):
                    for ch in vol.values():
                        if isinstance(ch, dict) and "value_percent" in ch:
                            raw = str(ch["value_percent"]).rstrip("%")
                            try:
                                vol_pct = int(float(raw))
                            except ValueError:
                                pass
                            break
                if vol_pct is None:
                    vol_pct = _sink_volume(name)
                muted = entry.get("mute")
                if not isinstance(muted, bool):
                    muted = _sink_muted(name)
                sinks.append(
                    {
                        "name": name,
                        "description": str(desc),
                        "volume": vol_pct if vol_pct is not None else 100,
                        "muted": bool(muted) if muted is not None else False,
                        "default": name == default,
                    }
                )
            return sinks

    # Fallback: short list
    code, out, _ = _run(["list", "short", "sinks"])
    if code != 0:
        return sinks
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name = parts[1].strip()
        if not name:
            continue
        vol = _sink_volume(name)
        muted = _sink_muted(name)
        sinks.append(
            {
                "name": name,
                "description": name,
                "volume": vol if vol is not None else 100,
                "muted": bool(muted) if muted is not None else False,
                "default": name == default,
            }
        )
    return sinks


def _move_all_inputs_to_sink(sink: str) -> int:
    """Move every sink-input onto `sink`. Returns how many were moved."""
    code, out, _ = _run(["list", "short", "sink-inputs"])
    if code != 0 or not out:
        return 0
    moved = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if not parts:
            continue
        input_id = parts[0].strip()
        if not input_id.isdigit():
            continue
        c, _, err = _run(["move-sink-input", input_id, sink])
        if c == 0:
            moved += 1
        else:
            logger.warning("move-sink-input %s → %s failed: %s", input_id, sink, err)
    return moved


def _set_default_sink(name: str, move_streams: bool = True) -> dict[str, Any]:
    code, _, err = _run(["set-default-sink", name])
    if code != 0:
        raise RuntimeError(err or f"set-default-sink failed ({code})")
    moved = 0
    if move_streams:
        moved = _move_all_inputs_to_sink(name)
    return {"default": name, "moved": moved}


def _set_sink_volume(name: str, percent: int) -> int:
    percent = max(0, min(150, int(percent)))
    code, _, err = _run(["set-sink-volume", name, f"{percent}%"])
    if code != 0:
        raise RuntimeError(err or f"set-sink-volume failed ({code})")
    return percent


def _set_sink_mute(name: str, muted: bool) -> bool:
    code, _, err = _run(["set-sink-mute", name, "1" if muted else "0"])
    if code != 0:
        raise RuntimeError(err or f"set-sink-mute failed ({code})")
    return muted


def register_audio_devices(app: Flask) -> None:
    @app.get("/api/audio/sinks")
    def audio_sinks():
        if not _available():
            return jsonify(
                {
                    "ok": False,
                    "available": False,
                    "sinks": [],
                    "default": None,
                    "message": _unavailable_message(),
                }
            )
        try:
            sinks = _list_sinks()
            default = next((s["name"] for s in sinks if s.get("default")), _default_sink())
            return jsonify(
                {
                    "ok": True,
                    "available": True,
                    "sinks": sinks,
                    "default": default,
                }
            )
        except Exception as e:
            logger.warning("list sinks failed: %s", e)
            return jsonify(
                {
                    "ok": False,
                    "available": False,
                    "sinks": [],
                    "default": None,
                    "message": str(e),
                }
            ), 500

    @app.post("/api/audio/default_sink")
    def audio_default_sink():
        if not _available():
            return jsonify({"ok": False, "error": _unavailable_message()}), 501
        body = json_object()
        name = (body.get("name") or body.get("sink") or "").strip()
        if not name:
            return jsonify({"ok": False, "error": "name required"}), 400
        move = body.get("move_streams", True)
        try:
            result = _set_default_sink(name, move_streams=bool(move))
            sinks = _list_sinks()
            return jsonify({"ok": True, **result, "sinks": sinks})
        except Exception as e:
            logger.warning("set default sink failed: %s", e)
            return jsonify({"ok": False, "error": str(e)}), 400

    @app.post("/api/audio/sink_volume")
    def audio_sink_volume():
        if not _available():
            return jsonify({"ok": False, "error": _unavailable_message()}), 501
        body = json_object()
        name = (body.get("name") or body.get("sink") or "").strip()
        if not name:
            return jsonify({"ok": False, "error": "name required"}), 400
        if "volume" not in body and "percent" not in body:
            return jsonify({"ok": False, "error": "volume required"}), 400
        try:
            raw = body.get("volume", body.get("percent"))
            percent = int(float(raw))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid volume"}), 400
        try:
            set_to = _set_sink_volume(name, percent)
            muted = None
            if "muted" in body:
                muted = _set_sink_mute(name, bool(body["muted"]))
            else:
                muted = _sink_muted(name)
            return jsonify(
                {
                    "ok": True,
                    "name": name,
                    "volume": set_to,
                    "muted": bool(muted) if muted is not None else False,
                }
            )
        except Exception as e:
            logger.warning("set sink volume failed: %s", e)
            return jsonify({"ok": False, "error": str(e)}), 400

    @app.post("/api/audio/sink_mute")
    def audio_sink_mute():
        if not _available():
            return jsonify({"ok": False, "error": _unavailable_message()}), 501
        body = json_object()
        name = (body.get("name") or body.get("sink") or "").strip()
        if not name:
            return jsonify({"ok": False, "error": "name required"}), 400
        muted = bool(body.get("muted", True))
        try:
            _set_sink_mute(name, muted)
            return jsonify({"ok": True, "name": name, "muted": muted})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 400
