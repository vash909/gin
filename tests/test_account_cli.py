#!/usr/bin/env python3
"""Actual production CLI, synthetic credentials, controlling PTY and strict TLS."""
from checkpoint_test_support import CHECKPOINT_MAGICS, checkpoint_file_id
import base64
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import pty
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
import test_account_receive as wire
import test_account_history_bootstrap as support
from ws_fixture_frames import server_frame, take_client_frame
from pty_test_support import PtyProcess, drain_pty
ROOT = Path(__file__).resolve().parents[1]
CHANNEL = '#old/one/'
CHANNEL_LOG = 'one/#old%2Fone%2F/out'
SCOPES = [(net, CHANNEL if target == '#old1' else target) for net, target in support.SCOPES]
TOPICS = [topic.replace('/channel:#old1', '/channel:' + CHANNEL) for topic in support.TOPICS]
BOOT = {
    'networks': [{'id': 1, 'slug': 'one', 'nick': 'Own1'}, {'id': 2, 'slug': 'two', 'nick': 'Own2'}],
    'channels': {
        'one': [{'name': '#aquiet', 'joined': True, 'source': 'joined'},
                {'name': CHANNEL, 'joined': True, 'source': 'autojoin'},
                {'name': '#pending', 'joined': False, 'source': 'autojoin'}],
        'two': [{'name': '#old2', 'joined': True, 'source': 'joined'}],
    },
    'heads': {},
}
QUERIES = {'kind': 'query_windows_list', 'windows': {'1': [{'network_id': 1, 'target_nick': 'Peer', 'opened_at': 'opaque'}], '2': [{'network_id': 2, 'target_nick': 'Other', 'opened_at': 'opaque'}]}}
WS = '/socket/websocket?vsn=2.0.0&client_proto=36'


def history_path(net, target, page_size):
    path = support.path(net, target)
    return path.replace('limit=50&after=0', f'limit={page_size}') if page_size > 50 else path


def request_ledger(scopes, page_size=50):
    expected = [('GET', '/api/config'), ('POST', '/auth/login')]
    expected.extend(('GET', p) for p in ['/api/config', '/me', '/boot', '/api/config', '/me', WS, '/api/config', '/me', WS])
    for net, target in scopes:
        expected.extend([('GET', '/api/config'), ('GET', '/me'), ('GET', history_path(net, target, page_size))])
    return expected


EXPECTED = request_ledger(SCOPES)

