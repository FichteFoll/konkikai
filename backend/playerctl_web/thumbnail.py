import subprocess
import json
import tempfile
import threading
import os
import functools
import urllib.parse

THUMBSIZE = 512
TIMEOUT = 60

lock = threading.Lock()

def get_ffprobe(infile):
    cmd = ["ffprobe", "-v", "quiet", "-show_streams", "-print_format", "json", infile]
    return json.loads(subprocess.check_output(cmd, timeout=TIMEOUT))

def get_pic_streams(ffprobe):
    for s in ffprobe["streams"]:
        if s["codec_type"] == "video":
            if s.get("disposition", {}).get("attached_pic") == 1:
                yield int(s["index"])

def get_video_streams(ffprobe):
    pics = set(get_pic_streams(ffprobe))
    for s in ffprobe["streams"]:
        if s["codec_type"] == "video":
            if (idx := int(s["index"])) not in pics:
                yield idx

def get_pic_attachments(ffprobe):
    for s in ffprobe["streams"]:
        if s["codec_type"] == "attachment" and s.get("tags", {}).get("mimetype", "").startswith("image"):
            yield int(s["index"])

def thumbnail_from_videostream(infile, idx, skip_nonkey=True, first_frame_only=False):
    cmd = [
        "ffmpeg", "-hide_banner",
        ] + (["-skip_frame", "nokey", "-err_detect", "explode", "-xerror"] if skip_nonkey else []) + [
        "-i", infile, "-map", f"0:{idx}",
        "-vf", f"{'' if first_frame_only else 'trim=0:180,thumbnail,'}scale=trunc({THUMBSIZE}*min(1\\,dar)/2)*2:trunc({THUMBSIZE}/max(1\\,dar)/2)*2:flags=lanczos,setsar=1,format=yuv420p",
        "-f", "image2pipe",
        "-c:v", "libwebp",
        "-frames:v", "1",
        "-"
    ]
    try:
        return subprocess.check_output(cmd, timeout=TIMEOUT)
    except subprocess.CalledProcessError:
        # skipping nonkey frames does not work on all videos
        if skip_nonkey:
            return thumbnail_from_videostream(infile, idx, skip_nonkey=False, first_frame_only=first_frame_only)
        return None

def thumbnail_from_attachment(infile, idx):
    with tempfile.TemporaryDirectory() as tmpdirname:
        tmpfile = os.path.join(tmpdirname, "tmp")
        try:
            cmd = ["ffmpeg", "-hide_banner", f"-dump_attachment:{idx}", tmpfile, "-i", infile, "-f", "ffmetadata", "-"]
            subprocess.check_output(cmd, timeout=TIMEOUT)
            return thumbnail_from_videostream(tmpfile, "v:0", first_frame_only=True)
        except subprocess.CalledProcessError:
            return None

@functools.lru_cache(maxsize=5)
def _generate_thumbnail(url):
    if not url:
        return None
    if url.startswith("file://"):
        infile = urllib.parse.unquote(url[len("file://"):])
    else:
        infile = url
    ffprobe = get_ffprobe(infile)
    for idx in get_pic_attachments(ffprobe):
        if blob := thumbnail_from_attachment(infile, idx):
            return blob
    for idx in get_pic_streams(ffprobe):
        if blob := thumbnail_from_videostream(infile, idx, first_frame_only=True):
            return blob
    for idx in get_video_streams(ffprobe):
        if blob := thumbnail_from_videostream(infile, idx):
            return blob
    raise Exception(f"thumbnail generation failed for {url}" + (f" ({infile})" if url != infile else ""))

def generate(url):
    with lock:
        return _generate_thumbnail(url)

if __name__ == '__main__':
    import sys
    url, outfile = sys.argv[1], sys.argv[2]
    if blob := generate(url):
        with open(outfile, "wb") as f:
            f.write(blob)
