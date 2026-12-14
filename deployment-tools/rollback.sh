#!/usr/bin/env bash

set -euo pipefail
umask 077

BASE="/opt/blackvuesync-v2"
NAME="blackvuesync-v2"
STAMP=$(date +%Y%m%d-%H%M%S)

exec 9>/run/lock/blackvue-deploy.lock
flock -n 9 || {
    echo "Another deployment operation is running."
    exit 1
}

OLD=$(cat "$BASE/deployment/previous-container")
BACKUP=$(cat "$BASE/deployment/previous-backup")

docker inspect "$OLD" >/dev/null
test -f "$BACKUP/config.tar.gz"
tar -tzf "$BACKUP/config.tar.gz" >/dev/null

echo "Current container: $NAME"
echo "Restoring previous container: $OLD"
echo "Configuration backup: $BACKUP"

echo "WARNING: Configuration changes made since deployment will be reverted."
read -r -p "Continue with rollback? [y/N] " CONFIRM

[[ "$CONFIRM" == "y" || "$CONFIRM" == "Y" ]] || exit 0

FAILED="${NAME}-rolled-back-${STAMP}"

docker stop --time 60 "$NAME"
docker rename "$NAME" "$FAILED"
docker update --restart=no "$FAILED"

mv "$BASE/config" "$BASE/config-rolled-back-$STAMP"
tar -C "$BASE" -xzpf "$BACKUP/config.tar.gz"

docker rename "$OLD" "$NAME"
docker update --restart=unless-stopped "$NAME"
docker start "$NAME"

rm -f "$BASE/deployment/previous-container"
rm -f "$BASE/deployment/previous-backup"

echo "Previous production container restored."

docker ps --filter "name=$NAME"
