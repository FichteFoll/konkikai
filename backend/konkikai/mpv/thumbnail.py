import json
import logging
import pathlib
import subprocess
import tempfile
import threading
import urllib.parse
from collections import OrderedDict

from konkikai import winproc

THUMBSIZE = 512
TIMEOUT = 60

CACHE_SIZE = 5

# Serializes the slow ffmpeg runs; cache hits only take `_cache_lock`.
lock = threading.Lock()
_cache_lock = threading.Lock()
_cache: OrderedDict[str, bytes] = OrderedDict()
logger = logging.getLogger(__name__)


def _run(cmd, *, timeout=TIMEOUT):
    """Run ffmpeg/ffprobe with stderr captured (never spam the terminal)."""
    return winproc.run(
        cmd,
        capture_output=True,
        timeout=timeout,
    )


def _run_fallback(cmd):
    """Run one fallback step; a timeout fails only this step, not the remaining ones."""
    try:
        return _run(cmd)
    except subprocess.TimeoutExpired:
        logger.warning("thumbnail step timed out after %ss", TIMEOUT)
        return None


def get_ffprobe(infile):
    cmd = ["ffprobe", "-v", "quiet", "-show_streams", "-print_format", "json", infile]
    proc = _run(cmd)
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(
            proc.returncode, cmd, output=proc.stdout, stderr=proc.stderr
        )
    return json.loads(proc.stdout.decode("utf-8", "replace"))


def get_pic_streams(ffprobe):
    for s in ffprobe["streams"]:
        if s["codec_type"] == "video" and s.get("disposition", {}).get("attached_pic") == 1:
            yield int(s["index"])


def get_video_streams(ffprobe):
    pics = set(get_pic_streams(ffprobe))
    for s in ffprobe["streams"]:
        if s["codec_type"] == "video" and (idx := int(s["index"])) not in pics:
            yield idx


def get_pic_attachments(ffprobe):
    for s in ffprobe["streams"]:
        if s["codec_type"] == "attachment" and s.get("tags", {}).get("mimetype", "").startswith(
            "image"
        ):
            yield int(s["index"])


def thumbnail_from_videostream(infile, idx, skip_nonkey=True, first_frame_only=False):
    cmd = (
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
        ]
        + (["-skip_frame", "nokey", "-err_detect", "explode", "-xerror"] if skip_nonkey else [])
        + [
            "-i",
            infile,
            "-map",
            f"0:{idx}",
            "-vf",
            f"{'' if first_frame_only else 'trim=0:180,thumbnail,'}scale=trunc({THUMBSIZE}*min(1\\,dar)/2)*2:trunc({THUMBSIZE}/max(1\\,dar)/2)*2:flags=lanczos,setsar=1,format=yuv420p",
            "-f",
            "image2pipe",
            "-c:v",
            "libwebp",
            "-frames:v",
            "1",
            "-",
        ]
    )
    proc = _run_fallback(cmd)
    if proc is None:
        # Decoding every frame instead of keyframes only would be slower still
        return None
    if proc.returncode == 0 and proc.stdout:
        return proc.stdout
    # skipping nonkey frames does not work on all videos
    if skip_nonkey:
        return thumbnail_from_videostream(
            infile, idx, skip_nonkey=False, first_frame_only=first_frame_only
        )
    return None


def thumbnail_from_attachment(infile, idx):
    with tempfile.TemporaryDirectory() as tmpdirname:
        tmpfile = pathlib.Path(tmpdirname) / "tmp"
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            f"-dump_attachment:{idx}",
            tmpfile,
            "-i",
            infile,
            "-f",
            "ffmetadata",
            "-",
        ]
        proc = _run_fallback(cmd)
        if proc is None or proc.returncode != 0 or not tmpfile.exists():
            return None
        return thumbnail_from_videostream(tmpfile, "v:0", first_frame_only=True)


def _generate_thumbnail(url):
    if not url:
        return None
    infile = urllib.parse.unquote(url[len("file://") :]) if url.startswith("file://") else url

    short = infile if len(infile) < 80 else ("…" + infile[-72:])
    logger.debug("thumbnail start %s", short)

    try:
        ffprobe = get_ffprobe(infile)
    except Exception as e:
        err = ""
        if isinstance(e, subprocess.CalledProcessError) and e.stderr:
            err = (
                e.stderr.decode("utf-8", "replace")
                if isinstance(e.stderr, (bytes, bytearray))
                else str(e.stderr)
            )
        logger.warning(
            "thumbnail failed (ffprobe) for %s: %s%s",
            short,
            e,
            f"\n{err.strip()}" if err.strip() else "",
        )
        raise

    for idx in get_pic_attachments(ffprobe):
        if blob := thumbnail_from_attachment(infile, idx):
            logger.debug("thumbnail ok (attachment %s) %s", idx, short)
            return blob
    for idx in get_pic_streams(ffprobe):
        if blob := thumbnail_from_videostream(infile, idx, first_frame_only=True):
            logger.debug("thumbnail ok (pic stream %s) %s", idx, short)
            return blob
    for idx in get_video_streams(ffprobe):
        if blob := thumbnail_from_videostream(infile, idx):
            logger.debug("thumbnail ok (video stream %s) %s", idx, short)
            return blob

    raise RuntimeError(
        f"thumbnail generation failed for {url}"
        + (f" ({infile})" if url != infile else "")
        + " (no usable stream)"
    )


def _generate_from_image(url):
    blob = thumbnail_from_videostream(url, "v:0", skip_nonkey=False, first_frame_only=True)
    if blob is None:
        raise RuntimeError(f"thumbnail image could not be read: {url}")
    return blob


def _cached(url):
    with _cache_lock:
        blob = _cache.get(url)
        if blob is not None:
            _cache.move_to_end(url)
        return blob


def _store(url, blob):
    with _cache_lock:
        _cache[url] = blob
        _cache.move_to_end(url)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)


def generate(url):
    """The thumbnail of a media file."""
    return _generate_once(url, _generate_thumbnail)


def generate_from_image(url):
    """The thumbnail made from an image, such as the one a video site has for a video."""
    return _generate_once(url, _generate_from_image)


def _generate_once(url, render):
    if (blob := _cached(url)) is not None:
        return blob
    with lock:
        # Another request may have generated it while this one waited
        if (blob := _cached(url)) is not None:
            return blob
        blob = render(url)
        if blob:
            _store(url, blob)
        return blob


if __name__ == "__main__":
    import sys

    url, outfile = sys.argv[1], sys.argv[2]
    if blob := generate(url):
        with pathlib.Path(outfile).open("wb") as f:
            f.write(blob)
