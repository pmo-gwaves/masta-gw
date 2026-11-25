"""GW handoff identity, retraction and shared replay/Kafka handling."""
import base64
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

import numpy as np
from astropy.io import fits

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from watch_masta_gw import parse_notice_bytes, main


class HandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        table = fits.BinTableHDU.from_columns([fits.Column(name='PROB', format='D', array=np.full(12, 1/12))])
        table.header.update(PIXTYPE='HEALPIX', ORDERING='NESTED', NSIDE=1, COORDSYS='C')
        stream = io.BytesIO()
        table.writeto(stream)
        self.skymap = stream.getvalue()
        self.notice = dict(superevent_id='S260629a', alert_type='PRELIMINARY', time_created='2026-06-29T15:10:00Z',
                           event=dict(time='2026-06-29T15:06:58Z', search='AllSky', skymap=base64.b64encode(self.skymap).decode()))

    def receive(self, notice=None):
        return parse_notice_bytes(json.dumps(notice or self.notice).encode(), self.root)

    def test_same_inputs_keep_request_id_and_map_mtime(self):
        path = self.receive()
        before = json.loads(path.read_text())
        sky = path.parent/'skymap.fits'
        modified = sky.stat().st_mtime_ns
        second = dict(self.notice, time_created='2026-06-29T15:11:00Z', alert_type='INITIAL')
        self.receive(second)
        after = json.loads(path.read_text())
        self.assertEqual(before['request_id'], after['request_id'])
        self.assertEqual(sky.stat().st_mtime_ns, modified)
        self.assertEqual(sky.read_bytes(), self.skymap)
        self.assertEqual(set(after), {'event_id', 'simulated', 'status', 'skymap_file',
                                      'trigger_utc', 'skymap_sha256', 'request_id'})
        saved_notice = json.loads((path.parent/'notice.json').read_text())
        self.assertEqual(saved_notice['time_created'], second['time_created'])
        self.assertFalse((path.parent/'followup.json').exists())
        self.assertFalse((path.parent/'analysis').exists())

    def test_changed_trigger_or_map_changes_request_id(self):
        path = self.receive()
        first = json.loads(path.read_text())['request_id']
        next_notice = copy.deepcopy(self.notice)
        next_notice['time_created'] = '2026-06-29T15:11:00Z'
        next_notice['event']['time'] = '2026-06-29T15:06:59Z'
        self.receive(next_notice)
        second = json.loads(path.read_text())['request_id']
        self.assertNotEqual(first, second)
        with fits.open(io.BytesIO(self.skymap)) as hdus:
            hdus[1].data['PROB'][:] = [0.5]+[0.5/11]*11
            stream = io.BytesIO()
            hdus.writeto(stream)
        next_notice['time_created'] = '2026-06-29T15:12:00Z'
        next_notice['event']['skymap'] = base64.b64encode(stream.getvalue()).decode()
        self.receive(next_notice)
        self.assertNotEqual(second, json.loads(path.read_text())['request_id'])

    def test_retraction_and_old_notice(self):
        path = self.receive()
        self.receive(dict(self.notice, alert_type='RETRACTION', event=None, time_created='2026-06-29T15:12:00Z'))
        self.receive()
        request = json.loads(path.read_text())
        self.assertEqual(request['status'], 'retracted')
        self.assertIsNone(request['skymap_file'])

    def test_missing_map_is_not_a_ready_request(self):
        notice = copy.deepcopy(self.notice)
        notice['event'].pop('skymap')
        path = self.receive(notice)
        self.assertEqual(json.loads(path.read_text())['status'], 'awaiting_skymap')

    def test_mock_requires_opt_in(self):
        notice = dict(self.notice, superevent_id='MS260629a')
        raw = json.dumps(notice).encode()
        self.assertIsNone(parse_notice_bytes(raw, self.root))
        self.assertTrue(parse_notice_bytes(raw, self.root, allow_mock=True).exists())

    def test_replay_needs_no_kafka_or_credentials(self):
        path = self.root/'notice.json'
        path.write_text(json.dumps(dict(self.notice, superevent_id='MS260629a')))
        with patch.object(sys, 'argv', ['watch', 'replay', '--output-dir', str(self.root), '--local-json-file', str(path)]), \
                patch.dict(sys.modules, gcn_kafka=None), patch.dict(os.environ, {}, clear=True):
            main()
        self.assertTrue((self.root/'MS260629a/request.json').exists())

    def test_kafka_saves_handoff_before_commit(self):
        message = Mock()
        message.error.return_value = None
        message.value.return_value = json.dumps(self.notice).encode()
        consumer = Mock()
        consumer.consume.side_effect = [[message], KeyboardInterrupt]
        consumer.commit.side_effect = lambda **kwargs: self.assertTrue((self.root/'S260629a/skymap.fits').exists())
        factory = Mock(return_value=consumer)
        with patch.object(sys, 'argv', ['watch', 'live', '--output-dir', str(self.root)]), \
                patch.dict(sys.modules, gcn_kafka=types.SimpleNamespace(Consumer=factory)), \
                patch.dict(os.environ, GCN_CLIENT_ID='test', GCN_CLIENT_SECRET='test'):
            main()
        consumer.commit.assert_called_once_with(message=message, asynchronous=False)
        consumer.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
