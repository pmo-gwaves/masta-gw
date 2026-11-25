"""Receive GW notices and write a request to telescope."""
import argparse
import base64
import hashlib
import json, re
import os
from datetime import datetime, timezone
from pathlib import Path



def parse_notice(notice_json_path, output_dir, allow_mock=False):
    """Read a local alert file and write its telescope request."""
    return parse_notice_bytes(notice_json_path.read_bytes(), output_dir, allow_mock)


def parse_notice_bytes(notice_json_bytes, output_dir, allow_mock=False):
    """Turn alert JSON bytes into a telescope request under output_dir.

    Return the path to request.json, or None if the alert was skipped.
    """
    # Read the alert and skip simulations unless requested.
    notice_fields = json.loads(notice_json_bytes)
    superevent_id = notice_fields['superevent_id']
    if not re.fullmatch(r'(?:M|T)?S\d{6}[a-z]+', superevent_id):
        raise ValueError('Invalid superevent ID.')
    event_fields = notice_fields.get('event') or {}

    simulated = superevent_id.startswith(('M', 'T')) or event_fields.get('search') == 'MDC'
    if simulated and not allow_mock:
        return

    # Keep the newest request for this event.
    event_dir = output_dir/superevent_id
    request_path = event_dir/'request.json'
    previous_request = json.loads(request_path.read_bytes()) if request_path.exists() else {}
    previous_notice_path = event_dir/'notice.json'
    previous_notice_time = previous_request.get('notice_time')
    if previous_notice_path.exists():
        previous_notice_time = json.loads(previous_notice_path.read_bytes())['time_created']
    notice_issued_at = datetime.fromisoformat(notice_fields['time_created'])
    if previous_notice_time and notice_issued_at < datetime.fromisoformat(previous_notice_time):
        return

    # Keep the original GCN metadata in notice.json.
    alert_type = notice_fields['alert_type']
    files_to_publish = {'notice.json': notice_json_bytes}
    request = dict(event_id=superevent_id, simulated=simulated,
                   status='awaiting_skymap', skymap_file=None)
    if alert_type == 'RETRACTION':
        request['status'] = 'retracted'
    elif event_fields.get('skymap'):
        skymap_bytes = base64.b64decode(event_fields['skymap'])
        trigger_utc = datetime.fromisoformat(event_fields['time']).astimezone(timezone.utc).isoformat()
        skymap_sha256 = hashlib.sha256(skymap_bytes).hexdigest()
        request_key = f'{superevent_id}{trigger_utc}{skymap_sha256}{simulated}'
        request_id = hashlib.sha256(request_key.encode()).hexdigest()
        request.update(trigger_utc=trigger_utc,
                       skymap_sha256=skymap_sha256,
                       status='ready',
                       skymap_file='skymap.fits',
                       request_id=request_id)
        if previous_request.get('request_id') != request_id:
            files_to_publish['skymap.fits'] = skymap_bytes

    # Publish the request last so readers telescope a complete handoff.
    files_to_publish['request.json'] = (json.dumps(request, indent=2)+'\n').encode()
    event_dir.mkdir(parents=True, exist_ok=True)
    for filename, file_bytes in files_to_publish.items():
        output_path = event_dir/filename
        temporary_path = output_path.with_suffix('.tmp')
        temporary_path.write_bytes(file_bytes)
        temporary_path.replace(output_path)
    print(f'{superevent_id}: {request["status"]} -> {request_path}', flush=True)
    return request_path


def listen_live(output_dir, allow_mock):
    from gcn_kafka import Consumer

    consumer = Consumer(client_id=os.environ['GCN_CLIENT_ID'],
                        client_secret=os.environ['GCN_CLIENT_SECRET'],
                        config={'group.id': 'masta-gw-handoff',
                                'auto.offset.reset': 'latest',
                                'enable.auto.commit': False,
                                'enable.auto.offset.store': False})
    try:
        consumer.subscribe(['igwn.gwalert'])
        print('Listening on igwn.gwalert; Ctrl-C to stop.', flush=True)
        while True:
            for message in consumer.consume(num_messages=1, timeout=1):
                if message.error():
                    raise RuntimeError(str(message.error()))
                parse_notice_bytes(message.value(), output_dir, allow_mock)
                consumer.commit(message=message, asynchronous=False)
    except KeyboardInterrupt:
        print('Stopped.', flush=True)
    finally:
        consumer.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)

    live = modes.add_parser('live', help='Listen continuously to GCN Kafka.')
    live.add_argument('--output-dir', required=True, type=Path)
    live.add_argument('--allow-kafka-mock', action='store_true', help='Accept simulated Kafka notices.')

    replay = modes.add_parser('replay', help='Read local notices and exit.')
    replay.add_argument('--output-dir', required=True, type=Path)
    replay.add_argument('--local-json-file', required=True, type=Path, help='Local alert JSON file.')

    args = parser.parse_args()
    if args.mode == 'replay':
        parse_notice(args.local_json_file, args.output_dir, allow_mock=True)
    else:
        listen_live(args.output_dir, args.allow_kafka_mock)


if __name__ == '__main__':
    main()
