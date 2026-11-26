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
    png_path = event_dir/'skymap.png'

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
    draw_skymap = False
    encoded_skymap = event.get('skymap')
    if notice['alert_type'] == 'RETRACTION':
        request['status'] = 'retracted'
    elif encoded_skymap:
        trigger_time = datetime.fromisoformat(event['time'])
        trigger_utc = trigger_time.astimezone(timezone.utc).isoformat()

        skymap_bytes = base64.b64decode(encoded_skymap)
        skymap_sha256 = hashlib.sha256(skymap_bytes).hexdigest()

        if png_path.exists() and request_path.exists():
            previous_request = json.loads(request_path.read_bytes())
            draw_skymap = previous_request.get('skymap_sha256') != skymap_sha256
        else:
            draw_skymap = True

        request_key = f'{superevent_id}{trigger_utc}{skymap_sha256}{simulated}'
        request_id = hashlib.sha256(request_key.encode()).hexdigest()
        request.update(trigger_utc=trigger_utc,
                       skymap_sha256=skymap_sha256,
                       status='ready',
                       skymap_file=skymap_path.name,
                       request_id=request_id)

    event_dir.mkdir(parents=True, exist_ok=True)
    if skymap_bytes is not None:
        temp_skymap_path = event_dir/'skymap.fits.tmp'
        temp_skymap_path.write_bytes(skymap_bytes)

        if draw_skymap:
            from masta_skymap import save_skymap_png
            save_skymap_png(temp_skymap_path, png_path, superevent_id)

        temp_skymap_path.replace(skymap_path)

    kafka_notice_path.write_bytes(notice_json_bytes)

    # Publish the complete request after writing the notice and sky map.
    temp_request_path = request_path.with_suffix('.tmp')
    temp_request_path.write_text(json.dumps(request, indent=2) + '\n', encoding='utf-8')
    temp_request_path.replace(request_path)

    print(f'{superevent_id}: {request["status"]} -> {request_path}', flush=True)
    return request_path


def listen_live(output_dir, credentials_file, allow_mock):
    from hop import Stream
    from hop.auth import load_auth, select_matching_auth

    broker = 'kafka.scimma.org'
    credentials = select_matching_auth(load_auth(credentials_file), broker)
    group = f'{credentials.username}-masta-gw-handoff'
    try:
        with Stream(auth=credentials).open(f'kafka://{broker}/igwn.gwalert', 
                                           'r',
                                           group_id=group, 
                                           ignoretest=not allow_mock) as consumer:
            print('Waiting for SCiMMA alerts on igwn.gwalert. Ctrl-C to stop.', flush=True)
            for message, metadata in consumer.read(metadata=True, autocommit=False):
                # Avro sky maps are bytes. The shared parser reads Base64 JSON.
                payload = json.dumps(message.content, default=lambda data: base64.b64encode(data).decode())
                parse_notice(payload.encode(), output_dir, allow_mock)
                consumer.mark_done(metadata, asynchronous=False)
    except KeyboardInterrupt:
        print('Stopped.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)

    live = modes.add_parser('live', help='Listen continuously to SCiMMA Kafka.')
    live.add_argument('--output-dir', required=True, type=Path)
    live.add_argument('--credentials', type=Path, help='SCiMMA auth.toml (defaults to Hop configuration).')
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