class CLI(wire.Replan):
    @contextlib.contextmanager
    def fixture(self, discovery_fault=None, slow_boot=False, extra_channels=()):
        scopes = SCOPES[:3] + [('one', channel) for channel in extra_channels] + SCOPES[3:]
        channel_topic = 'grappa:user:Alice/network:one/channel:'
        topics = TOPICS[:6] + [channel_topic + channel for channel in extra_channels] + TOPICS[6:]
        full_topics = topics
        if len(topics) > 100:
            topics = [topic for topic in topics if '/network:' not in topic or '/channel:' in topic]
        boot = {**BOOT, 'channels': {**BOOT['channels'], 'one': BOOT['channels']['one'] + [
            {'name': channel, 'joined': True, 'source': 'joined'} for channel in extra_channels]}}
        page_size = 100 if len(topics) > 64 else 50
        expected = request_ledger(scopes, page_size)
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0)); listener.listen(36); listener.settimeout(.05)
        ctx = self.tls(); stop = threading.Event(); late = threading.Event()
        state = {'records': [], 'joins': [], 'errors': [], 'workers': [], 'eof': [], 'late': late, 'active': 0, 'ws': 0,
                 'final': threading.Event(), 'release': threading.Event(),
                 'challenge': threading.Event(), 'controls': [], 'expected': expected, 'topics': topics}
        def worker(raw):
            c = None; attempt = 0
            try:
                raw.settimeout(4); c = ctx.wrap_socket(raw, server_side=True); c.settimeout(4)
                data = b''
                while b'\r\n\r\n' not in data:
                    block = c.recv(4096); assert block, 'header EOF'; data += block; assert len(data) < 16384
                head, body = data.split(b'\r\n\r\n', 1)
                lines = head.decode().split('\r\n'); method, path, _ = lines[0].split()
                headers = dict(x.split(': ', 1) for x in lines[1:])
                size = int(headers.get('Content-Length', '0'))
                while len(body) < size:
                    block = c.recv(4096); assert block; body += block
                assert len(body) == size
                state['records'].append((method, path))
                assert state['records'] == expected[:len(state['records'])], 'unexpected request ledger'
                if path == WS:
                    assert method == 'GET' and not body and 'Authorization' not in headers
                    assert headers['Sec-WebSocket-Protocol'] == 'phoenix,base64url.bearer.phx.' + base64.b64encode(wire.TOKEN.encode()).decode().rstrip('=')
                    if discovery_fault == 'upgrade' or (discovery_fault == 'session-upgrade' and state['ws'] == 1):
                        c.sendall(b'HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
                        return
                    state['ws'] += 1; attempt = state['ws']; state['active'] += 1
                    assert state['active'] == 1
                    if attempt == 2: assert state['eof'] == [1], 'discovery socket not closed'
                    accept = base64.b64encode(hashlib.sha1((headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
                    c.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Protocol: phoenix\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
                    buf = bytearray()
                    def send(frame):
                        c.sendall(server_frame(json.dumps(frame).encode()))
                    joining = topics[:1] if attempt == 1 else topics
                    rejected = False
                    i = 0
                    while i < len(joining):
                        while True:
                            frame = take_client_frame(buf)
                            if frame is not None: break
                            block = c.recv(16384); assert block, 'join EOF'; buf.extend(block)
                        assert frame[0] == 1 and frame[1]
                        jr, ref, got, event, value = json.loads(frame[2])
                        if attempt == 2 and i == 1 and got == full_topics[1]:
                            joining = full_topics
                        topic = joining[i]
                        assert jr == ref and got == topic and event == 'phx_join' and value == {}, 'unexpected topic join'
                        state['joins'].append(got)
                        if i == 100:
                            send([jr, ref, topic, 'phx_reply', {'status': 'error', 'response': {'reason': 'too many channels joined'}}])
                            rejected = True
                            break
                        reply = [jr, ref, topic, 'phx_reply', {'status': 'ok', 'response': {'protocol_version': 40} if i == 0 else {}}]
                        if attempt == 1:
                            queries = {'kind': 'query_windows_list', 'windows': ['PrivateResponseSentinel']} if discovery_fault == 'queries' else QUERIES
                            c.sendall(server_frame(json.dumps(reply).encode()) + server_frame(json.dumps([jr, None, topic, 'event', queries]).encode()))
                        else:
                            if extra_channels and topic == channel_topic + CHANNEL and stop.wait(3.25):
                                return
                            c.sendall(server_frame(json.dumps(reply).encode()))
                            if extra_channels and i == 0:
                                for kind, status in (('join_failed', 'failed'), ('kicked', 'kicked'),
                                                     ('window_invited', 'invited')):
                                    send([jr, None, topic, 'event', {'kind': kind, 'state': status,
                                                                     'network': 'one', 'channel': '#inactive-' + status}])
                            if extra_channels and '/channel:#' in topic:
                                network, channel = topic.split('/network:', 1)[1].split('/channel:', 1)
                                snapshot = {'network': network, 'channel': channel}
                                for event in ({'kind': 'topic_changed', 'topic': {}},
                                              {'kind': 'channel_modes_changed', 'modes': {}},
                                              {'kind': 'members_seeded', 'members': []},
                                              {'kind': 'joined', 'state': 'joined'}):
                                    send([jr, None, topic, 'event', {**snapshot, **event}])
                                if channel == CHANNEL:
                                    for ident, kind in enumerate(('join', 'part', 'quit', 'nick_change',
                                                                  'mode', 'kick', 'topic'), 100):
                                        row = {**support.row(network, channel, ident), 'kind': kind, 'body': None}
                                        if kind == 'kick':
                                            row['meta'] = {'target': 'peer-nick'}
                                        send([jr, None, topic, 'event', {'kind': 'message', 'message': row}])
                        i += 1
                    if attempt == 2 and not rejected and discovery_fault != 'history-auth':
                        if extra_channels:
                            assert state['final'].wait(30), 'last REST request absent'
                            send([None, None, channel_topic + CHANNEL, 'event',
                                  {'kind': 'message', 'message': support.row('one', CHANNEL, 9)}])
                        assert state['challenge'].wait(35 if extra_channels else 12), 'checkpoint challenge absent'
                        # Sent only after the independent parent pins the last
                        # bootstrap checkpoint. Native has no service call
                        # between that append and the owner's steady loop.
                        send([None, None, channel_topic + CHANNEL, 'event', {'kind': 'message', 'message': support.row('one', CHANNEL, 35)}])
                        state['controls'].append(('fresh-live', 35))
                        assert late.wait(4), 'client marker receipt absent'
                        # Teardown sets stop only after reaping the client.
                        # Do not emit a later record to that cancelled child.
                        if not stop.is_set():
                            send([None, None, channel_topic + CHANNEL, 'event', {'kind': 'message', 'message': support.row('one', CHANNEL, 40)}])
                            state['controls'].append(('late-live', 40))
                    while True:
                        frame = take_client_frame(buf)
                        if frame is None:
                            block = c.recv(16384)
                            if not block:
                                assert not buf, 'partial frame at EOF'
                                state['eof'].append(attempt); break
                            buf.extend(block); continue
                        opcode, final, payload = frame
                        assert final
                        if opcode == 1:
                            jr, ref, topic, event, value = json.loads(payload)
                            assert jr is None and topic == 'phoenix' and event == 'heartbeat' and value == {}
                            send([None, ref, topic, 'phx_reply', {'status': 'ok', 'response': {}}])
                        else: assert opcode == 8, 'unexpected control/operation'
                else:
                    if path == '/auth/login':
                        assert method == 'POST' and 'Authorization' not in headers
                        assert json.loads(body) == {'identifier': 'SyntheticUser', 'password': 'HiddenSentinel'}
                        if discovery_fault == 'login-slow' and stop.wait(3.25):
                            return
                        if discovery_fault == 'login-rejected':
                            c.sendall(b'HTTP/1.1 401 Unauthorized\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
                            return
                        value = {'token': wire.TOKEN, 'subject': wire.ME}
                    else:
                        assert method == 'GET' and not body
                        if path == '/api/config':
                            assert 'Authorization' not in headers
                            value = {'server': 'grappa', 'protocol_version': 40, 'min_protocol_version': 3}
                            if len(state['records']) == 1:
                                if discovery_fault == 'login-preflight':
                                    value = {'private': 'PrivateResponseSentinel'}
                                if discovery_fault == 'login-slow' and stop.wait(3.25):
                                    return
                        else:
                            assert headers['Authorization'] == 'Bearer ' + wire.TOKEN
                            if path == '/me': value = wire.ME
                            elif path == '/boot':
                                if slow_boot and stop.wait(3.25):
                                    return
                                value = {'private': 'PrivateResponseSentinel'} if discovery_fault in ('boot', 'login-slow') else boot
                            else:
                                if discovery_fault == 'history-auth':
                                    c.sendall(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
                                    return
                                matches = [(n, t) for n, t in scopes if history_path(n, t, page_size) == path]
                                assert len(matches) == 1
                                net, target = matches[0]
                                value = [] if target == '#aquiet' else [support.row(net, target, 10)]
                                if target in extra_channels:
                                    value = [{**support.row(net, target, ident), 'kind': 'join', 'body': None}
                                             for ident in range(1, 100)] + [support.row(net, target, 100)]
                                if page_size > 50:
                                    value.reverse()
                                if (net, target) == ('two', 'Other'):
                                    state['final'].set()
                                    assert state['release'].wait(8), 'final REST gate absent'
                    payload = json.dumps(value).encode()
                    c.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: ' + str(len(payload)).encode() + b'\r\n\r\n' + payload)
            except BaseException as exc:
                state['errors'].append(repr(exc))
            finally:
                if c is not None: c.close()
                raw.close()
                if attempt: state['active'] -= 1
        def accept_loop():
            try:
                while not stop.is_set():
                    try: raw, _ = listener.accept()
                    except socket.timeout: continue
                    if len(state['workers']) >= len(expected):
                        raw.close(); raise AssertionError('request admission cap')
                    thread = threading.Thread(target=worker, args=(raw,)); state['workers'].append(thread); thread.start()
            except BaseException as exc: state['errors'].append(repr(exc))
        thread = threading.Thread(target=accept_loop); thread.start()
        try: yield state, f'https://127.0.0.1:{listener.getsockname()[1]}', late
        finally:
            stop.set(); late.set(); state['release'].set(); state['challenge'].set(); thread.join(2); listener.close(); assert not thread.is_alive()
            end = time.monotonic() + 5
            for worker_thread in state['workers']:
                worker_thread.join(max(0, end - time.monotonic())); assert not worker_thread.is_alive(), 'worker leak'
            assert not state['errors'], state['errors']

    def test_discovery_diagnostics(self):
        binary = os.environ.get('GIN_ACCOUNT_CLI_BINARY', str(ROOT / '.build/gin'))
        cases = (('login-preflight', 1, b'preflight: malformed-config'),
                 ('login-rejected', 2, b'authentication: unauthorized'),
                 ('login-slow', 5, b'HTTPS topology: malformed-topology'),
                 ('boot', 5, b'HTTPS topology: malformed-topology'),
                 ('upgrade', 8, b'WebSocket setup: handshake'),
                 ('queries', 8, b'WebSocket query inventory: malformed-topology'),
                 ('session-upgrade', 11, b'WebSocket startup: handshake'),
                 ('history-auth', 14, b'history authentication failed'))
        for fault, request_count, diagnostic in cases:
            with self.subTest(fault=fault), self.fixture(fault) as (state, origin, _), \
                    tempfile.TemporaryDirectory(prefix='gin-discovery-', dir=os.environ.get('TMPDIR') or str(ROOT / '.build')) as tmp:
                master, slave = pty.openpty()
                try:
                    proc = PtyProcess([binary, origin, 'SyntheticUser', '-d', str(Path(tmp) / 'irc'),
                                       '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp)
                    try:
                        transcript = b''
                        if fault != 'login-preflight':
                            end = time.monotonic() + 5
                            while (b'Password: ' not in transcript and proc.poll() is None
                                   and time.monotonic() < end):
                                if select.select([master], [], [], .05)[0]:
                                    transcript += os.read(master, 16384)
                            self.assertIn(b'Password: ', transcript)
                            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                            os.write(master, b'HiddenSentinel\n')
                        self.assertEqual(proc.wait(timeout=5), 1)
                        transcript = drain_pty(master, transcript, time.monotonic() + 1)
                    finally:
                        proc.close()
                    self.assertEqual(state['records'], EXPECTED[:request_count])
                    if fault in ('session-upgrade', 'history-auth'):
                        self.assertTrue(self.lock_available(Path(tmp) / 'irc'))
                        notice = b'gin: plaintext receive tracer; channel and known-open query FIFO sending enabled; encrypted content unsupported\r\n'
                        phase = b'account connection failed' if fault == 'session-upgrade' else b'account history recovery failed'
                        expected = notice + b'gin: ' + phase + b' (' + diagnostic + b')\r\n'
                    else:
                        self.assertEqual(list(Path(tmp).iterdir()), [])
                        phase = b'login' if fault in ('login-preflight', 'login-rejected') else b'discovery'
                        expected = b'gin: account ' + phase + b' failed (' + diagnostic + b')\r\n'
                    prompt = b'' if fault == 'login-preflight' else b'Password: '
                    self.assertEqual(transcript, prompt + expected)
                finally:
                    os.close(master)
                    os.close(slave)

    def test_prompt_cancellation(self):
        binary = os.environ.get('GIN_ACCOUNT_CLI_BINARY', str(ROOT / '.build/gin'))
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT,
                       signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
            with self.subTest(signal=number), tempfile.TemporaryDirectory(prefix='gin-cancel-', dir=os.environ.get('TMPDIR') or str(ROOT / '.build')) as tmp:
                master, slave = pty.openpty(); before = termios.tcgetattr(slave)
                proc = None; transcript = b''; active = False
                try:
                    with self.fixture() as (state, origin, _):
                        try:
                            proc = PtyProcess([binary, origin, 'SyntheticUser', '-d', str(Path(tmp) / 'irc'), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp, stderr=slave)
                            end = time.monotonic() + 5
                            while time.monotonic() < end and proc.poll() is None:
                                if select.select([master], [], [], .02)[0]: transcript += os.read(master, 16384)
                                if b'Password: ' in transcript and not termios.tcgetattr(slave)[3] & termios.ECHO:
                                    active = True
                                    os.write(master, b'PartialPrivateSentinel')
                                    proc.send_signal(number)
                                    break
                            proc.wait(timeout=3)
                        finally:
                            if proc is not None:
                                if proc.poll() is None: proc.kill()
                                proc.wait(timeout=2)
                        transcript = drain_pty(master, transcript, end, cap=262144)
                        self.assertTrue(active, 'no active hidden password prompt')
                        self.assertEqual(termios.tcgetattr(slave), before)
                        self.assertEqual(state['records'], [('GET', '/api/config')])
                        self.assertEqual(state['joins'], [])
                        self.assertEqual(list(Path(tmp).iterdir()), [], 'cancel created local state')
                        for secret in (b'PartialPrivateSentinel', b'SyntheticUser', wire.TOKEN.encode()):
                            self.assertNotIn(secret, transcript)
                        assert proc is not None
                        self.assertEqual(proc.returncode, 0, 'hidden prompt cancellation must be orderly')
                        print('PASS real hidden prompt cancellation signal=' + str(number) + ' exit=0 GET=config-only no-root no-auth termios-restored')
                finally:
                    if proc is not None: proc.close()
                    os.close(master); os.close(slave)

    def pinned_bytes(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            before = os.fstat(fd)
            self.assertTrue(stat.S_ISREG(before.st_mode))
            self.assertEqual((before.st_uid, stat.S_IMODE(before.st_mode), before.st_nlink), (os.geteuid(), 0o600, 1))
            self.assertLessEqual(before.st_size, 8192)
            data = os.read(fd, 8193); after = os.fstat(fd); current = path.lstat()
            self.assertEqual((before.st_dev, before.st_ino, before.st_mode, before.st_uid, before.st_nlink, before.st_size, before.st_mtime_ns, before.st_ctime_ns),
                             (after.st_dev, after.st_ino, after.st_mode, after.st_uid, after.st_nlink, after.st_size, after.st_mtime_ns, after.st_ctime_ns))
            self.assertTrue(stat.S_ISREG(current.st_mode))
            self.assertEqual((current.st_dev, current.st_ino, current.st_nlink, current.st_size, current.st_mode, current.st_uid),
                             (after.st_dev, after.st_ino, 1, after.st_size, after.st_mode, after.st_uid))
            self.assertEqual(len(data), after.st_size)
            return data, after
        finally: os.close(fd)

    def checkpoint_barrier(self, root, expected, origin, anchors=None):
        anchors = {} if anchors is None else anchors
        paths = {str(Path(p).parent / '.gin.checkpoint') for p, data in expected.items() if data}
        actual = {str(p.relative_to(root)) for p in root.rglob('.gin.checkpoint')}
        self.assertTrue(actual <= paths, 'unexpected checkpoint')
        if actual != paths: return False
        for path, data in expected.items():
            got, log = self.pinned_bytes(root / path)
            if got != data: return False
            if not data: continue
            record, _ = self.pinned_bytes(root / Path(path).parent / '.gin.checkpoint')
            self.assertIn(record[:8], CHECKPOINT_MAGICS)
            self.assertEqual(tuple(int.from_bytes(record[i:i+8], 'big') for i in (8,16,24,32,40)),
                             (anchors.get(path, 10),1,checkpoint_file_id(root / path, record, log),log.st_ino,log.st_size))
            self.assertIn(origin.encode(), record); self.assertIn(wire.ME['id'].encode(), record)
        return True

    def lock_available(self, root):
        code = '''import os,sys,fcntl,errno
fd=os.open(sys.argv[1],os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
try:
 try: fcntl.lockf(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except OSError as e:
  if e.errno not in (errno.EACCES,errno.EAGAIN): raise
  sys.exit(3)
finally: os.close(fd)
'''
        probe = subprocess.run([sys.executable, '-B', '-c', code, str(root / '.gin.lock')], capture_output=True, timeout=2)
        self.assertIn(probe.returncode, (0, 3), probe.stderr)
        return probe.returncode == 0

    def test_full_stderr(self):
        self.run_receive(True)

    def test_receive(self):
        self.run_receive(False, slow_boot=True, extra_channels=tuple(f'#bulk{i:02}' for i in range(90)))

    def test_default_root(self):
        self.run_receive(False, default_root=True)

    def test_control_errors(self):
        binary = os.environ.get('GIN_ACCOUNT_CLI_CONTROL_DRIVER', str(ROOT / '.build/account_cli_control_driver'))
        for mode in ('restore-owner', 'restore-interrupted', 'interrupted'):
            with self.subTest(mode=mode):
                result = subprocess.run([binary, mode], capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b'PASS private typed-result mapping and signal restoration\n')

    def test_invalid_grammar(self):
        binary = os.environ.get('GIN_ACCOUNT_CLI_BINARY', str(ROOT / '.build/gin'))
        with self.fixture() as (state, origin, _):
            cases = [[], ['unknown-command'], [origin],
                     ['http://127.0.0.1', 'user'], ['https://user@127.0.0.1', 'user'],
                     [origin + '/path', 'user'], [origin + '?query', 'user'],
                     [origin, ''], [origin, 'bad\nuser'], [origin, '-user'],
                     [origin, 'user', '-d'], [origin, 'user', '-a'],
                     [origin, 'user', '-d', 'a', '-d', 'b'],
                     [origin, 'user', '-a', 'a', '-a', 'b'],
                     [origin, 'user', '-z', 'x'], [origin, 'user', '-d', '']]
            for args in cases:
                with self.subTest(args=args), tempfile.TemporaryDirectory(prefix='gin-grammar-', dir=os.environ.get('TMPDIR') or str(ROOT / '.build')) as tmp:
                    result = subprocess.run([binary, *args], cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True, timeout=3)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertNotIn(b'Password:', result.stdout + result.stderr)
                    self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertEqual(state['records'], [])
            self.assertEqual(state['joins'], [])
            print('PASS invalid grammar cases=' + str(len(cases)) + ' no-prompt no-files no-HTTP')

    def run_receive(self, backpressure, default_root=False, slow_boot=False, extra_channels=()):
        binary = os.environ.get('GIN_ACCOUNT_CLI_BINARY', str(ROOT / '.build/gin'))
        with tempfile.TemporaryDirectory(prefix='gin-cli-', dir=os.environ.get('TMPDIR') or str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'; master, slave = pty.openpty(); before = termios.tcgetattr(slave)
            proc = None; transcript = b''; sent = False
            read_fd, write_fd = os.pipe()
            original_flags = fcntl.fcntl(write_fd, fcntl.F_GETFL)
            saturated = False; challenged = False; challenge_end = 0.0
            def line(target, ident):
                return ('[1970-01-01T00:00:00.123Z] ' + ('notice' if target == '$server' else 'privmsg') + ' sender="sender" body="row' + str(ident) + '"\n').encode()
            expected = {n + '/' + ('' if t == '$server' else ('@' + t.lower() if t in ('Peer', 'Other') else t) + '/') + 'out': b'' if t == '#aquiet' else line(t, 10) for n, t in SCOPES if t != CHANNEL}
            expected[CHANNEL_LOG] = line(CHANNEL, 10)
            if extra_channels:
                expected[CHANNEL_LOG] += line(CHANNEL, 9)
            expected.update({f'one/{channel}/out': line(channel, 100) for channel in extra_channels})
            anchors = {f'one/{channel}/out': 100 for channel in extra_channels}
            try:
                with self.fixture(slow_boot=slow_boot, extra_channels=extra_channels) as (state, origin, _):
                    root_args = [] if default_root else ['-d', str(root)]
                    proc = PtyProcess([binary, origin, 'SyntheticUser', *root_args, '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp, stderr=write_fd if backpressure else slave)
                    end = time.monotonic() + (35 if extra_channels else 12); completed = False; live = False
                    while time.monotonic() < end:
                        if select.select([master], [], [], .02)[0]: transcript += os.read(master, 16384)
                        if backpressure and not saturated and select.select([read_fd], [], [], 0)[0]: transcript += os.read(read_fd, 16384)
                        if b'Password: ' in transcript and not sent:
                            self.assertIsNone(proc.poll(), 'password prompt no longer active')
                            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                            os.write(master, b'HiddenSentinel\n'); sent = True
                        if state['final'].is_set() and not state['release'].is_set() and (
                                not extra_channels or (root / CHANNEL_LOG).read_bytes() == expected[CHANNEL_LOG]):
                            if backpressure:
                                self.assertIn(b'plaintext receive tracer', transcript)
                                fcntl.fcntl(write_fd, fcntl.F_SETFL, original_flags | os.O_NONBLOCK)
                                try:
                                    while True:
                                        try: os.write(write_fd, b'X' * 4096)
                                        except BlockingIOError: break
                                    while True:
                                        try: os.write(write_fd, b'X')
                                        except BlockingIOError: break
                                finally: fcntl.fcntl(write_fd, fcntl.F_SETFL, original_flags)
                                self.assertEqual(fcntl.fcntl(write_fd, fcntl.F_GETFL), original_flags)
                                saturated = True
                            state['release'].set()
                        if not challenged and self.checkpoint_barrier(root, expected, origin, anchors):
                            self.assertFalse(self.lock_available(root), 'owner lost root lease')
                            print(f'OBSERVED {len(expected)} exact outputs and their checkpoints; root held and fresh LIVE35 armed', flush=True)
                            challenged = True; challenge_end = time.monotonic() + 1.5
                            state['challenge'].set()
                        if challenged and not completed:
                            if (root / CHANNEL_LOG).read_bytes() == expected[CHANNEL_LOG] + line(CHANNEL, 35):
                                completed = True; state['late'].set()
                            elif time.monotonic() >= challenge_end:
                                self.assertFalse(self.lock_available(root), 'root unexpectedly released')
                                print(('BACKPRESSURE RED' if backpressure else 'HEALTHY CONTROL FAILED') + ': root held, fresh LIVE35 not received', flush=True)
                                proc.kill(); proc.wait(timeout=2)
                                self.fail('post-checkpoint Native service blocked: no fresh LIVE35 append while root held')
                        if completed and (root / CHANNEL_LOG).read_bytes() == expected[CHANNEL_LOG] + line(CHANNEL, 35) + line(CHANNEL, 40):
                            live = True; proc.send_signal(signal.SIGTERM); break
                        if proc.poll() is not None: break
                    if proc.poll() is None and not live: self.fail('outer deadline before complete receive tracer')
                    proc.wait(timeout=3)
                    if proc.returncode and not backpressure:
                        transcript = drain_pty(master, transcript, end, cap=262144)
                        for diagnostic in (b'HTTPS topology: timeout', b'HTTPS topology: malformed-topology',
                                           b'WebSocket setup: timeout', b'account window planning failed',
                                           b'WebSocket startup: limit', b'WebSocket startup: timeout',
                                           b'WebSocket startup: join-rejected',
                                           b'account history recovery failed (history route mismatch)',
                                           b'account history recovery failed (history limit exceeded)',
                                           b'account deadline exceeded'):
                            if diagnostic in transcript:
                                self.fail('production startup failed: ' + diagnostic.decode())
                        self.fail('production owner exited before completing receive')
                    self.assertTrue(self.lock_available(root), 'root lease retained after stop before stderr drain')
                    self.assertEqual(fcntl.fcntl(write_fd, fcntl.F_GETFL), original_flags)
                    if backpressure:
                        self.assertTrue(saturated)
                        transcript = drain_pty(read_fd, transcript, end, cap=262144)
                    transcript = drain_pty(master, transcript, end, cap=262144)
                    self.assertTrue(sent, f'missing hidden prompt; actual production CLI exit={proc.returncode}')
                    self.assertEqual(proc.returncode, 0, 'production owner failed')
                    self.assertTrue(completed and live)
                self.assertEqual(state['records'], state['expected'])
                self.assertEqual(state['eof'], [1, 2]); self.assertEqual(state['active'], 0)
                self.assertEqual(state['joins'], state['topics'][:1] + state['topics'])
                self.assertEqual(state['controls'], [('fresh-live', 35), ('late-live', 40)])
                self.assertEqual(termios.tcgetattr(slave), before)
                for secret in (b'HiddenSentinel', wire.TOKEN.encode(), b'SyntheticUser', b'row10', b'row35', b'row40', b'sender'):
                    self.assertNotIn(secret, transcript)
                self.assertFalse((root / '.gin.credentials').exists())
                expected[CHANNEL_LOG] += line(CHANNEL, 35) + line(CHANNEL, 40)
                self.assertEqual({str(p.relative_to(root)): p.read_bytes() for p in root.rglob('out')}, expected)
                self.assertTrue(self.checkpoint_barrier(root, expected, origin, anchors))
                for p in root.rglob('*'):
                    st = p.lstat(); self.assertEqual(stat.S_IMODE(st.st_mode), 0o700 if stat.S_ISDIR(st.st_mode) else 0o600)
                    if stat.S_ISREG(st.st_mode):
                        self.assertNotIn(wire.TOKEN.encode(), p.read_bytes()); self.assertNotIn(b'HiddenSentinel', p.read_bytes())
                print(f'PASS actual CLI PTY TLS loginPOST=1 GET={len(state["records"]) - 1} WSS=2 joins=1+{len(state["topics"])} destinations={len(expected)} lateLIVE=40 orderlySIGTERM=0 strict-ledger-clean')
            finally:
                if proc is not None:
                    if proc.poll() is None: proc.kill()
                    proc.wait(timeout=2)
                if proc is not None: proc.close()
                os.close(master); os.close(slave); os.close(read_fd); os.close(write_fd)

if __name__ == '__main__': unittest.main(verbosity=2)
