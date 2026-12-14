#!/usr/bin/env bash

set -euo pipefail
umask 077

BASE="/opt/blackvuesync-v2"
NAME="blackvuesync-v2"
IMAGE="${1:?Usage: deploy.sh IMAGE}"
STAMP=$(date +%Y%m%d-%H%M%S)
OLD="${NAME}-previous-${STAMP}"
BACKUP="$BASE/backups/$STAMP"

exec 9>/run/lock/blackvue-deploy.lock
flock -n 9 || {
    echo "Another deployment is running."
    exit 1
}

docker image inspect "$IMAGE" >/dev/null
docker inspect "$NAME" >/dev/null

mkdir -p "$BACKUP"

echo "Testing candidate image..."
"$BASE/scripts/test-image.sh" "$IMAGE"

echo "Saving existing container configuration..."
docker inspect "$NAME" > "$BACKUP/container.json"

echo "Stopping production container..."
docker stop --time 60 "$NAME"

echo "Backing up persistent configuration..."

if ! tar -C "$BASE" -czpf \
    "$BACKUP/config.tar.gz" config; then
    docker start "$NAME"
    echo "Backup failed. Original container restarted."
    exit 1
fi

if ! docker rename "$NAME" "$OLD"; then
    docker start "$NAME"
    exit 1
fi

if ! docker update --restart=no "$OLD"; then
    docker rename "$OLD" "$NAME"
    docker start "$NAME"
    exit 1
fi

rollback() {
    echo "Deployment failed. Restoring previous container..."

    if docker inspect "$NAME" >/dev/null 2>&1; then
        docker rm -f "$NAME" || return 1
    fi

    # Restore configuration in case the candidate migrated it.
    mv "$BASE/config" "$BASE/config-failed-$STAMP" || return 1
    tar -C "$BASE" -xzpf "$BACKUP/config.tar.gz" || return 1

    docker rename "$OLD" "$NAME" || return 1
    docker update --restart=unless-stopped "$NAME" || return 1
    docker start "$NAME" || return 1

    echo "Previous container restored."
}

echo "Starting candidate image..."

if ! "$BASE/scripts/run-container.sh" "$IMAGE" "$NAME"; then
    rollback
    exit 1
fi

echo "Waiting for container health checks..."

for attempt in $(seq 1 36); do

    STATUS=$(docker inspect \
        --format '{{.State.Status}}' "$NAME" 2>/dev/null || echo missing)

    HEALTH=$(docker inspect \
        --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        "$NAME" 2>/dev/null || echo missing)

    echo "Attempt $attempt: status=$STATUS health=$HEALTH"

    if [[ "$STATUS" == "running" && "$HEALTH" == "healthy" ]]; then

        printf '%s\n' "$OLD" > "$BASE/deployment/previous-container"
        printf '%s\n' "$BACKUP" > "$BASE/deployment/previous-backup"

        echo "DEPLOYMENT SUCCESSFUL"
        echo "Production image: $IMAGE"
        echo "Previous container: $OLD"
        echo "Configuration backup: $BACKUP"

        exit 0
    fi

    if [[ "$HEALTH" == "unhealthy" ||
          "$STATUS" == "exited" ||
          "$STATUS" == "dead" ||
          "$STATUS" == "missing" ]]; then
        break
    fi

    sleep 5
done

docker logs --tail 100 "$NAME" \
    > "$BACKUP/failed-deployment.log" 2>&1 || true

rollback
exit 1
