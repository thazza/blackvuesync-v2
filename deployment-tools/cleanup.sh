#!/usr/bin/env bash
set -euo pipefail

BASE="/opt/blackvuesync-v2"

echo "=== Docker Storage ==="
docker system df

echo
echo "=== BlackVue Images ==="
docker images blackvuesync-v2

echo
echo "=== BlackVue Containers ==="
docker ps -a --filter "name=blackvuesync-v2"

echo
echo "=== Configuration Backups ==="
du -sh "$BASE"/backups/* 2>/dev/null || true

echo
echo "=== Playback Cache ==="
du -sh "$BASE/playback-cache"

echo
echo "=== Available Space ==="
df -h "$BASE" /recordings

echo
echo "=== Protected Rollback Resources ==="

if [[ -f "$BASE/deployment/previous-container" ]]; then
    cat "$BASE/deployment/previous-container"
fi

if [[ -f "$BASE/deployment/previous-backup" ]]; then
    cat "$BASE/deployment/previous-backup"
fi

echo
echo "Report only. No files, images or containers deleted."
