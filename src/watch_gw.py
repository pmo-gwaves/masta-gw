"""Receive GW alerts and write telescope requests."""
import argparse
import base64
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def parse_notice(notice_json_bytes, output_dir, allow_mock=False):
    """Write a telescope request from Kafka or replay. Return its path or None if skipped."""
    notice = json.loads(notice_json_bytes)
    superevent_id = notice['superevent_id']
    if not re.fullmatch(r'(?:M|T)?S\d{6}[a-z]+', superevent_id):
        raise ValueError(f'Invalid superevent ID {superevent_id!r}.')

    event = notice.get('event') or {}
    simulated = superevent_id.startswith(('M', 'T')) or event.get('search') == 'MDC'
    if simulated and not allow_mock:
        return None

    event_dir = output_dir/superevent_id
    kafka_notice_path = event_dir/'kafka_notice.json'
    request_path = event_dir/'request.json'
    skymap_path = event_dir/'skymap.fits'

    # Compare alert times only if a previous notice was saved.
    if kafka_notice_path.exists():
        previous_notice = json.loads(kafka_notice_path.read_bytes())
        previous_notice_time = datetime.fromisoformat(previous_notice['time_created'])
        notice_time = datetime.fromisoformat(notice['time_created'])
        if notice_time < previous_notice_time:
            return None

    # Build a retracted, awaiting_skymap, or ready request.
    request = dict(event_id=superevent_id,
                   simulated=simulated,
                   status='awaiting_skymap',
                   skymap_file=None)
    skymap_bytes = None
    encoded_skymap = event.get('skymap')
    if notice['alert_type'] == 'RETRACTION':
        request['status'] = 'retracted'
    elif encoded_skymap:
        trigger_time = datetime.fromisoformat(event['time'])
        trigger_utc = trigger_time.astimezone(timezone.utc).isoformat()

        skymap_bytes = base64.b64decode(encoded_skymap)
        skymap_sha256 = hashlib.sha256(skymap_bytes).hexdigest()
        request_key = f'{superevent_id}{trigger_utc}{skymap_sha256}{simulated}'
        request_id = hashlib.sha256(request_key.encode()).hexdigest()
        request.update(trigger_utc=trigger_utc,
                       skymap_sha256=skymap_sha256,
                       status='ready',
                       skymap_file=skymap_path.name,
                       request_id=request_id)

    event_dir.mkdir(parents=True, exist_ok=True)
    kafka_notice_path.write_bytes(notice_json_bytes)
    if skymap_bytes is not None:
        skymap_path.write_bytes(skymap_bytes)

    # Publish the complete request after writing the notice and sky map.
    temp_request_path = request_path.with_suffix('.tmp')
    temp_request_path.write_text(json.dumps(request, indent=2) + '\n', encoding='utf-8')
    temp_request_path.replace(request_path)

    print(f'{superevent_id}: {request["status"]} -> {request_path}', flush=True)
    return request_path


def listen_live(output_dir, credentials_file, allow_mock):
    from gcn_kafka import Consumer

    credentials = json.loads(credentials_file.read_text())
    client_id = credentials.get('client_id')
    client_secret = credentials.get('client_secret')
    if not client_id or not client_secret:
        raise SystemExit(f'{credentials_file} must contain client_id and client_secret.')

    consumer = Consumer(client_id=client_id,
                        client_secret=client_secret,
                        config={'group.id': 'masta-gw-handoff',
                                'broker.address.family': 'v4',
                                'auto.offset.reset': 'latest',
                                'enable.auto.commit': False,
                                'enable.auto.offset.store': False})
    try:
        consumer.subscribe(['igwn.gwalert'])
        print('Waiting for Kafka alerts on igwn.gwalert. Ctrl-C to stop.', flush=True)
        while True:
            message = consumer.poll(timeout=1)
            if message is None:
                continue

            error = message.error()
            if error:
                raise RuntimeError(str(error))

            parse_notice(message.value(), output_dir, allow_mock)
            committed = consumer.commit(message=message, asynchronous=False)
            for partition in committed:
                if partition.error:
                    raise RuntimeError(f'Kafka offset commit failed: {partition.error}')
    except KeyboardInterrupt:
        print('Stopped.', flush=True)
    finally:
        consumer.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)

    live = modes.add_parser('live', help='Listen continuously to GCN Kafka.')
    live.add_argument('--output-dir', required=True, type=Path)
    live.add_argument('--credentials', required=True, type=Path,
                      help='Local JSON file with client_id and client_secret.')
    live.add_argument('--allow-kafka-mock', action='store_true', help='Accept simulated Kafka notices.')

    replay = modes.add_parser('replay', help='Read local notices and exit.')
    replay.add_argument('--output-dir', required=True, type=Path)
    replay.add_argument('--local-json-file', required=True, type=Path, help='Local alert JSON file.')

    args = parser.parse_args()
    if args.mode == 'live':
        listen_live(args.output_dir, args.credentials, args.allow_kafka_mock)
    else:
        parse_notice(args.local_json_file.read_bytes(), args.output_dir, allow_mock=True)

if __name__ == '__main__':
    main()
