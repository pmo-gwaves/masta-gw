"""Receive GW notices and write a provisional telescope handoff; do not operate the telescope."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import re
from pathlib import Path

import requests
from masta_skymap import read_skymap


def parse_notice(raw, root, allow_mock=False, high_profile_only=False):
    notice = json.loads(raw)
    sid = notice['superevent_id']
    if not re.fullmatch(r'(?:M|T)?S\d{6}[a-z]+', sid):
        raise ValueError('Invalid superevent ID.')
    event = notice.get('event') or {}
    simulated = sid.startswith(('M', 'T')) or event.get('search') == 'MDC'
    if simulated and not allow_mock:
        return
    folder = root / sid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'request.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    created = datetime.fromisoformat(notice['time_created'].replace('Z', '+00:00'))
    if previous and created < datetime.fromisoformat(previous['notice_time'].replace('Z', '+00:00')):
        return
    request = dict(schema='masta-gw-handoff-v1', event_id=sid,
                   notice_time=notice['time_created'], alert_type=notice['alert_type'],
                   simulated=simulated, status='awaiting_skymap', skymap_file=None)
    same = False
    if notice['alert_type'] == 'RETRACTION':
        request['status'] = 'retracted'
    elif event.get('skymap'):
        skymap = base64.b64decode(event['skymap'])
        sky = read_skymap(io.BytesIO(skymap))
        trigger = datetime.fromisoformat(event['time'].replace('Z', '+00:00'))
        if sky['metadata']['DATE-OBS']:
            map_time = datetime.fromisoformat(sky['metadata']['DATE-OBS'].replace('Z', '+00:00'))
            if map_time.tzinfo is None:
                map_time = map_time.replace(tzinfo=timezone.utc)
            if abs((map_time-trigger).total_seconds()) > 1:
                raise ValueError('Sky-map time disagrees with the trigger.')
        trigger = trigger.astimezone(timezone.utc).isoformat()
        checksum = hashlib.sha256(skymap).hexdigest()
        same = (previous.get('status') == 'ready' and previous.get('trigger_utc') == trigger
                and previous.get('skymap_sha256') == checksum
                and previous.get('simulated') == simulated)
        request.update(trigger_utc=trigger, skymap_sha256=checksum, status='ready',
                       skymap_file='skymap.fits', coordinate_system='ICRS',
                       request_id=hashlib.sha256((sid+trigger+checksum+str(simulated)).encode()).hexdigest())
        if high_profile_only:
            response = requests.get(f'https://gracedb.ligo.org/api/superevents/{sid}/', timeout=30)
            response.raise_for_status()
            if 'HIGH_PROFILE' not in response.json()['labels']:
                request.update(status='not_selected', skymap_file=None)
        if not same:
            (folder / 'skymap.fits').write_bytes(skymap)
    (folder / 'notice.json').write_bytes(raw)
    path.write_text(json.dumps(request, indent=2) + '\n')
    print(f'{sid}: {request["status"]} -> {path}', flush=True)
    if request['status'] == 'ready' and same:
        print('Sky map and trigger unchanged; no new observation request.', flush=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--replay', nargs='+', type=Path)
    parser.add_argument('--allow-mock', action='store_true')
    parser.add_argument('--high-profile-only', action='store_true')
    args = parser.parse_args()
    root = args.output_dir
    if args.replay:
        for path in args.replay:
            parse_notice(path.read_bytes(), root, args.allow_mock, args.high_profile_only)
        return

    from gcn_kafka import Consumer
    consumer = Consumer(client_id=os.environ['GCN_CLIENT_ID'],
                        client_secret=os.environ['GCN_CLIENT_SECRET'],
                        config={'group.id': 'masta-gw-handoff', 'auto.offset.reset': 'latest',
                                'enable.auto.commit': False, 'enable.auto.offset.store': False})
    try:
        consumer.subscribe(['igwn.gwalert'])
        print('Listening on igwn.gwalert; Ctrl-C to stop.', flush=True)
        while True:
            for message in consumer.consume(num_messages=1, timeout=1):
                if message.error():
                    raise RuntimeError(str(message.error()))
                parse_notice(message.value(), root, args.allow_mock, args.high_profile_only)
                consumer.commit(message=message, asynchronous=False)
    except KeyboardInterrupt:
        print('Stopped.', flush=True)
    finally:
        consumer.close()


if __name__ == '__main__':
    main()
