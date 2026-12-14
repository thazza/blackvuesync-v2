#!/usr/bin/env python3
"""Read-only BlackVue Sync monitoring, published via Home Assistant MQTT discovery."""
import json
import logging
import os
import re
import sqlite3
import subprocess
import time
import urllib.request
import requests
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

LOG = logging.getLogger('blackvue-monitor')
BASE = 'blackvue/monitor'
DISCOVERY = 'homeassistant'
DB = Path('/opt/blackvuesync-v2/config/stats.db')
APP_LOG = Path('/opt/blackvuesync-v2/config/logs/blackvuesync.log')
RECORDINGS = Path('/recordings')
DOWNLOAD_RE = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+: INFO Downloaded recording\s*:\s*(\S+)\s*\(([^)]*)\)')


def envfile(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            result[k.strip()] = v.strip().strip('"').strip("'")
    return result


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def db_metrics():
    result = {'last_run': None, 'last_successful_run': None, 'runs_24h': 0,
              'successful_runs_24h': 0, 'files_24h': 0, 'download_gib_24h': 0,
              'last_run_success': None, 'last_run_failed_markers': None,
              'last_successful_recorded_run': None, 'last_successful_download': None}
    if not DB.is_file():
        return result
    uri = f'file:{DB}?mode=ro'
    with sqlite3.connect(uri, uri=True, timeout=3) as conn:
        last = conn.execute('SELECT ts_seconds, success, failed_markers FROM runs ORDER BY ts_seconds DESC LIMIT 1').fetchone()
        successful = conn.execute('SELECT MAX(ts_seconds) FROM runs WHERE success=1 AND dry_run=0').fetchone()[0]
        successful_any = conn.execute('SELECT MAX(ts_seconds) FROM runs WHERE success=1').fetchone()[0]
        successful_download = conn.execute('SELECT MAX(ts_seconds) FROM runs WHERE success=1 AND dry_run=0 AND files>0').fetchone()[0]
        window = conn.execute('SELECT COUNT(*), COALESCE(SUM(CASE WHEN success=1 THEN 1 ELSE 0 END),0), COALESCE(SUM(CASE WHEN dry_run=0 THEN files ELSE 0 END),0), COALESCE(SUM(CASE WHEN dry_run=0 THEN bytes ELSE 0 END),0) FROM runs WHERE ts_seconds>=?', (time.time()-86400,)).fetchone()
    if last:
        result.update(last_run=iso(last[0]), last_run_success=bool(last[1]), last_run_failed_markers=last[2])
    result.update(last_successful_run=iso(successful), last_successful_recorded_run=iso(successful_any), last_successful_download=iso(successful_download), runs_24h=window[0], successful_runs_24h=window[1], files_24h=window[2], download_gib_24h=round(window[3]/(1024**3), 3))
    return result


def log_metrics():
    result = {'last_download': None, 'last_download_name': None, 'downloads_24h': 0, 'last_download_camera': None}
    if not APP_LOG.is_file():
        return result
    # Stream rather than reading a potentially huge log into memory.
    cutoff = time.time() - 86400
    newest = 0
    with APP_LOG.open('r', encoding='utf-8', errors='replace') as f:
        for line in f:
            match = DOWNLOAD_RE.match(line)
            if not match:
                continue
            # BlackVue log timestamps are configured for Australia/Sydney.
            try:
                from zoneinfo import ZoneInfo
                stamp = datetime.strptime(match.group(1), '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Australia/Sydney')).timestamp()
            except (ValueError, KeyError):
                continue
            if stamp >= cutoff:
                result['downloads_24h'] += 1
            if stamp > newest:
                newest = stamp
                result.update(last_download=iso(stamp), last_download_name=match.group(2), last_download_camera=match.group(3))
    return result


