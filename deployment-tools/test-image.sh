#!/usr/bin/env bash

set -euo pipefail

IMAGE="${1:?Docker image required}"

echo "Testing image: $IMAGE"

echo "Checking Python syntax..."
docker run --rm \
    --entrypoint python "$IMAGE" \
    -m compileall -q /app/blackvuesync_v2

echo "Checking custom application imports..."
docker run --rm \
    --entrypoint python "$IMAGE" \
    -c "from blackvuesync_v2.server.routes.hls import hls_bp; from blackvuesync_v2.server.routes.playback import serve_video"

echo "Checking FFmpeg..."
docker run --rm \
    --entrypoint ffmpeg "$IMAGE" \
    -version

echo "Testing Intel VAAPI hardware encoding..."
docker run --rm \
    --device /dev/dri/renderD128:/dev/dri/renderD128 \
    --user 1000:1000 \
    --entrypoint ffmpeg "$IMAGE" \
    -hide_banner \
    -loglevel error \
    -vaapi_device /dev/dri/renderD128 \
    -f lavfi \
    -i testsrc2=size=1920x1080:rate=30 \
    -vf 'format=nv12,hwupload' \
    -c:v h264_vaapi \
    -b:v 12M \
    -t 5 \
    -f null -

echo "ALL IMAGE TESTS PASSED"
