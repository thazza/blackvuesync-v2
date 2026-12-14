"""On-demand browser-compatible playback with a bounded local cache."""

import fcntl
import hashlib
import logging
import os
import subprocess
from pathlib import Path

from flask import abort, send_file

CACHE = Path("/cache")
LIMIT = 2 * 1024**3  # 2 GiB
LOG = logging.getLogger(__name__)


def _clean_cache(protected):
    files = sorted(
        (p for p in CACHE.glob("*.mp4") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    total = sum(p.stat().st_size for p in files)

    for path in files:
        if total <= LIMIT:
            break
        if path == protected:
            continue
        size = path.stat().st_size
        path.unlink(missing_ok=True)
        total -= size


def serve_video(source):
    CACHE.mkdir(parents=True, exist_ok=True)

    stat = source.stat()
    identity = (
        f"{source}:{stat.st_size}:{stat.st_mtime_ns}:"
        "h264-aac-1080p-v1"
    )
    key = hashlib.sha256(identity.encode()).hexdigest()
    target = CACHE / f"{key}.mp4"
    temporary = CACHE / f"{key}.part"

    # Serialise conversions to avoid overloading Docker01.
    lock_path = CACHE / "conversion.lock"

    with open(lock_path, "a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        try:
            if not target.is_file() or target.stat().st_size == 0:
                temporary.unlink(missing_ok=True)

                command = [
                    "ffmpeg", "-nostdin", "-hide_banner",
                    "-loglevel", "error", "-y",
                    "-i", str(source),
                    "-map", "0:v:0",
                    "-map", "0:a:0?",
                    "-vf", "scale=-2:1080",
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-crf", "23",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    "-b:a", "128k",
                    "-ar", "44100",
                    "-af", "aresample=async=1:first_pts=0",
                    "-movflags", "+faststart",
                    "-f", "mp4",
                    str(temporary),
                ]

                try:
                    result = subprocess.run(
                        command,
                        capture_output=True,
                        text=True,
                        timeout=900,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    LOG.error("Playback conversion timed out: %s", source)
                    abort(503, "Playback conversion timed out")

                if result.returncode != 0:
                    LOG.error(
                        "Playback conversion failed for %s: %s",
                        source, result.stderr[-3000:],
                    )
                    abort(503, "Playback conversion failed")

                if not temporary.is_file() or temporary.stat().st_size == 0:
                    abort(503, "Playback conversion produced no video")

                os.replace(temporary, target)

            # Refresh last-used time for cache eviction.
            os.utime(target, None)
            _clean_cache(target)

        finally:
            temporary.unlink(missing_ok=True)
            fcntl.flock(lock, fcntl.LOCK_UN)

    return send_file(
        target,
        mimetype="video/mp4",
        conditional=True,
    )
