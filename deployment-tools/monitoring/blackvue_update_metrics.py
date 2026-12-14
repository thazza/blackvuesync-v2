#!/usr/bin/env python3

import json
import logging
import re
import subprocess

from datetime import datetime, timezone
from pathlib import Path

LOG = logging.getLogger(__name__)

ROOT = Path('/opt/blackvuesync-v2')
REPO = ROOT / 'upstream'
STATE = ROOT / 'deployment'
CONTAINER = 'blackvuesync-v2'

BINARY = {
    'payload_on': 'True',
    'payload_off': 'False'
}

TIMESTAMP = {'device_class': 'timestamp'}

UPDATE_SENSORS = {
    'installed_version': ('Installed Version', 'sensor', {}),
    'latest_version': ('Latest Upstream Version', 'sensor', {}),
    'production_image': ('Production Image', 'sensor', {}),
    'production_commit': ('Production Commit', 'sensor', {}),
    'local_git_commit': ('Local Git Commit', 'sensor', {}),
    'github_commit': ('GitHub Commit', 'sensor', {}),
    'github_pending_commits': ('GitHub Pending Commits', 'sensor', {}),
    'github_behind_commits': ('GitHub Behind Commits', 'sensor', {}),
    'github_synced': ('GitHub Synced', 'binary_sensor', BINARY),
    'update_status': ('Update Status', 'sensor', {}),
    'update_available': ('Update Available', 'binary_sensor', BINARY),
    'update_ready': ('Update Ready', 'binary_sensor', BINARY),
    'update_failed': ('Update Failed', 'binary_sensor',
                      {**BINARY, 'device_class': 'problem'}),
    'candidate_image': ('Candidate Image', 'sensor', {}),
    'candidate_version': ('Candidate Version', 'sensor', {}),
    'rollback_available': ('Rollback Available', 'binary_sensor', BINARY),
    'automatic_updates_enabled': ('Automatic Updates Enabled',
                                  'binary_sensor', BINARY),
    'last_update_check': ('Last Update Check', 'sensor', TIMESTAMP),
    'next_update_check': ('Next Update Check', 'sensor', TIMESTAMP),
    'next_candidate_preparation': ('Next Candidate Preparation',
                                   'sensor', TIMESTAMP),
}


def command(*args):
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=5,
            check=False
        )
        return proc.stdout.strip() if proc.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def git(*args):
    return command('git', '-C', str(REPO), *args)


def read_state(name):
    try:
        return (STATE / name).read_text().strip()
    except OSError:
        return None


def stable_release(ref):
    tags = git(
        'tag', '--merged', ref,
        '--list', 'v[0-9]*',
        '--sort=-version:refname'
    )

    for tag in (tags or '').splitlines():
        if re.fullmatch(r'v\d+\.\d+\.\d+', tag):
            return tag

    return None


def systemd_property(unit, prop):
    return command(
        'systemctl', 'show', unit,
        '--property=' + prop, '--value'
    )


def systemd_timestamp(unit, prop):
    value = systemd_property(unit, prop)

    if not value or value in ('n/a', '0'):
        return None

    epoch = command('date', '-d', value, '+%s')

    try:
        return datetime.fromtimestamp(
            int(epoch), timezone.utc
        ).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None



UPDATE_SENSORS.update({
    'failed_cleanup_last_run': (
        'Failed Cleanup Last Run', 'sensor', TIMESTAMP
    ),
    'failed_cleanup_checked': (
        'Failed Cleanup Checked', 'sensor', {}
    ),
    'failed_cleanup_expired': (
        'Failed Cleanup Expired', 'sensor', {}
    ),
    'failed_cleanup_deleted': (
        'Failed Cleanup Deleted', 'sensor', {}
    ),
    'failed_cleanup_errors': (
        'Failed Cleanup Errors', 'sensor', {}
    ),
    'failed_cleanup_skipped': (
        'Failed Cleanup Skipped', 'sensor', {}
    ),
    'failed_cleanup_successful': (
        'Failed Cleanup Successful', 'binary_sensor', BINARY
    ),
    'failed_cleanup_next_run': (
        'Failed Cleanup Next Run', 'sensor', TIMESTAMP
    ),
    'failed_cleanup_enabled': (
        'Failed Cleanup Enabled', 'binary_sensor', BINARY
    ),
})


