#!/usr/bin/env bash

set -euo pipefail

if [[ "$EUID" -ne 0 ]]; then
    echo "ERROR: Run this installer as root."
    exit 1
fi

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE="/opt/blackvuesync-v2"

echo "Installing BlackVue Production Manager"

install -d -m 755 "$BASE/scripts"
install -d -m 700 "$BASE/deployment"
install -d -m 700 "$BASE/backups"
install -d -m 700 /etc/blackvue-github

for script in \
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
    install -m 700 \
        "$SOURCE/$script" \
        "$BASE/scripts/$script"
done

install -m 755 \
    "$SOURCE/blackvue" \
    /usr/local/bin/blackvue

install -m 644 \
    "$SOURCE/systemd/blackvue-update-check.service" \
    /etc/systemd/system/

install -m 644 \
    "$SOURCE/systemd/blackvue-update-check.timer" \
    /etc/systemd/system/

install -m 644 \
    "$SOURCE/systemd/blackvue-prepare-update.service" \
    /etc/systemd/system/

install -m 644 \
    "$SOURCE/systemd/blackvue-prepare-update.timer" \
    /etc/systemd/system/

# Home Assistant MQTT monitoring

install -d -m 700 /etc/blackvue-monitor

install -m 755 \
    "$SOURCE/monitoring/blackvue_ha_monitor.py" \
    /usr/local/bin/blackvue_ha_monitor.py

install -m 644 \
    "$SOURCE/monitoring/blackvue_update_metrics.py" \
    /usr/local/bin/blackvue_update_metrics.py

install -m 644 \
    "$SOURCE/systemd/blackvue-ha-monitor.service" \
    /etc/systemd/system/

# Failed recording marker cleanup

install -m 755 \
    "$SOURCE/monitoring/blackvue-failed-cleanup.py" \
    /usr/local/bin/blackvue-failed-cleanup.py

install -m 644 \
    "$SOURCE/systemd/blackvue-failed-cleanup.service" \
    /etc/systemd/system/

install -m 644 \
    "$SOURCE/systemd/blackvue-failed-cleanup.timer" \
    /etc/systemd/system/

systemctl daemon-reload

echo
echo "Management tools installed successfully."
echo
echo "Before enabling automatic updates:"
echo "  1. Restore Git repository and remotes."
echo "  2. Restore GitHub App configuration and signing key."
echo "  3. Restore production environment and configuration."
echo "  4. Verify Docker and GPU access."
echo "  5. Run blackvue auth and blackvue status."
echo
echo "Enable update monitoring with:"
echo "systemctl enable --now blackvue-update-check.timer"
