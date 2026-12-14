# BlackVue Production Manager

Management tools for a customised BlackVue Sync v2 deployment
with HLS playback and Intel VAAPI hardware acceleration.

## Features

- Upstream release monitoring
- Git-based customisation management
- Candidate release merging
- Docker image building
- Automated Python and FFmpeg validation
- Intel VAAPI hardware encoding tests
- Production deployment
- Configuration backups
- Automatic rollback on detected deployment failures
- Manual rollback
- GitHub App authentication
- Daily systemd update checks

## Installation

Run as root:

    bash deployment-tools/install.sh

## Management commands

    blackvue status
    blackvue check
    blackvue update
    blackvue build
    blackvue test IMAGE
    blackvue deploy IMAGE
    blackvue rollback
    blackvue push
    blackvue logs
    blackvue restart
    blackvue auth
    blackvue history

## Repository layout

The original developer repository is configured as origin.
The customised GitHub repository is configured as fork.

The production-custom branch contains the customised source.

## External configuration

The following files must be restored separately:

    /etc/blackvue-github/app.env
    /etc/blackvue-github/private-key.pem
    /opt/blackvuesync-v2/deployment/production.env
    /opt/blackvuesync-v2/config/

These files may contain sensitive information and must not be
committed to a public GitHub repository.

## Persistent storage

    /opt/blackvuesync-v2/config
    /opt/blackvuesync-v2/playback-cache
    /recordings

## Hardware acceleration

    /dev/dri/renderD128
    LIBVA_DRIVER_NAME=iHD

The deployment currently assumes an Intel-compatible VAAPI device.

## Update policy

Upstream updates are checked daily at 6 am Australia/Sydney time.

New releases are merged into candidate branches for review.
Candidate images must pass testing before production deployment.

Production deployment requires manual approval.

## Security

GitHub App installation tokens are generated dynamically.
Private signing keys and access tokens must never be committed.

## Recovery limitations

This repository contains application source and management tools.
It is not a backup of recordings, databases, credentials,
persistent configuration or Docker images.

The deployment and rollback tools require compatible storage,
Docker configuration and GPU access on the destination host.

## Automated candidate preparation

The candidate preparation timer runs daily at 6:10 am
Australia/Sydney time.

    systemctl enable --now blackvue-prepare-update.timer

Additional management commands:

    blackvue prepare
    blackvue ready
    blackvue promote
    blackvue backup-tools
    blackvue doctor
    blackvue cleanup

Candidate updates are built in a separate Git worktree,
tested and uploaded to a dedicated GitHub branch.

Production deployment requires manual approval.

The cleanup command is report-only and does not delete data.

## Home Assistant MQTT monitoring

The monitoring service publishes application health,
recording storage, synchronisation activity, GitHub status,
upstream version information and candidate build status.

Installed files:

    /usr/local/bin/blackvue_ha_monitor.py
    /usr/local/bin/blackvue_update_metrics.py

Required Python dependencies on Debian:

    apt install python3-requests python3-paho-mqtt

Restore the following protected configuration files
from a separate secure backup:

    /etc/blackvue-monitor/mqtt.env
    /etc/blackvue-monitor/blackvue-login.json

After restoring credentials and checking the server-specific
network and filesystem settings, enable monitoring:

    systemctl enable --now blackvue-ha-monitor.service

Check service operation:

    systemctl status blackvue-ha-monitor.service
    journalctl -u blackvue-ha-monitor.service -n 50

MQTT discovery creates entities under the existing
BlackVue Sync LXC112 Home Assistant device.

Never commit MQTT passwords, BlackVue login credentials,
authentication tokens or private signing keys.

## Failed recording marker cleanup

Expired BlackVue .failed markers are removed daily
at 3:00 am Australia/Sydney time.

The retention period is seven days.

The cleanup service uses setpriv to execute as UID
and GID 1000 without requiring a local user account.

The recordings filesystem must be mounted and UID 1000
must have appropriate filesystem access.

Verify permissions before enabling automatic deletion.

Dry-run inspection:

    setpriv --reuid=1000 --regid=1000 --clear-groups \
        /usr/bin/python3 /usr/local/bin/blackvue-failed-cleanup.py

Enable the automatic timer after successful validation:

    systemctl enable --now blackvue-failed-cleanup.timer

Review cleanup logs:

    journalctl -u blackvue-failed-cleanup.service -n 50

The Home Assistant MQTT monitor publishes cleanup
statistics, execution status and the next scheduled run.

Do not recursively change ownership or permissions
on the recordings filesystem during recovery.

