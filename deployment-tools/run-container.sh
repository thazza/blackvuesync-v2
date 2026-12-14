#!/usr/bin/env bash

set -euo pipefail

IMAGE="${1:?Docker image required}"
NAME="${2:-blackvuesync-v2}"
BASE="/opt/blackvuesync-v2"

docker run -d \
    --name "$NAME" \
    --restart unless-stopped \
    --network bridge \
    --user root \
    --shm-size 64m \
    --device /dev/dri/renderD128:/dev/dri/renderD128 \
    --env-file "$BASE/deployment/production.env" \
    -p 8080:8080 \
    -v "$BASE/config:/config:rw" \
    -v /recordings:/recordings:rw \
    -v "$BASE/playback-cache:/cache:rw" \
    "$IMAGE"
