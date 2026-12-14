#!/usr/bin/env bash
set -u

BASE="/opt/blackvuesync-v2"

echo "=== Production Status ==="
blackvue status

echo
echo "=== Application Health ==="
curl -fsS --max-time 10 http://localhost:8080/healthz
echo

echo
echo "=== Storage ==="
df -h "$BASE" /recordings

echo
echo "=== Recordings Mount ==="
findmnt -T /recordings

echo
echo "=== Storage Usage ==="
du -sh "$BASE/config" \
    "$BASE/playback-cache" \
    "$BASE/backups"

echo
echo "=== GPU Device ==="
ls -l /dev/dri/renderD128

echo
echo "=== Intel VAAPI ==="
docker exec blackvuesync-v2 \
    su-exec dashcam vainfo \
    --display drm \
    --device /dev/dri/renderD128

echo
echo "=== GitHub Authentication ==="
blackvue auth

echo
echo "=== Script Validation ==="
for SCRIPT in "$BASE"/scripts/*.sh /usr/local/bin/blackvue; do
    bash -n "$SCRIPT" && echo "OK: $SCRIPT"
done

echo
echo "=== Update Timers ==="
systemctl list-timers 'blackvue-*' --no-pager

echo
echo "=== Candidate Update ==="
blackvue ready

echo
echo "=== Recent Application Logs ==="
docker logs --tail 50 blackvuesync-v2 2>&1

echo
echo "=== Diagnostics Complete ==="