def cleanup_metrics():
    result = {
        key: None for key in UPDATE_SENSORS
        if key.startswith('failed_cleanup_')
    }

    service = 'blackvue-failed-cleanup.service'
    timer = 'blackvue-failed-cleanup.timer'

    result['failed_cleanup_next_run'] = systemd_timestamp(
        timer, 'NextElapseUSecRealtime'
    )

    enabled = systemd_property(timer, 'UnitFileState')
    active = systemd_property(timer, 'ActiveState')

    if enabled and active:
        result['failed_cleanup_enabled'] = (
            enabled in ('enabled', 'enabled-runtime')
            and active == 'active'
        )

    service_result = systemd_property(service, 'Result')
    exit_status = systemd_property(service, 'ExecMainStatus')
    condition = systemd_property(service, 'ConditionResult')
    active_state = systemd_property(service, 'ActiveState')

    last_start = systemd_timestamp(
        service, 'ExecMainStartTimestamp'
    )

    result['failed_cleanup_last_run'] = last_start

    raw = command(
        'journalctl',
        '-u', service,
        '--grep=BLACKVUE_CLEANUP_RESULT=',
        '-n', '1',
        '-o', 'cat',
        '--no-pager'
    )

    if raw:
        try:
            marker = 'BLACKVUE_CLEANUP_RESULT='
            line = next(
                line for line in reversed(raw.splitlines())
                if marker in line
            )

            data = json.loads(line.split(marker, 1)[1])

            if data.get('mode') == 'delete':
                timestamp = data.get('timestamp')
                current_run = True

                if last_start and timestamp:
                    current_run = (
                        datetime.fromisoformat(timestamp)
                        >= datetime.fromisoformat(last_start)
                    )

                if current_run:
                    result['failed_cleanup_last_run'] = timestamp

                    for key in (
                        'checked', 'expired', 'deleted',
                        'errors', 'skipped'
                    ):
                        result['failed_cleanup_' + key] = data.get(key)

                    result['failed_cleanup_successful'] = (
                        data.get('successful') is True
                        and service_result == 'success'
                        and exit_status == '0'
                    )

        except (ValueError, TypeError, StopIteration):
            LOG.warning('Unable to parse cleanup result')

    if active_state in ('activating', 'active'):
        result['failed_cleanup_successful'] = None

    elif (
        service_result not in (None, 'success')
        or exit_status not in (None, '0')
        or condition == 'no'
    ):
        result['failed_cleanup_successful'] = False

    return result


def update_metrics():
    result = {key: None for key in UPDATE_SENSORS}

    # Running Docker image and source revision.
    raw = command('docker', 'inspect', CONTAINER)

    if raw:
        container = json.loads(raw)[0]
        config = container.get('Config') or {}
        labels = config.get('Labels') or {}

        result['production_image'] = config.get('Image')

        revision = labels.get(
            'org.opencontainers.image.revision'
        )

        version = labels.get(
            'org.opencontainers.image.version'
        )

        image_id = container.get('Image', '')

        # Known original rebuilt image without revision labels.
        if image_id.startswith('sha256:84f0b1302bd3'):
            revision = revision or '3f5b4fa'
            version = version or 'v3.3.0'

        if not version and revision:
            version = stable_release(revision)

        result['installed_version'] = version
        result['production_commit'] = (
            revision[:12] if revision else None
        )

    # Local and last-fetched GitHub source.
    local = git('rev-parse', 'production-custom')
    remote = git('rev-parse', 'fork/production-custom')

    result['local_git_commit'] = local[:12] if local else None
    result['github_commit'] = remote[:12] if remote else None

    counts = git(
        'rev-list', '--left-right', '--count',
        'production-custom...fork/production-custom'
    )

    if counts:
        ahead, behind = map(int, counts.split())

        result['github_pending_commits'] = ahead
        result['github_behind_commits'] = behind
        result['github_synced'] = ahead == 0 and behind == 0

    latest = stable_release('origin/main')
    result['latest_version'] = latest

    installed = result['installed_version']

    if installed and latest:
        pattern = r'v?(\d+)\.(\d+)\.(\d+)'
        current_match = re.fullmatch(pattern, installed)
        latest_match = re.fullmatch(pattern, latest)

        if current_match and latest_match:
            current_tuple = tuple(map(int, current_match.groups()))
            latest_tuple = tuple(map(int, latest_match.groups()))

            result['update_available'] = latest_tuple > current_tuple

    # Candidate preparation.
    status = read_state('update-status') or 'not-checked'

    result['update_status'] = status

    result['update_failed'] = status in (
        'failed',
        'merge-conflict',
        'deployment-failed',
        'deployed-source-pending',
        'deployed-push-pending'
    )

    result['update_ready'] = False

    ready = read_state('update-ready')

    if ready and status == 'ready':
        fields = ready.splitlines()

        if len(fields) == 6:
            version, branch, commit, image, image_id, base = fields

            actual_id = command(
                'docker', 'image', 'inspect', image,
                '--format', '{{.Id}}'
            )

            branch_commit = git('rev-parse', branch)

            if (
                local == base
                and actual_id == image_id
                and branch_commit == commit
            ):
                result['candidate_version'] = version
                result['candidate_image'] = image
                result['update_ready'] = True
            else:
                result['update_status'] = 'candidate-stale'

    # Rollback resources.
    previous = read_state('previous-container')
    backup = read_state('previous-backup')

    result['rollback_available'] = False

    if previous and backup:
        previous_id = command(
            'docker', 'inspect', previous,
            '--format', '{{.Id}}'
        )

        result['rollback_available'] = bool(
            previous_id
            and (Path(backup) / 'config.tar.gz').is_file()
        )

    # Automatic scheduling.
    enabled = systemd_property(
        'blackvue-prepare-update.timer',
        'UnitFileState'
    )

    active = systemd_property(
        'blackvue-prepare-update.timer',
        'ActiveState'
    )

    if enabled and active:
        result['automatic_updates_enabled'] = (
            enabled in ('enabled', 'enabled-runtime')
            and active == 'active'
        )

    check_result = systemd_property(
        'blackvue-update-check.service', 'Result'
    )

    if check_result == 'success':
        result['last_update_check'] = systemd_timestamp(
            'blackvue-update-check.service',
            'ExecMainExitTimestamp'
        )

    result['next_update_check'] = systemd_timestamp(
        'blackvue-update-check.timer',
        'NextElapseUSecRealtime'
    )

    result['next_candidate_preparation'] = systemd_timestamp(
        'blackvue-prepare-update.timer',
        'NextElapseUSecRealtime'
    )

    result.update(cleanup_metrics())

    return result
