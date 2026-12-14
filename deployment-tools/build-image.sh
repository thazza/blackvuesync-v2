#!/usr/bin/env bash

set -euo pipefail

REPO="/opt/blackvuesync-v2/upstream"

cd "$REPO"

if [[ -n "$(git status --porcelain)" ]]; then
    echo "ERROR: Git working tree is not clean."
    exit 1
fi

COMMIT=$(git rev-parse --short HEAD)
IMAGE="blackvuesync-v2:custom-$COMMIT"

echo "Building $IMAGE"

docker build --pull \
    --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" \
    -t "$IMAGE" \
    .

echo "Build completed: $IMAGE"