def status_metrics():
    result = {'app_ready': False, 'docker_running': False, 'storage_used_percent': None,
              'storage_free_gib': None, 'storage_used_gib': None, 'storage_total_gib': None}
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=5) as response:
            payload = json.load(response)
        result['app_ready'] = payload.get('status') == 'ready' and payload.get('settings_loaded') is True
    except Exception as exc:
        LOG.warning('Application readiness probe failed: %s', exc)
    try:
        proc = subprocess.run(['docker', 'inspect', '--format', '{{.State.Running}}', 'blackvuesync-v2'], capture_output=True, text=True, timeout=5, check=True)
        result['docker_running'] = proc.stdout.strip() == 'true'
    except Exception as exc:
        LOG.warning('Docker inspect failed: %s', exc)
    try:
        stat = os.statvfs(RECORDINGS)
        total = stat.f_blocks * stat.f_frsize
        free = stat.f_bavail * stat.f_frsize
        used = (stat.f_blocks - stat.f_bfree) * stat.f_frsize
        result.update(storage_total_gib=round(total / (1024**3), 2), storage_free_gib=round(free / (1024**3), 2), storage_used_gib=round(used / (1024**3), 2), storage_used_percent=round(100 * used / total, 1) if total else None)
    except Exception as exc:
        LOG.warning('Storage check failed: %s', exc)
    return result


SENSORS = {
    'live_sync_state': ('Live Sync State', 'sensor', {}),
    'sync_activity_status': ('Sync Activity Status', 'sensor', {}),
    'sync_possibly_stalled': ('Sync Possibly Stalled', 'binary_sensor',
                              {'payload_on': 'True', 'payload_off': 'False'}),
    'sync_last_progress': ('Sync Last Progress', 'sensor',
                           {'device_class': 'timestamp'}),

    'live_sync_percent': ('Live Sync Progress', 'sensor', {'unit_of_measurement': '%', 'state_class': 'measurement'}),
    'live_file_percent': ('Current File Progress', 'sensor', {'unit_of_measurement': '%', 'state_class': 'measurement'}),
    'live_filename': ('Current Download Filename', 'sensor', {}),
    'live_camera': ('Current Download Direction', 'sensor', {}),
    'live_speed_mib': ('Current Download Speed', 'sensor', {'unit_of_measurement': 'MiB/s', 'state_class': 'measurement'}),
    'live_eta_seconds': ('Current Download ETA', 'sensor', {'unit_of_measurement': 's', 'state_class': 'measurement'}),
    'live_files_completed': ('Current Sync Files Completed', 'sensor', {'state_class': 'measurement'}),
    'live_files_total': ('Current Sync Files Total', 'sensor', {'state_class': 'measurement'}),
    'live_files_failed': ('Current Sync Files Failed', 'sensor', {'state_class': 'measurement'}),
    'updated_at': ('Monitor Heartbeat', 'sensor', {'device_class': 'timestamp', 'expire_after': 180}),
    'app_ready': ('Application Ready', 'binary_sensor', {'device_class': 'connectivity', 'payload_on': 'True', 'payload_off': 'False'}),
    'docker_running': ('Docker Running', 'binary_sensor', {'device_class': 'running', 'payload_on': 'True', 'payload_off': 'False'}),
    'last_run': ('Last Recorded Sync', 'sensor', {'device_class': 'timestamp'}),
    'last_successful_run': ('Last Successful Sync', 'sensor', {'device_class': 'timestamp'}),
    'last_successful_recorded_run': ('Last Successful Recorded Run', 'sensor', {'device_class': 'timestamp'}),
    'last_successful_download': ('Last Successful Download Run', 'sensor', {'device_class': 'timestamp'}),
    'last_run_success': ('Last Recorded Sync Successful', 'binary_sensor', {'payload_on': 'True', 'payload_off': 'False'}),
    'last_run_failed_markers': ('Last Run Failed Markers', 'sensor', {'state_class': 'measurement'}),
    'runs_24h': ('Sync Runs 24h', 'sensor', {'state_class': 'measurement'}),
    'successful_runs_24h': ('Successful Sync Runs 24h', 'sensor', {'state_class': 'measurement'}),
    'files_24h': ('Files in Recorded Runs 24h', 'sensor', {'state_class': 'measurement'}),
    'download_gib_24h': ('Data in Recorded Runs 24h', 'sensor', {'unit_of_measurement': 'GiB', 'state_class': 'measurement'}),
    'last_download': ('Last Download', 'sensor', {'device_class': 'timestamp'}),
    'last_download_name': ('Last Download Filename', 'sensor', {}),
    'last_download_camera': ('Last Download Camera', 'sensor', {}),
    'downloads_24h': ('Completed Downloads in Log 24h', 'sensor', {'state_class': 'measurement'}),
    'storage_used_percent': ('Storage Used', 'sensor', {'unit_of_measurement': '%', 'state_class': 'measurement'}),
    'storage_free_gib': ('Storage Free', 'sensor', {'unit_of_measurement': 'GiB', 'state_class': 'measurement'}),
    'storage_used_gib': ('Storage Used GiB', 'sensor', {'unit_of_measurement': 'GiB', 'state_class': 'measurement'}),
    'storage_total_gib': ('Storage Total', 'sensor', {'unit_of_measurement': 'GiB', 'state_class': 'measurement'}),
}


