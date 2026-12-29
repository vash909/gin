#!/usr/bin/env python3
"""Production account FIFO routing after guarded dynamic QUERY admission."""
from checkpoint_test_support import CHECKPOINT_MAGICS
import array
import contextlib
import fcntl
import json
import os
import pty
import signal
import subprocess
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
import test_account_dynamic as dynamic
import test_account_fifo_send as fifo
import test_http
from pty_test_support import PtyProcess

ROOT = dynamic.ROOT


class DynamicFIFO(unittest.TestCase):
    fixture = dynamic.DynamicAccount.fixture
    tls = dynamic.DynamicAccount.tls
    lock_available = dynamic.DynamicAccount.lock_available

    @classmethod
    def setUpClass(cls):
        test_http.HTTPTests.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        test_http.HTTPTests.tearDownClass.__func__(cls)

    @contextlib.contextmanager
    def client(self, operations=(), channels=(), mode=None, observed=False, query_gate=False, reconnect_mode=None, restart=None, stdin_fd=None):
        with tempfile.TemporaryDirectory(prefix='gin-fifo-life-', dir=ROOT / '.build') as tmp:
            root = restart[0] if restart is not None else Path(tmp) / 'irc'
            bound = restart[1] if restart is not None else None
            master, slave = pty.openpty()
            before = termios.tcgetattr(slave)
            transcript = fifo.PTYTranscript(master)
            process = None
            status_r, status_w = os.pipe()
            for fd in (status_r, status_w):
                fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_NONBLOCK)
            descriptors = []
            gate_r = None
            if query_gate:
                gate_r, gate_w = os.pipe()
                fcntl.fcntl(gate_r, fcntl.F_SETFL, fcntl.fcntl(gate_r, fcntl.F_GETFL) | os.O_NONBLOCK)
                descriptors += [gate_r, gate_w]
            try:
                resumed = [target for target in (*channels, 'Peer')
                           if (root / 'one' / ('@peer' if target == 'Peer' else target) / '.gin.checkpoint').exists()]
                with self.fixture(mode or ('lifecycle' if channels else 'fifo'), operations, channels, reconnect_mode, bound=bound, resumed=resumed) as (state, origin):
                    binary = ROOT / ('.build/gin_account_admission_observer' if observed or dynamic.SETUP_PROFILE else '.build/gin')
                    staged = os.environ.get('GIN_ACCOUNT_STAGED_BINARY')
                    if staged:
                        self.assertFalse(observed or dynamic.SETUP_PROFILE or dynamic.PREFIX)
                        binary = Path(staged)
                        self.assertTrue(binary.is_absolute())
                        self.assertFalse(binary.samefile(ROOT / '.build/gin'))
                        self.assertEqual(binary.read_bytes(), (ROOT / '.build/gin').read_bytes())
                    env = dict(os.environ, GIN_ADMISSION_STATUS_FD=str(status_w))
                    if observed: env['GIN_ADMISSION_OPERATIONS'] = '1'
                    passed = (status_w,) if observed or dynamic.SETUP_PROFILE else ()
                    if query_gate:
                        env['GIN_ADMISSION_QUERY_GATE_FD'] = str(gate_r)
                        passed += (gate_r,)
                    launcher = []
                    options = []
                    if stdin_fd is not None:
                        passed += (stdin_fd,)
                        options = ['-E']
                        launcher = [os.sys.executable, '-c', 'import os,sys; fd=int(sys.argv[1]); os.dup2(fd,0); os.close(fd); os.execv(sys.argv[2],sys.argv[2:])', str(stdin_fd)]
                    process = PtyProcess(launcher + dynamic.PREFIX + [str(binary), origin, 'SyntheticUser',
                        '-d', str(root), '-a', str(self.certdir / 'ca.pem')] + options, slave, cwd=tmp,
                        env=env, pass_fds=passed)
                    state['receipts'] = bytearray()
                    state['terminal'] = transcript.data
                    prompted = False
                    def collect():
                        try: state['receipts'].extend(os.read(status_r, 4096))
                        except BlockingIOError: pass
                    def until(predicate):
                        nonlocal prompted
                        deadline = time.monotonic() + (30 if dynamic.PREFIX else 5)
                        while time.monotonic() < deadline:
                            collect()
                            if not prompted and b'Password: ' in transcript.data:
                                state['prompt_flags'] = termios.tcgetattr(slave)[3]
                                os.write(master, b'HiddenSentinel\n')
                                prompted = True
                            if predicate(): return True
                            if process.poll() is not None: return False
                            time.sleep(.01)
                        return False
                    def write(relative, data):
                        descriptor = os.open(root / relative, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
                        descriptors.append(descriptor)
                        self.assertEqual(os.write(descriptor, data), len(data))
                        return descriptor
                    if stdin_fd is not None:
                        self.assertEqual(mode, 'stop-eof')
                    elif restart is None:
                        self.assertTrue(until(lambda: (root / 'one/@peer/out').exists() and
                            (root / 'one/@peer/out').read_bytes() == dynamic.line(10)))
                    elif mode == 'restart-corrupt':
                        self.assertTrue(until(lambda: process.poll() is not None))
                    else:
                        self.assertTrue(until(lambda: state['records'] == state['expected'][:-3] and
                            (root / 'one/@peer/.gin.checkpoint').is_file()))
                    yield root, state, process, until, write
                    if process.poll() is None:
                        state['shutdown_requested'].set()
                        process.send_signal(signal.SIGTERM)
                    process.wait(timeout=5)
                    if process.returncode == 0:
                        state['shutdown_verified'].set()
                        self.assertTrue(state['wss_closed'].wait(3))
                    collect()
                    self.assertTrue(self.lock_available(root))
                    self.assertEqual(termios.tcgetattr(slave), before)
                    state['terminal_restored'] = termios.tcgetattr(slave) == before
                    for secret in (b'HiddenSentinel', dynamic.wire.TOKEN.encode()):
                        self.assertNotIn(secret, transcript.data)
            finally:
                if process is not None:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=3)
                    process.close()
                transcript.finish()
                for descriptor in descriptors: os.close(descriptor)
                os.close(master)
                os.close(slave)
                os.close(status_r)
                os.close(status_w)

    @staticmethod
    def event(fixture_state, kind, **fields):
        fixture_state['events'].put_nowait([None, None, dynamic.USER, 'event', {'kind': kind, **fields}])

    def test_revoked_channel_preserves_old_service_and_buffers_until_joined(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'after-rejoin'}},
        ]
        with self.client(operations, ('#old',)) as (root, state, process, until, write):
            old = root / 'one/#old/out'
            prefix = old.read_bytes()
            identity = (old.stat().st_dev, old.stat().st_ino)
            self.event(state, 'kicked', network='one', channel='#old', state='kicked', by='operator', reason='fixture')
            self.assertTrue(until(lambda: old.read_bytes() != prefix), 'lifecycle record not appended')
            blocked = write('one/#old/in', b'after-rejoin\n')
            write('one/@peer/in', b'unrelated\n')
            self.assertTrue(until(state['operation_entered'][0].is_set),
                            'semantic RED: channel revocation stopped unrelated account service')
            pending = array.array('i', [0])
            fcntl.ioctl(blocked, termios.FIONREAD, pending, True)
            self.assertEqual(pending[0], 13, 'revoked input was consumed')
            state['operation_release'][0].set()
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()
            self.assertEqual(state['records'], state['expected'])
            self.assertEqual((old.stat().st_dev, old.stat().st_ino), identity)
            self.assertIsNone(process.poll())

    def admit(self, root, state, until):
        state['begin'].set()
        self.assertTrue(until(state['joined'].is_set))
        state['ack'].set()
        self.assertTrue(until(state['http'].is_set))
        state['release'].set()
        self.assertTrue(until(lambda: (root / 'one/@aaron/out').read_bytes() ==
                                  dynamic.line(10) + dynamic.line(20)))

    def test_new_window_closed_commands_and_literal_slash_keep_actual_receipts(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages', 'body': {'body': '/join #Fake'}},
            {'method': 'POST', 'target': '/networks/one/channels', 'body': {'name': '#Temporary'}},
            {'method': 'DELETE', 'target': '/networks/one/channels/%23Temporary', 'body': None},
        ]
        with self.client(operations, observed=True) as (root, state, process, until, write):
            self.admit(root, state, until)
            write('one/@aaron/in', b'//join #Fake\n/join #Temporary\n/part #Temporary\n')
            for i, receipt in enumerate((b'S 1 0 2 202 1\n', b'J 2 0 1 202 1\n', b'P 3 0 1 202 1\n')):
                self.assertTrue(until(state['operation_entered'][i].is_set))
                self.assertEqual(len(state['operations']), i + 1)
                state['operation_release'][i].set()
                self.assertTrue(until(lambda: receipt in state['receipts']))
            self.assertFalse((root / 'one/#Temporary').exists(), '202 acceptance projected membership')
            self.assertEqual(state['records'], state['expected'])
        self.assertIn(b'L 0 0 ', state['receipts'])

    def test_new_query_fifo_query_waits_for_receipt_inventory_and_second_history(self):
        operations = [{'method': 'POST', 'target': '/networks/one/channels/Aaron/messages',
                       'body': {'body': 'following-on-aaron'}}]
        with self.client(operations, mode='fifo-query', observed=True) as (root, state, process, until, write):
            self.admit(root, state, until)
            write('one/@aaron/in', b'/query Zulu\nfollowing-on-aaron\n')
            self.assertTrue(until(state['query_sent'].is_set))
            self.assertEqual(state['operations'], [])
            self.assertFalse((root / 'one/@zulu/out').exists() and (root / 'one/@zulu/out').read_bytes())
            state['query_ack'].set()
            self.assertTrue(until(state['http2'].is_set))
            self.assertEqual(state['operations'], [])
            self.assertTrue(until(lambda: b'Q 1 0 3 0 1\n' in state['receipts']))
            state['release_second_live'].set()
            # WSS wire order puts Zulu LIVE10/20/30 before Peer35. Observe
            # actual old output while REST is held, proving those selected rows
            # were processed before releasing the recovery response. An input
            # readiness guard alone cannot prove a server-wide receive cut.
            self.assertTrue(until(lambda: (root / 'one/@peer/out').read_bytes().endswith(dynamic.line(35))),
                            'old output did not confirm selected LIVE before REST release')
            state['release2'].set()
            self.assertTrue(until(state['operation_entered'][0].is_set))
            self.assertEqual((root / 'one/@zulu/out').read_bytes(), dynamic.line(10) + dynamic.line(20) + dynamic.line(30))
            state['operation_release'][0].set()
            self.assertTrue(until(lambda: b'S 2 0 2 202 1\n' in state['receipts']))
            self.assertEqual(state['records'], state['expected'])

    def test_part_acceptance_suspends_until_authoritative_joined(self):
        operations = [
            {'method': 'DELETE', 'target': '/networks/one/channels/%23old', 'body': None},
            {'method': 'POST', 'target': '/networks/one/channels', 'body': {'name': '#old'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'after-rejoin'}},
        ]
        with self.client(operations, ('#old',), observed=True) as (root, state, process, until, write):
            write('one/in', b'/part #old\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            blocked = write('one/#old/in', b'after-rejoin\n')
            old = root / 'one/#old/out'
            before_joined = old.read_bytes()
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(lambda: old.read_bytes() != before_joined), 'early JOINED not serviced during PART')
            state['operation_release'][0].set()
            self.assertTrue(until(lambda: b'P 1 0 1 202 1\n' in state['receipts']))
            write('one/in', b'/join #old\n')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            waiting = array.array('i', [0])
            fcntl.ioctl(blocked, termios.FIONREAD, waiting, True)
            self.assertEqual(waiting[0], 13, 'PART acceptance left input authorized')
            state['operation_release'][1].set()
            self.assertTrue(until(lambda: b'J 2 0 1 202 1\n' in state['receipts']))
            fcntl.ioctl(blocked, termios.FIONREAD, waiting, True)
            self.assertEqual(waiting[0], 13, 'JOIN 202 was mistaken for membership')
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(state['operation_entered'][2].is_set))
            state['operation_release'][2].set()
            self.assertTrue(until(lambda: b'S 3 0 2 202 1\n' in state['receipts']))

    def test_native_busy_unsubmitted_query_is_cancelled_on_source_revocation(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'resumed'}},
        ]
        # A nonblocking private gate returns BUSY before any Native admission;
        # real authenticated WSS continues while the owner retains command/ID.
        with self.client(operations, ('#old',), observed=True, query_gate=True) as (root, state, process, until, write):
            write('one/#old/in', b'/query Aaron\n')
            self.assertTrue(until(lambda: b'B 1 3 0 0 0\n' in state['receipts']))
            self.event(state, 'kicked', network='one', channel='#old', state='kicked')
            write('one/@peer/in', b'unrelated\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['operation_release'][0].set()
            self.assertTrue(until(lambda: b'S 2 0 2 202 1\n' in state['receipts']))
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            write('one/#old/in', b'resumed\n')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()
            self.assertTrue(until(lambda: b'S 3 0 2 202 1\n' in state['receipts']))
            self.assertEqual(state['queries'], [], 'cancelled unsubmitted QUERY replayed')
        self.assertIn(b'U 1 4 0 0 0\n', state['receipts'])
        returned = next(line.split() for line in state['receipts'].splitlines() if line.startswith(b'D '))
        self.assertEqual(returned[13:16], [b'0', b'0', b'1'])

    def test_partial_wss_revocation_defers_every_parser_until_current_authority(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'after-rejoin'}},
        ]
        with self.client(operations, ('#old',)) as (root, state, process, until, write):
            payload = json.dumps([None, None, dynamic.USER, 'event',
                {'kind': 'kicked', 'network': 'one', 'channel': '#old', 'state': 'kicked'}]).encode()
            split = len(payload) // 2
            sent, completed = threading.Event(), threading.Event()
            state['events'].put_nowait((payload[:split], 1, False, sent))
            self.assertTrue(sent.wait(3))
            time.sleep(.1)
            blocked = write('one/#old/in', b'after-rejoin\n')
            peer = write('one/@peer/in', b'unrelated\n')
            network = write('one/in', b'\n')
            deadline = time.monotonic() + .2
            while time.monotonic() < deadline:
                for descriptor, count in ((blocked, 13), (peer, 10), (network, 1)):
                    pending = array.array('i', [0])
                    fcntl.ioctl(descriptor, termios.FIONREAD, pending, True)
                    self.assertEqual(pending[0], count, 'partial WSS metadata bypassed input guard')
                self.assertEqual(state['operations'], [])
                self.assertIsNone(process.poll())
                time.sleep(.01)
            state['events'].put_nowait((payload[split:], 0, True, completed))
            self.assertTrue(completed.wait(3))
            self.assertTrue(until(state['operation_entered'][0].is_set))
            pending = array.array('i', [0])
            fcntl.ioctl(blocked, termios.FIONREAD, pending, True)
            self.assertEqual(pending[0], 13, 'freshly revoked window consumed input')
            state['operation_release'][0].set()
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()

    def test_channel_revocation_during_focused_history_keeps_new_query_usable(self):
        operations = [{'method': 'POST', 'target': '/networks/one/channels/Aaron/messages',
                       'body': {'body': 'new-after-recovery'}}]
        with self.client(operations, ('#old',), mode='fifo') as (root, state, process, until, write):
            old = root / 'one/#old/out'
            prefix = old.read_bytes()
            state['begin'].set()
            self.assertTrue(until(state['joined'].is_set))
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            self.event(state, 'kicked', network='one', channel='#old', state='kicked')
            self.assertTrue(until(lambda: old.read_bytes() != prefix),
                            'semantic RED: unrelated lifecycle aborts focused new-query history')
            state['release'].set()
            self.assertTrue(until(lambda: (root / 'one/@aaron/out').read_bytes() == dynamic.line(10) + dynamic.line(20)))
            write('one/@aaron/in', b'new-after-recovery\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['operation_release'][0].set()
            self.assertIsNone(process.poll())

    def test_cold_lifecycle_survives_bootstrap_without_grant_from_subscription_ack(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'after-rejoin'}},
        ]
        with self.client(operations, ('#old',), mode='cold-kicked') as (root, state, process, until, write):
            self.assertIn(b'kicked', (root / 'one/#old/out').read_bytes())
            blocked = write('one/#old/in', b'after-rejoin\n')
            write('one/@peer/in', b'unrelated\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            pending = array.array('i', [0])
            fcntl.ioctl(blocked, termios.FIONREAD, pending, True)
            self.assertEqual(pending[0], 13)
            state['operation_release'][0].set()
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()

    def test_revocation_aborts_held_send_without_replay_and_keeps_other_windows(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'uncertain-first'}},
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}},
            {'method': 'POST', 'target': '/networks/one/channels/%23old/messages', 'body': {'body': 'queued-next'}},
        ]
        with self.client(operations, ('#old',), observed=True) as (root, state, process, until, write):
            write('one/#old/in', b'uncertain-first\nqueued-next\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            self.event(state, 'kicked', network='one', channel='#old', state='kicked')
            self.assertTrue(until(lambda: any(line.startswith(b'S 1 ') for line in state['receipts'].splitlines())))
            first = next(line.split() for line in state['receipts'].splitlines() if line.startswith(b'S 1 '))
            self.assertEqual(first[3], b'4', 'lost actual uncertain SEND outcome')
            self.assertEqual(first[5], b'1')
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            write('one/@peer/in', b'unrelated\n')
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()
            self.assertTrue(until(lambda: b'S 2 0 2 202 1\n' in state['receipts']))
            self.event(state, 'joined', network='one', channel='#old', state='joined')
            self.assertTrue(until(state['operation_entered'][2].is_set))
            state['operation_release'][2].set()
            self.assertTrue(until(lambda: b'S 3 0 2 202 1\n' in state['receipts']))
            self.assertEqual(state['records'], state['expected'])

    def test_inventory_during_held_send_prevents_following_descriptor_input(self):
        operations = [{'method': 'POST', 'target': '/networks/one/channels/Aaron/messages',
                       'body': {'body': 'uncertain'}}]
        with self.client(operations, observed=True) as (root, state, process, until, write):
            self.admit(root, state, until)
            write('one/@aaron/in', b'uncertain\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            following = write('one/@peer/in', b'following-sentinel\n')
            self.event(state, 'query_windows_list', windows={'1': []})
            self.assertEqual(process.wait(timeout=5), 1)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            pending = array.array('i', [0])
            fcntl.ioctl(following, termios.FIONREAD, pending, True)
            self.assertEqual(pending[0], 19, 'following FIFO bypassed unaccepted inventory')
            self.assertEqual(state['records'], state['expected'])
            self.assertEqual((root / 'one/@aaron/out').read_bytes(), dynamic.line(10) + dynamic.line(20))

    def test_channel_join_snapshot_is_metadata_only(self):
        with self.client(channels=('#old',), mode='snapshot') as (root, state, process, until, write):
            self.assertEqual((root / 'one/#old/out').read_bytes(), dynamic.line(10))
            self.assertIsNone(process.poll())
            self.assertEqual(state['records'], state['expected'])

    def test_channel_snapshot_requires_matching_source_and_single_delivery(self):
        for fault in ('duplicate', 'other-channel', 'other-network', 'state', 'extra'):
            mode = 'snapshot' if fault == 'duplicate' else 'lifecycle'
            with self.subTest(fault=fault), self.client(channels=('#old', '#other'), mode=mode) as (root, state, process, until, write):
                topic = dynamic.NETWORK + '/channel:#old'
                ref = dict(state['joins'])[topic]
                row = dict(kind='joined', state='joined', network='one', channel='#old')
                if fault == 'other-channel':
                    row['channel'] = '#other'
                elif fault == 'other-network':
                    row['network'] = 'two'
                elif fault == 'state':
                    row['state'] = 'kicked'
                elif fault == 'extra':
                    row['unexpected'] = True
                state['events'].put_nowait([ref, None, topic, 'event', row])
                self.assertEqual(process.wait(timeout=5), 1)
                for target in ('#old', '#other'):
                    self.assertEqual((root / 'one' / target / 'out').read_bytes(), dynamic.line(10))
                self.assertEqual(state['operations'], [])

    def test_unsupported_topology_and_wrong_lifecycle_source_fail_explicitly(self):
        for kind in ('channels_changed', 'network_detached', 'unknown-channel', 'wrong-source'):
            with self.subTest(kind=kind), self.client(channels=('#old',)) as (root, state, process, until, write):
                old = (root / 'one/#old/out').read_bytes()
                if kind in ('unknown-channel', 'wrong-source'):
                    frame = [None, None, dynamic.USER if kind == 'unknown-channel' else dynamic.NETWORK + '/channel:#old',
                             'event', {'kind': 'joined', 'network': 'one', 'channel': '#new' if kind == 'unknown-channel' else '#old', 'state': 'joined'}]
                    state['events'].put_nowait(frame)
                else:
                    self.event(state, kind, network='one')
                self.assertEqual(process.wait(timeout=5), 1)
                self.assertEqual((root / 'one/#old/out').read_bytes(), old)
                self.assertEqual(state['operations'], [])
                self.assertFalse((root / 'one/#new').exists())

    def test_invalid_or_unsupported_fifo_record_fails_without_mutation(self):
        for relative, data in (('one/@peer/in', b'/who\n'),
                               ('one/@peer/in', b'bad\x00record\n'),
                               ('one/in', b'no-default-send\n')):
            with self.subTest(relative=relative, data=data), self.client(channels=('#old',)) as (root, state, process, until, write):
                prefix = (root / 'one/@peer/out').read_bytes()
                write(relative, data)
                self.assertEqual(process.wait(timeout=2), 1)
                self.assertEqual((root / 'one/@peer/out').read_bytes(), prefix)
                self.assertEqual(state['operations'], [])
            self.assertIn(b'unsupported or invalid account FIFO record', state['terminal'])

    def test_new_fifo_waits_for_history_then_sends_while_old_window_works(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages', 'body': {'body': 'new-window'}},
            {'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'old-window'}},
        ]
        with self.client(operations) as (root, state, process, until, write):
            old = root / 'one/@peer/out'
            new = root / 'one/@aaron/out'
            identity = (old.stat().st_dev, old.stat().st_ino)
            old_input = write('one/@peer/in', b'old-')
            def partial_consumed():
                pending = array.array('i', [0])
                fcntl.ioctl(old_input, termios.FIONREAD, pending, True)
                return pending[0] == 0
            self.assertTrue(until(partial_consumed), 'old parser did not retain partial input')
            state['begin'].set()
            self.assertTrue(until(state['joined'].is_set))
            descriptor = write('one/@aaron/in', b'new-window\n')
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            waiting = array.array('i', [0])
            fcntl.ioctl(descriptor, termios.FIONREAD, waiting, True)
            self.assertEqual(waiting[0], 11, 'new FIFO consumed during recovery')
            self.assertEqual(state['operations'], [])
            state['release'].set()
            self.assertTrue(until(lambda: new.read_bytes() == dynamic.line(10) + dynamic.line(20)))
            self.assertTrue(until(state['operation_entered'][0].is_set),
                            'semantic RED: admitted new QUERY FIFO never reaches SEND')
            self.assertEqual(os.write(old_input, b'window\n'), 7)
            state['late'].set()
            self.assertTrue(until(lambda: old.read_bytes().endswith(dynamic.line(40))))
            self.assertEqual(len(state['operations']), 1, 'following input bypassed held SEND')
            self.assertFalse(self.lock_available(root))
            state['operation_release'][0].set()
            self.assertTrue(until(state['operation_entered'][1].is_set))
            state['operation_release'][1].set()
            self.assertEqual((old.stat().st_dev, old.stat().st_ino), identity)
            self.assertEqual(state['records'], state['expected'])
            self.assertIsNone(process.poll())

    def test_account_transport_loss_never_replays_pending_send(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages', 'body': {'body': 'pending'}},
        ]
        with self.client(operations) as (root, state, process, until, write):
            self.admit(root, state, until)
            root_peer = root / 'one/@peer/out'
            root_aaron = root / 'one/@aaron/out'
            saved_peer = root_peer.read_bytes()
            saved_aaron = root_aaron.read_bytes()
            write('one/@aaron/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertEqual(process.wait(timeout=5), 1)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(len(state['operations']), 1)
            self.assertEqual(state['records'], state['expected'])
            self.assertTrue(root_peer.read_bytes().startswith(saved_peer))
            self.assertTrue(root_aaron.read_bytes().startswith(saved_aaron))

    def test_beta_reconnect_upgrade(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3), 'GIN_RECONNECT_UPGRADE')
            self.assertIsNone(process.poll())

    def test_beta_reconnect_inventory(self):
        with self.client([{'method': 'POST', 'target': '/networks/one/channels/Peer/messages', 'body': {'body': 'unrelated'}}], reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            write('one/@peer/in', b'unrelated\n')
            entered = until(state['operation_entered'][0].is_set)
            state['operation_release'][0].set()
            self.assertTrue(entered and sum((1 for topic, ref in state['joins'] if topic == dynamic.NEW)) == 2, msg='GIN_RECONNECT_INVENTORY')

    def test_beta_reconnect_route(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())

            # Enqueue the event list after upgrade
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])

            # Verify the message was delivered through the revalidated route
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()), msg='GIN_RECONNECT_ROUTE')
            self.assertNotIn(dynamic.line(813), (root / 'one/@peer/out').read_bytes())

    def test_beta_reconnect_peer_inode(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            fifo = root / 'one/@peer/in'
            saved = fifo.stat()
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(813), (root / 'one/@peer/out').read_bytes())
            self.assertTrue(saved.st_dev == fifo.stat().st_dev and saved.st_ino == fifo.stat().st_ino, msg='GIN_RECONNECT_PEER_INODE')

    def test_beta_reconnect_aaron_inode(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            fifo = root / 'one/@aaron/in'
            saved = fifo.stat()
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(813), (root / 'one/@peer/out').read_bytes())
            self.assertTrue(saved.st_dev == fifo.stat().st_dev and saved.st_ino == fifo.stat().st_ino, msg='GIN_RECONNECT_AARON_INODE')

    def test_beta_reconnect_log(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            peer = (root / 'one/@peer/out').read_bytes()
            aaron = (root / 'one/@aaron/out').read_bytes()
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(813), (root / 'one/@peer/out').read_bytes())
            self.assertTrue((root / 'one/@peer/out').read_bytes().startswith(peer) and (root / 'one/@aaron/out').read_bytes().startswith(aaron), msg='GIN_RECONNECT_LOG')

    def test_beta_reconnect_stale(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            self.assertTrue(until(lambda: sum((1 for item in state['joins'] if item[0] == dynamic.NEW)) == 2))
            old, new = [item[1] for item in state['joins'] if item[0] == dynamic.NEW]
            self.assertNotEqual(old, new)
            state['events'].put_nowait([old, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 812)}])
            state['events'].put_nowait([new, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(812), (root / 'one/@aaron/out').read_bytes(), msg='GIN_RECONNECT_STALE')

    def test_beta_reconnect_conflict(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            self.assertTrue(until(lambda: sum((1 for item in state['joins'] if item[0] == dynamic.NEW)) == 2))
            old, new = [item[1] for item in state['joins'] if item[0] == dynamic.NEW]
            self.assertNotEqual(old, new)
            state['events'].put_nowait([new, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Peer', 919)}])
            self.assertEqual(process.wait(timeout=5), 1)
            self.assertEqual(state['operations'], [], msg='GIN_RECONNECT_CONFLICT')

    def test_beta_reconnect_encrypted(self):
        with self.client(reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            self.assertTrue(until(lambda: sum((1 for item in state['joins'] if item[0] == dynamic.NEW)) == 2))
            old, new = [item[1] for item in state['joins'] if item[0] == dynamic.NEW]
            self.assertNotEqual(old, new)
            state['events'].put_nowait([new, None, dynamic.NEW, 'event', {'kind': 'e2e_message', 'body': 'PrivateSentinel928'}])
            self.assertEqual(process.wait(timeout=5), 1)
            self.assertNotIn(b'PrivateSentinel928', b''.join((p.read_bytes() for p in root.rglob('out') if p.is_file())), msg='GIN_RECONNECT_ENCRYPTED')

    def test_beta_reconnect_replay(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages', 'body': {'body': 'pending'}},
        ]
        with self.client(operations, mode='fifo-replay', reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            root_peer = root / 'one/@peer/out'
            root_aaron = root / 'one/@aaron/out'
            saved_peer = root_peer.read_bytes()
            saved_aaron = root_aaron.read_bytes()
            write('one/@aaron/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['events'].put_nowait([None, None, dynamic.USER, 'event', dynamic.inventory(['Peer', 'Aaron'])])
            # Enqueue the event list after upgrade
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 812)}])

            # Verify the message was delivered through the revalidated route
            self.assertTrue(until(lambda: dynamic.line(812) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(812), (root / 'one/@peer/out').read_bytes())
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())

            self.assertTrue(until(lambda: sum((1 for item in state['joins'] if item[0] == dynamic.NEW)) == 2))
            # Enqueue the event list after upgrade
            state['events'].put_nowait([None, None, dynamic.NEW, 'event', {'kind': 'message', 'message': dynamic.row('Aaron', 813)}])

            # Verify the message was delivered through the revalidated route
            self.assertTrue(until(lambda: dynamic.line(813) in (root / 'one/@aaron/out').read_bytes()))
            self.assertNotIn(dynamic.line(813), (root / 'one/@peer/out').read_bytes())
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(state['records'], state['expected'])
            self.assertTrue(root_peer.read_bytes().startswith(saved_peer))
            self.assertTrue(root_aaron.read_bytes().startswith(saved_aaron))
        self.assertEqual(len(state['operations']), 1, msg='GIN_RECONNECT_REPLAY')

    def test_beta_reconnect_uncertain(self):
        operations = [
            {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages', 'body': {'body': 'pending'}},
        ]
        with self.client(operations, observed=True) as (root, state, process, until, write):
            self.admit(root, state, until)
            root_peer = root / 'one/@peer/out'
            root_aaron = root / 'one/@aaron/out'
            saved_peer = root_peer.read_bytes()
            saved_aaron = root_aaron.read_bytes()
            write('one/@aaron/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertEqual(process.wait(timeout=5), 1)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(len(state['operations']), 1)
            self.assertEqual(state['records'], state['expected'])
            self.assertTrue(root_peer.read_bytes().startswith(saved_peer))
            self.assertTrue(root_aaron.read_bytes().startswith(saved_aaron))
        first = next((line.split() for line in state['receipts'].splitlines() if line.startswith(b'S 1 ')))
        self.assertEqual(first[3], b'4', msg='GIN_RECONNECT_UNCERTAIN')
        self.assertEqual(first[5], b'1')

    def test_beta_reconnect_backoff(self):
        for _ in range(2):
            with self.client(mode='fifo-backoff', reconnect_mode='real') as (root, state, process, until, write):
                self.admit(root, state, until)
                sent = threading.Event()
                state['events'].put_nowait((b'', 8, True, sent))
                self.assertTrue(sent.wait(3))
                self.assertEqual(process.wait(timeout=8), 1)
                self.assertEqual(state['ws'], 3, msg='GIN_RECONNECT_BACKOFF')
                self.assertEqual(state['records'], state['expected'])

    def test_beta_reconnect_expiry(self):
        with self.client(mode='fifo-expiry', reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertEqual(process.wait(timeout=8), 1)
            self.assertEqual(state['ws'], 2)
            self.assertEqual(state['records'], state['expected'], msg='GIN_RECONNECT_EXPIRY')

    def test_beta_reconnect_heartbeat(self):
        with self.client(mode='fifo-heartbeat') as (root, state, process, until, write):
            self.admit(root, state, until)
            self.assertTrue(state['heartbeat_ack'].wait(40))
            self.assertEqual(process.wait(timeout=16), 1, msg='GIN_RECONNECT_HEARTBEAT')
            self.assertEqual(state['records'], state['expected'])

    def test_beta_reconnect_gap(self):
        self.check_gap('fifo-gap')

    def test_beta_reconnect_transport(self):
        self.check_gap('fifo-drop')

    def check_gap(self, mode):
        with self.client(mode=mode, reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            logs = [root / 'one' / peer / 'out' for peer in ('@peer', '@aaron')]
            prefixes = [log.read_bytes() for log in logs]
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            for log, prefix, ident in zip(logs, prefixes, (81, 82)):
                self.assertTrue(until(lambda: dynamic.line(ident) in log.read_bytes()))
                self.assertTrue(log.read_bytes().startswith(prefix))
                self.assertEqual(log.read_bytes().count(dynamic.line(ident)), 1)
                self.assertEqual(log.read_bytes().count(dynamic.line(10)), 1)
            self.assertEqual(state['records'], state['expected'])
            self.assertIsNone(process.poll())

    def test_beta_reconnect_history(self):
        with self.client(mode='fifo-history', reconnect_mode='real') as (root, state, process, until, write):
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(lambda: state['ws'] == 3))
            self.assertIsNone(process.poll())
            self.assertTrue(until(state['joined'].is_set))
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            state['release'].set()
            self.assertTrue(until(lambda: (root / 'one/@aaron/out').read_bytes() == dynamic.line(10) + dynamic.line(20)), msg='GIN_RECONNECT_HISTORY')
            self.assertTrue(until(lambda: dynamic.line(30) in (root / 'one/@peer/out').read_bytes()))
            self.assertEqual(state['records'], state['expected'])

    def test_beta_restart_prompt(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertIn(b'Password: ', state['terminal'], msg='GIN_RESTART_PROMPT')

    def test_beta_restart_echo(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertFalse(state['prompt_flags'] & termios.ECHO, msg='GIN_RESTART_ECHO')

    def test_beta_restart_token(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                data = b''.join((p.read_bytes() for p in root.rglob('*') if p.is_file() and (not p.is_symlink())))
                self.assertFalse(b'HiddenSentinel' in data or dynamic.wire.TOKEN.encode() in data, msg='GIN_RESTART_TOKEN')

    def test_beta_restart_lock(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertFalse(self.lock_available(root), msg='GIN_RESTART_LOCK')
            self.assertEqual(process.returncode, 0)
            self.assertTrue(self.lock_available(root))

    def test_beta_restart_paths(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared, channels=('#old',), mode='fifo') as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                paths = (root / 'one/#old', root / 'one/@peer')
                saved = [(p.stat().st_dev, p.stat().st_ino) for p in paths]
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared, channels=('#old',), mode='fifo') as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertEqual(saved, [(p.stat().st_dev, p.stat().st_ino) for p in paths], msg='GIN_RESTART_PATHS')

    def test_beta_restart_prefix(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                output = root / 'one/@peer/out'
                # The request ledger advances before the server replies. Wait
                # for the client to publish both the row and its checkpoint.
                checkpoint = output.with_name('.gin.checkpoint')
                saved = dynamic.line(10)
                self.assertTrue(until(lambda: output.read_bytes() == saved and checkpoint.is_file()))
                self.assertEqual(int.from_bytes(checkpoint.read_bytes()[40:48], 'big'), len(saved))
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                state['events'].put_nowait([None, None, dynamic.NETWORK + '/channel:peer', 'event', {'kind': 'message', 'message': dynamic.row('Peer', 942)}])
                self.assertTrue(until(lambda: output.read_bytes().endswith(dynamic.line(942))))
                self.assertEqual(output.read_bytes(), saved + dynamic.line(942), msg='GIN_RESTART_PREFIX')

    def test_beta_restart_anchor(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertIn(b'Password: ', state['terminal'], msg='GIN_RESTART_ANCHOR')

    def test_beta_restart_unknown(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
            self.assertEqual(process.returncode, 0)
            with self.client(restart=(Path(tmp) / 'irc', listener)) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                self.assertIn(b'Password: ', state['terminal'], msg='GIN_RESTART_PROMPT')
                self.assertIn(b'Password: ', state['terminal'], msg='GIN_RESTART_UNKNOWN')

    def test_beta_restart_anchor_request(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                peer = root / 'one/@peer'
                output = peer / 'out'
                checkpoint = peer / '.gin.checkpoint'
                self.assertTrue(until(lambda: output.read_bytes() == dynamic.line(10)))
            self.assertEqual(process.returncode, 0)
            data = checkpoint.read_bytes()
            self.assertIn(data[:8], CHECKPOINT_MAGICS)
            self.assertEqual(int.from_bytes(data[32:40], 'big'), output.stat().st_ino)
            self.assertEqual(int.from_bytes(data[40:48], 'big'), output.stat().st_size)
            self.assertEqual(int.from_bytes(data[8:16], 'big'), 10)
            with self.client(restart=shared, mode='restart-anchor') as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                requests = [target for method, target in state['records'] if method == 'GET' and '/channels/Peer/messages?' in target]
                self.assertEqual(requests, [dynamic.path('Peer').replace('after=0', 'after=10')], msg='GIN_RESTART_ANCHOR')
                self.assertTrue(until(lambda: output.read_bytes().endswith(dynamic.line(11))))

    def test_beta_restart_unknown_request(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                peer = root / 'one/@peer'
                output = peer / 'out'
                checkpoint = peer / '.gin.checkpoint'
                self.assertTrue(until(lambda: output.read_bytes() == dynamic.line(10)))
            self.assertEqual(process.returncode, 0)
            data = checkpoint.read_bytes()
            self.assertIn(data[:8], CHECKPOINT_MAGICS)
            self.assertEqual(int.from_bytes(data[32:40], 'big'), output.stat().st_ino)
            self.assertEqual(int.from_bytes(data[40:48], 'big'), output.stat().st_size)
            checkpoint.unlink()
            self.assertFalse(checkpoint.exists())
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                requests = [target for method, target in state['records'] if method == 'GET' and '/channels/Peer/messages?' in target]
                self.assertEqual(requests, [dynamic.path('Peer')], msg='GIN_RESTART_UNKNOWN')
                self.assertTrue(until(lambda: checkpoint.is_file()))
                self.assertEqual(int.from_bytes(checkpoint.read_bytes()[16:24], 'big'), 1)

    def test_beta_restart_live_max(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared, mode='restart-live') as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                peer = root / 'one/@peer'
                output = peer / 'out'
                checkpoint = peer / '.gin.checkpoint'
                self.assertTrue(until(lambda: output.read_bytes() == dynamic.line(10) + dynamic.line(942)))
            self.assertEqual(process.returncode, 0)
            data = checkpoint.read_bytes()
            self.assertIn(data[:8], CHECKPOINT_MAGICS)
            self.assertEqual(int.from_bytes(data[32:40], 'big'), output.stat().st_ino)
            self.assertEqual(int.from_bytes(data[40:48], 'big'), output.stat().st_size)
            self.assertEqual(int.from_bytes(data[8:16], 'big'), 10, msg='GIN_RESTART_LIVE_MAX')
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                requests = [target for method, target in state['records'] if method == 'GET' and '/channels/Peer/messages?' in target]
                self.assertEqual(requests, [dynamic.path('Peer', 10)])

    def test_beta_restart_corrupt(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared, channels=('#old',), mode='fifo') as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                other = root / 'one/#old/out'
                checkpoint = root / 'one/@peer/.gin.checkpoint'
                self.assertTrue(until(lambda: checkpoint.is_file() and other.read_bytes() == dynamic.line(10)))
                saved = other.read_bytes()
            self.assertEqual(process.returncode, 0)
            self.assertTrue(checkpoint.read_bytes().startswith(b'GINCP'))
            checkpoint.write_bytes(b'broken')
            with self.client(restart=shared, channels=('#old',), mode='restart-corrupt') as (root, state, process, until, write):
                self.assertEqual(state['ws'], 2)
                self.assertEqual(process.returncode, 1, msg='GIN_RESTART_CORRUPT')
                self.assertEqual(other.read_bytes(), saved)
                self.assertEqual(checkpoint.read_bytes(), b'broken')
            self.assertIn(b'gin: account output or checkpoint failed', state['terminal'])

    def test_beta_restart_resend(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            target = '/networks/one/channels/Peer/messages'
            operations = [{'method': 'POST', 'target': target, 'body': {'body': 'pending'}}]
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(operations, mode='lifecycle', restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                write('one/@peer/in', b'pending\n')
                self.assertTrue(until(state['operation_entered'][0].is_set))
                state['shutdown_requested'].set()
                process.send_signal(signal.SIGTERM)
                self.assertEqual(process.wait(timeout=5), 0)
                state['operation_cancelled'][0].set()
                state['operation_release'][0].set()
                self.assertEqual(state['operations'], [('POST', target)])
            self.assertEqual(process.returncode, 0)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                state['events'].put_nowait([None, None, dynamic.NETWORK + '/channel:peer', 'event', {'kind': 'message', 'message': dynamic.row('Peer', 951)}])
                self.assertTrue(until(lambda: (root / 'one/@peer/out').read_bytes().endswith(dynamic.line(951))))
            self.assertEqual(process.returncode, 0)
            self.assertNotIn(('POST', target), state['records'], msg='GIN_RESTART_RESEND')

    def test_beta_restart_encrypted(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            shared = (Path(tmp) / 'irc', listener)
            with self.client(restart=shared) as (root, state, process, until, write):
                self.assertIsNone(process.poll())
                peer = root / 'one/@peer'
                checkpoint = peer / '.gin.checkpoint'
                output = peer / 'out'
                self.assertTrue(until(lambda: checkpoint.is_file() and output.read_bytes() == dynamic.line(10)))
            self.assertEqual(process.returncode, 0)
            saved = checkpoint.read_bytes()
            self.assertTrue(saved.startswith(b'GINCP'))
            with self.client(restart=shared, mode='restart-encrypted') as (root, state, process, until, write):
                self.assertIn(('GET', dynamic.path('Peer', 10)), state['records'])
                self.assertEqual(process.wait(timeout=5), 1, msg='GIN_RESTART_ENCRYPTED')
            self.assertEqual(output.read_bytes(), dynamic.line(10))
            self.assertEqual(checkpoint.read_bytes(), saved)
            self.assertNotIn(b'PrivateRestartSentinel', state['terminal'])
            self.assertIn(b'gin: account history recovery failed', state['terminal'])

    def test_focused_history_overflow_keeps_unproven_rows_private(self):
        with self.client(mode='history-overflow') as (root, state, process, until, write):
            state['begin'].set()
            self.assertTrue(until(state['joined'].is_set))
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            self.assertTrue(state['burst_sent'].wait(5))
            self.assertEqual(process.wait(timeout=10 if dynamic.PREFIX else 5), 1)
            state['cancelled'].set()
            state['release'].set()
            peer = root / 'one/@aaron'
            self.assertEqual((peer / 'out').read_bytes(), b'')
            self.assertFalse((peer / '.gin.checkpoint').exists())
            self.assertTrue((root / 'one/@peer/out').read_bytes().startswith(dynamic.line(10)))
            self.assertTrue(self.lock_available(root))

    def test_account_shell_exchange(self):
        target = '/networks/one/channels/Aaron/messages'
        operations = [
            {'method': 'POST', 'target': target, 'body': {'body': 'shell-sentinel'}},
            {'method': 'POST', 'target': '/networks/one/channels', 'body': {'name': '#Temporary'}},
            {'method': 'DELETE', 'target': '/networks/one/channels/%23Temporary', 'body': None},
        ]
        with self.client(operations, mode='fifo-query') as (root, state, process, until, write):
            self.admit(root, state, until)
            self.assertFalse(state['prompt_flags'] & termios.ECHO)
            self.assertEqual(state['ws'], 2)

            def send(record):
                subprocess.run(['sh', '-ec', 'printf "%s\\n" "$1" > "$2"', 'gin-test',
                                record, str(root / 'one/@aaron/in')], timeout=4, check=True)

            send('/query Zulu')
            self.assertTrue(until(state['query_sent'].is_set))
            state['query_ack'].set()
            self.assertTrue(until(state['http2'].is_set))
            state['release_second_live'].set()
            self.assertTrue(until(lambda: (root / 'one/@peer/out').read_bytes().endswith(dynamic.line(35))))
            state['release2'].set()
            zulu = root / 'one/@zulu/out'
            self.assertTrue(until(lambda: zulu.exists() and zulu.read_bytes() ==
                                  dynamic.line(10) + dynamic.line(20) + dynamic.line(30)))
            for index, record in enumerate(('shell-sentinel', '/join #Temporary', '/part #Temporary')):
                send(record)
                self.assertTrue(until(state['operation_entered'][index].is_set))
                state['operation_release'][index].set()
            self.assertEqual(state['records'], state['expected'])
            self.assertEqual(state['ws'], 2)
            self.assertIsNone(process.poll())
            self.assertFalse((root / '.gin.credentials').exists())
            for path in root.rglob('*'):
                if path.is_file():
                    data = path.read_bytes()
                    for secret in (b'HiddenSentinel', dynamic.wire.TOKEN.encode(), b'shell-sentinel'):
                        self.assertNotIn(secret, data)
        self.assertEqual(process.returncode, 0)
        for text in (b'shell-sentinel', b'row10', b'row35', b'sender'):
            self.assertNotIn(text, state['terminal'])

    def test_checkpoint_fault_before_and_after_append(self):
        for fault in ('out', '.gin.checkpoint'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, dynamic.socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                shared = (Path(tmp) / 'irc', listener)
                with self.client(restart=shared) as (root, state, process, until, write):
                    peer = root / 'one/@peer'
                    output = peer / 'out'
                    checkpoint = peer / '.gin.checkpoint'
                    self.assertTrue(until(lambda: checkpoint.is_file() and output.read_bytes() == dynamic.line(10)))
                    original = checkpoint.read_bytes()
                    prefix = output.read_bytes()
                    self.assertEqual(int.from_bytes(original[40:48], 'big'), len(prefix))
                    # An extra hard link invalidates only the chosen publication guard.
                    alias = root / 'alias'
                    os.link(peer / fault, alias)
                    state['events'].put_nowait([None, None, dynamic.NETWORK + '/channel:peer', 'event',
                                                {'kind': 'message', 'message': dynamic.row('Peer', 942)}])
                    self.assertEqual(process.wait(timeout=10 if dynamic.PREFIX else 5), 1)
                    self.assertEqual(checkpoint.read_bytes(), original)
                    expected = prefix if fault == 'out' else prefix + dynamic.line(942)
                    self.assertEqual(output.read_bytes(), expected)
                    self.assertTrue(os.path.samestat(alias.stat(), (peer / fault).stat()))
                    alias.unlink()
                if fault == '.gin.checkpoint':
                    # The stale length alone must prevent trusting or rewriting this tail.
                    with self.client(restart=shared, mode='restart-corrupt') as (_, _, retry, _, _):
                        self.assertEqual(retry.returncode, 1)
                        self.assertEqual(output.read_bytes(), expected)
                        self.assertEqual(checkpoint.read_bytes(), original)

    def test_beta_stop_eof(self):
        # Anonymous pipes can be bidirectional on BSD. The -E contract
        # requires a nonblocking, read-only FIFO descriptor.
        with tempfile.TemporaryDirectory(dir=ROOT / '.build') as tmp, contextlib.ExitStack() as stack:
            path = Path(tmp) / 'stdin'
            os.mkfifo(path, 0o600)
            read_fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            stack.callback(os.close, read_fd)
            writer = stack.enter_context(path.open('wb', buffering=0))
            with self.client(mode='stop-eof', stdin_fd=read_fd) as (root, state, process, until, write):
                started = until(lambda: (root / 'one/@peer/out').exists() and (root / 'one/@peer/out').read_bytes() == dynamic.line(10))
                self.assertTrue(started, msg='GIN_STOP_EOF')
                state['begin'].set()
                self.assertTrue(until(state['joined'].is_set))
                state['ack'].set()
                self.assertTrue(until(state['http'].is_set))
                self.assertIsNone(process.poll())
                state['shutdown_requested'].set()
                writer.close()
                self.assertEqual(process.wait(timeout=5), 0)
                state['cancelled'].set()
                state['release'].set()

    def test_beta_stop_signal(self):
        with self.client(mode='cancel-http') as (root, state, process, until, write):
            state['begin'].set()
            self.assertTrue(until(state['joined'].is_set))
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            self.assertIsNone(process.poll())
            self.assertTrue(until(lambda: dynamic.line(30) in (root / 'one/@peer/out').read_bytes()))
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0, msg='GIN_STOP_SIGNAL')
            state['cancelled'].set()
            state['release'].set()

    def test_beta_stop_mutation(self):
        target = '/networks/one/channels/Peer/messages'
        operations = [{'method': 'POST', 'target': target, 'body': {'body': 'pending'}}]
        with self.client(operations, observed=True) as (root, state, process, until, write):
            self.assertIsNone(process.poll())
            self.admit(root, state, until)
            write('one/@peer/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(state['operations'], [('POST', target)])
        receipt = next((line.split() for line in state['receipts'].splitlines() if line.startswith(b'S 1 ')))
        self.assertEqual(receipt[5], b'1')
        self.assertEqual(receipt[3], b'4', msg='GIN_STOP_MUTATION')

    def test_beta_stop_lock(self):
        target = '/networks/one/channels/Peer/messages'
        operations = [{'method': 'POST', 'target': target, 'body': {'body': 'pending'}}]
        with self.client(operations) as (root, state, process, until, write):
            self.assertIsNone(process.poll())
            self.admit(root, state, until)
            write('one/@peer/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['shutdown_requested'].set()
            self.assertFalse(self.lock_available(root))
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(state['operations'], [('POST', target)])
            self.assertTrue(self.lock_available(root), msg='GIN_STOP_LOCK')

    def test_beta_stop_other_log(self):
        target = '/networks/one/channels/Peer/messages'
        operations = [{'method': 'POST', 'target': target, 'body': {'body': 'pending'}}]
        with self.client(operations) as (root, state, process, until, write):
            self.assertIsNone(process.poll())
            self.admit(root, state, until)
            other = root / 'one/@aaron/out'
            saved = other.read_bytes()
            self.assertIn(dynamic.line(20), saved)
            write('one/@peer/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(state['operations'], [('POST', target)])
            self.assertEqual(other.read_bytes(), saved, msg='GIN_STOP_OTHER_LOG')

    def test_beta_stop_terminal(self):
        with self.client(mode='cancel-http') as (root, state, process, until, write):
            state['begin'].set()
            self.assertTrue(until(state['joined'].is_set))
            state['ack'].set()
            self.assertTrue(until(state['http'].is_set))
            self.assertIsNone(process.poll())
            self.assertTrue(until(lambda: dynamic.line(30) in (root / 'one/@peer/out').read_bytes()))
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['cancelled'].set()
            state['release'].set()
        self.assertTrue(state['terminal_restored'], msg='GIN_STOP_TERMINAL')

    def test_beta_stop_waiters(self):
        with self.client(mode='stop-rejoin', reconnect_mode='real') as (root, state, process, until, write):
            self.admit(root, state, until)
            sent = threading.Event()
            state['events'].put_nowait((b'', 8, True, sent))
            self.assertTrue(sent.wait(3))
            self.assertTrue(until(state['startup'].is_set))
            self.assertIsNone(process.poll())
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['startup_release'].set()
        self.assertEqual(state['ws'], 3)
        self.assertTrue(all((not worker.is_alive() for worker in state['workers'])), msg='GIN_STOP_WAITERS')

    def test_beta_stop_pending_input(self):
        target = '/networks/one/channels/Peer/messages'
        operations = [{'method': 'POST', 'target': target, 'body': {'body': 'pending'}}]
        with self.client(operations) as (root, state, process, until, write):
            self.assertIsNone(process.poll())
            self.admit(root, state, until)
            write('one/@peer/in', b'pending\n')
            self.assertTrue(until(state['operation_entered'][0].is_set))
            record = b'queued-next\n'
            queued = write('one/@peer/in', record)
            # Atomic records must stay queued behind the unresolved POST.
            # Fill the real nonblocking pipe up to a bounded high-water mark.
            pending = len(record)
            batch = record * 32
            for _ in range(4096):
                try:
                    written = os.write(queued, batch)
                except BlockingIOError:
                    break
                self.assertEqual(written, len(batch))
                pending += written
            else:
                self.fail('FIFO did not apply backpressure within the test budget')
            self.assertGreater(pending, len(record))
            self.assertFalse(self.lock_available(root))
            state['shutdown_requested'].set()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 0)
            state['operation_cancelled'][0].set()
            state['operation_release'][0].set()
            self.assertEqual(state['operations'], [('POST', target)])
            remaining = array.array('i', [0])
            fcntl.ioctl(queued, termios.FIONREAD, remaining, True)
            self.assertEqual(remaining[0], pending, msg='GIN_STOP_PENDING_INPUT')
            self.assertTrue(self.lock_available(root))




if __name__ == '__main__':
    unittest.main(verbosity=2)
