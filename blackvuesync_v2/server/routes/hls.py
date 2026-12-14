"""On-demand, authenticated HLS transcoding for browser playback."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from flask import Blueprint, abort, current_app, jsonify, send_file
from werkzeug.security import safe_join

from blackvuesync_v2.server.auth import login_required
from blackvuesync_v2.settings import SettingsStore

hls_bp = Blueprint('hls_bp', __name__, url_prefix='/hls')
CACHE = Path('/cache/hls')
MAX_CACHE_BYTES = 2 * 1024**3
MAX_JOBS = 2
_lock = threading.RLock()
_jobs = {}
_sem = threading.BoundedSemaphore(MAX_JOBS)


def _source(relpath):
    if not relpath.lower().endswith('.mp4'):
        abort(404)
    store: SettingsStore = current_app.settings_store
    root = Path(store.get().system.destination).resolve()
    joined = safe_join(str(root), relpath)
    if joined is None:
        abort(404)
    path = Path(joined).resolve()
    if root not in path.parents or not path.is_file():
        abort(404)
    return path


def _key(source):
    st = source.stat()
    return hashlib.sha256(f'{source}:{st.st_size}:{st.st_mtime_ns}:hls-v2-vbr12m'.encode()).hexdigest()


def _clean(except_key):
    """Evict only finished jobs; never touch an active conversion."""
    dirs = [p for p in CACHE.iterdir() if p.is_dir() and len(p.name) == 64]
    sizes = {p: sum(f.stat().st_size for f in p.iterdir() if f.is_file()) for p in dirs}
    total = sum(sizes.values())
    for path in sorted(dirs, key=lambda p: p.stat().st_mtime):
        if total <= MAX_CACHE_BYTES:
            break
        if path.name == except_key or path.name in _jobs:
            continue
        if not (path / 'done').exists():
            continue
        shutil.rmtree(path, ignore_errors=True)
        total -= sizes[path]


def _convert(source, key):
    directory = CACHE / key
    with _sem:
        try:
            args = [
                'ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                '-hwaccel', 'vaapi',
                '-hwaccel_output_format', 'vaapi',
                '-vaapi_device', '/dev/dri/renderD128',
                '-i', str(source), '-map', '0:v:0', '-map', '0:a:0?',
                '-vf', 'scale_vaapi=w=1920:h=1080:format=nv12',
                '-c:v', 'h264_vaapi', '-rc_mode', 'VBR', '-b:v', '12M', '-maxrate', '16M', '-bufsize', '24M',
                '-g', '60', '-bf', '0',
                '-c:a', 'aac', '-b:a', '128k', '-ar', '44100',
                '-af', 'aresample=async=1:first_pts=0',
                '-f', 'hls', '-hls_time', '2', '-hls_list_size', '0',
                '-hls_playlist_type', 'event',
                '-hls_flags', 'independent_segments+temp_file',
                '-hls_segment_filename', str(directory / '%05d.ts'),
                str(directory / 'index.m3u8'),
            ]
            result = subprocess.run(args, capture_output=True, text=True, timeout=900)
            if result.returncode:
                (directory / 'error').write_text(result.stderr[-3000:])
            else:
                (directory / 'done').touch()
        except Exception as exc:
            (directory / 'error').write_text(str(exc))
        finally:
            with _lock:
                _jobs.pop(key, None)
                _clean(key)


@hls_bp.route('/start/<path:relpath>')
@login_required
def start(relpath):
    source = _source(relpath)
    key = _key(source)
    CACHE.mkdir(parents=True, exist_ok=True)
    directory = CACHE / key
    with _lock:
        directory.mkdir(exist_ok=True)
        if not (directory / 'done').exists() and key not in _jobs:
            # Restart an interrupted/incomplete conversion from scratch.
            for p in directory.iterdir():
                if p.is_file():
                    p.unlink()
            worker = threading.Thread(target=_convert, args=(source, key), daemon=True)
            _jobs[key] = worker
            worker.start()
        # Only advertise readiness once a segment and manifest are present.
        playlist = directory / 'index.m3u8'
        ready = (
            playlist.exists()
            and (
                (directory / 'done').exists()
                or (
                    sum(1 for p in directory.glob('*.ts') if p.is_file()) >= 3
                    and sum(1 for line in playlist.read_text().splitlines()
                            if line.startswith('#EXTINF:')) >= 3
                )
            )
        )
        error = (directory / 'error').exists()
        directory.touch()
        return jsonify({
            'status': 'error' if error else ('ready' if ready else 'converting'),
            'url': f'/hls/files/{key}/index.m3u8',
        })


@hls_bp.route('/files/<key>/<name>')
@login_required
def files(key, name):
    if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
        abort(404)
    if name != 'index.m3u8' and not (len(name) == 8 and name[:5].isdigit() and name.endswith('.ts')):
        abort(404)
    path = CACHE / key / name
    if not path.is_file():
        abort(404)
    mimetype = 'application/vnd.apple.mpegurl' if name.endswith('.m3u8') else 'video/mp2t'
    response = send_file(path, mimetype=mimetype, conditional=True)
    response.headers['Cache-Control'] = 'no-store' if name.endswith('.m3u8') else 'private, max-age=3600'
    return response
