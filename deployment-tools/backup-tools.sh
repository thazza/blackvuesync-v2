#!/usr/bin/env bash
set -euo pipefail

BASE="/opt/blackvuesync-v2"
REPO="$BASE/upstream"
DEST="$REPO/deployment-tools"

exec 8>/run/lock/blackvue-update.lock
flock -n 8 || {
    echo "Another update operation is running."
    exit 1
}

cd "$REPO"

[[ "$(git branch --show-current)" == "production-custom" ]] || {
    echo "Switch to production-custom first."
    exit 1
}

[[ -z "$(git status --porcelain)" ]] || {
    echo "Git working tree is not clean."
    exit 1
}

mkdir -p "$DEST/systemd"

for SCRIPT in \
    build-image.sh \
    check-updates.sh \
    deploy.sh \
    rollback.sh \
    run-container.sh \
    test-image.sh \
    merge-updates.sh \
    github-auth.py \
    prepare-update.sh \
    promote-update.sh \
    backup-tools.sh \
    doctor.sh \
    cleanup.sh
do
    install -m 755 "$BASE/scripts/$SCRIPT" "$DEST/$SCRIPT"
done

install -m 755 /usr/local/bin/blackvue "$DEST/blackvue"

for UNIT in \
    blackvue-update-check.service \
    blackvue-update-check.timer \
    blackvue-prepare-update.service \
    blackvue-prepare-update.timer
do
    install -m 644 "/etc/systemd/system/$UNIT" "$DEST/systemd/$UNIT"
done

# Home Assistant monitoring backup

mkdir -p "$DEST/monitoring"

install -m 755 \
    /usr/local/bin/blackvue_ha_monitor.py \
    "$DEST/monitoring/blackvue_ha_monitor.py"

install -m 644 \
    /usr/local/bin/blackvue_update_metrics.py \
    "$DEST/monitoring/blackvue_update_metrics.py"

install -m 644 \
    /etc/systemd/system/blackvue-ha-monitor.service \
    "$DEST/systemd/blackvue-ha-monitor.service"

# Failed recording marker cleanup backup

install -m 755 \
    /usr/local/bin/blackvue-failed-cleanup.py \
    "$DEST/monitoring/blackvue-failed-cleanup.py"

install -m 644 \
    /etc/systemd/system/blackvue-failed-cleanup.service \
    "$DEST/systemd/blackvue-failed-cleanup.service"

install -m 644 \
    /etc/systemd/system/blackvue-failed-cleanup.timer \
    "$DEST/systemd/blackvue-failed-cleanup.timer"

echo "Checking for possible embedded credentials..."

grep -RInE \
    'BEGIN .*PRIVATE KEY|ghp_|ghs_|github_pat_|password=|secret=' \
    "$DEST" || true

git add deployment-tools/

git --no-pager diff --cached

if git diff --cached --quiet; then
    echo "Management tools already up-to-date."
    exit 0
fi

echo
read -r -p "Reviewed all changes for credentials? Type YES to publish: " ANSWER

if [[ "$ANSWER" != "YES" ]]; then
    git restore --staged deployment-tools/
    echo "Upload cancelled. Local copies retained for review."
    exit 0
fi

git commit -m "Update BlackVue production management tools"

git push fork production-custom

echo "Management tools backed up successfully."