from blackvue_update_metrics import (
    UPDATE_SENSORS,
    update_metrics,
)

SENSORS.update(UPDATE_SENSORS)


def publish_discovery(client):
    device = {'identifiers': ['blackvue_sync_lxc112'], 'name': 'BlackVue Sync LXC112', 'manufacturer': 'BlackVue Sync', 'model': 'Docker on Proxmox LXC112', 'configuration_url': 'http://192.168.1.41:8080/viewer'}
    for key, (name, component, extra) in SENSORS.items():
        config = {'name': name, 'unique_id': f'blackvue_monitor_{key}', 'object_id': f'blackvue_{key}',
                  'state_topic': f'{BASE}/state', 'value_template': '{{ value_json.' + key + ' }}',
                  'availability_topic': f'{BASE}/availability', 'device': device, **extra}
        client.publish(f'{DISCOVERY}/{component}/blackvue_monitor/{key}/config', json.dumps(config), qos=1, retain=True).wait_for_publish(timeout=10)


def blackvue_live_metrics(session, credentials):
    """Query authenticated progress; reauthenticate on expired session."""
    url = 'http://127.0.0.1:8080/api/sync/progress'
    response = session.get(url, timeout=4, allow_redirects=False)
    if response.status_code == 401:
        from html.parser import HTMLParser

        class CSRFParser(HTMLParser):
            token = None

            def handle_starttag(self, tag, attrs):
                if tag == 'input':
                    fields = dict(attrs)
                    if fields.get('name') == 'csrf_token':
                        self.token = fields.get('value')

        login_page = session.get(
            'http://127.0.0.1:8080/login',
            timeout=8,
            allow_redirects=False,
        )
        login_page.raise_for_status()

        parser = CSRFParser()
        parser.feed(login_page.text)
        if not parser.token:
            raise RuntimeError('BlackVue login CSRF token missing')

        login = session.post(
            'http://127.0.0.1:8080/login',
            data={'username': credentials['username'],
                  'password': credentials['password'],
                  'csrf_token': parser.token,
                  'next': '/'},
            timeout=8, allow_redirects=False,
        )
        if login.status_code not in (302, 303) or not session.cookies:
            raise RuntimeError('BlackVue login rejected; check credentials')
        response = session.get(url, timeout=4, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise RuntimeError('BlackVue API returned HTTP %s' % response.status_code)
    data = response.json()
    current = data.get('current_file') or {}
    state = data.get('state') or 'unknown'
    active = state == 'running'
    idle = state in ('idle', 'completed', 'success', 'finished')
    direction = current.get('direction')
    names = {'F': 'Front', 'R': 'Rear', 'I': 'Interior', 'O': 'Other'}
    return {
        'live_sync_state': state,
        'live_sync_percent': round(float(data['percent']), 1) if active and data.get('percent') is not None else (0 if idle else None),
        'live_file_percent': round(float(current['percent']), 1) if active and current.get('percent') is not None else (0 if idle else None),
        'live_filename': current.get('filename') if active else None,
        'live_camera': names.get(direction, direction) if active else None,
        'live_speed_mib': round((current.get('bytes_per_second') or 0) / 1048576, 2) if active and current else (0 if idle else None),
        'live_eta_seconds': round(current['eta_seconds']) if active and current.get('eta_seconds') is not None else (0 if idle else None),
        'live_files_completed': data.get('files_completed') if active else (0 if idle else None),
        'live_files_total': data.get('files_total') if active else (0 if idle else None),
        'live_files_failed': data.get('files_failed') if active else (0 if idle else None),
    }



class SyncActivityTracker:
    STALL_SECONDS = 600

    def __init__(self):
        self.last_signature = None
        self.last_change = None
        self.last_progress = None
        self.running = False

    def update(self, data, now):
        state = data.get('live_sync_state')

        if state == 'unavailable' or state == 'unknown':
            self.running = False
            self.last_signature = None
            self.last_change = None
            return {
                'sync_activity_status': 'Unavailable',
                'sync_possibly_stalled': False,
                'sync_last_progress': self.last_progress,
            }

        if state != 'running':
            self.running = False
            self.last_signature = None
            self.last_change = None
            return {
                'sync_activity_status': 'Idle',
                'sync_possibly_stalled': False,
                'sync_last_progress': self.last_progress,
            }

        signature = (
            data.get('live_filename'),
            data.get('live_sync_percent'),
            data.get('live_file_percent'),
            data.get('live_files_completed'),
            data.get('live_files_failed'),
        )

        if not self.running or signature != self.last_signature:
            self.last_change = now
            self.last_progress = iso(time.time())
            self.last_signature = signature

        self.running = True

        stalled = (
            self.last_change is not None
            and now - self.last_change >= self.STALL_SECONDS
        )

        if stalled:
            status = 'Possibly stalled'
        elif data.get('live_filename'):
            status = 'Downloading'
        else:
            status = 'Processing'

        return {
            'sync_activity_status': status,
            'sync_possibly_stalled': stalled,
            'sync_last_progress': self.last_progress,
        }


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    settings = envfile('/etc/blackvue-monitor/mqtt.env')
    credential_path = Path('/etc/blackvue-monitor/blackvue-login.json')
    if not credential_path.is_file():
        raise RuntimeError('Create protected /etc/blackvue-monitor/blackvue-login.json first')
    credentials = json.loads(credential_path.read_text())
    activity_tracker = SyncActivityTracker()
    session = requests.Session()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='blackvue-lxc112-monitor')
    if settings.get('MQTT_USERNAME'):
        client.username_pw_set(settings['MQTT_USERNAME'], settings.get('MQTT_PASSWORD') or None)
    client.will_set(f'{BASE}/availability', 'offline', qos=1, retain=True)
    client.connect(settings.get('MQTT_HOST', '192.168.30.240'), int(settings.get('MQTT_PORT', '1883')), keepalive=60)
    client.loop_start()
    try:
        publish_discovery(client)
        client.publish(f'{BASE}/availability', 'online', qos=1, retain=True).wait_for_publish(timeout=10)
        payload = {}
        next_slow = 0.0
        last_auth_warning = 0.0
        while True:
            tick = time.monotonic()
            if tick >= next_slow:
                payload['updated_at'] = iso(time.time())
                for function in (status_metrics, db_metrics, log_metrics, update_metrics):
                    try:
                        payload.update(function())
                    except Exception:
                        LOG.exception('Monitoring source failed: %s', function.__name__)
                next_slow = tick + 60
                LOG.info('Published metrics: ready=%s, downloads_24h=%s', payload.get('app_ready'), payload.get('downloads_24h'))
            try:
                payload.update(blackvue_live_metrics(session, credentials))
            except Exception as exc:
                # Preserve all existing metrics, but do not present stale live progress.
                for key in ('live_sync_state', 'live_sync_percent', 'live_file_percent',
                            'live_filename', 'live_camera', 'live_speed_mib',
                            'live_eta_seconds', 'live_files_completed',
                            'live_files_total', 'live_files_failed'):
                    payload[key] = 'unavailable' if key == 'live_sync_state' else None
                if tick - last_auth_warning > 60:
                    LOG.warning('Live progress query failed: %s', type(exc).__name__)
                    last_auth_warning = tick
            payload.update(activity_tracker.update(payload, tick))
            client.publish(f'{BASE}/state', json.dumps(payload), qos=1, retain=True).wait_for_publish(timeout=10)
            time.sleep(5)
    finally:
        session.close()
        client.publish(f'{BASE}/availability', 'offline', qos=1, retain=True)
        client.disconnect()
        client.loop_stop()


if __name__ == '__main__':
    main()
