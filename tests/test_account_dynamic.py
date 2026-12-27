#!/usr/bin/env python3
"""Actual account executable: incremental QUERY admission on verified local TLS."""
import array
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import pty
import queue
import signal
import shlex
import socket
import ssl
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import quote
import test_account_cli as legacy
import test_account_fifo_send as fifo
import test_account_receive as wire
import test_http
from pty_test_support import PtyProcess
from ws_fixture_frames import server_frame, take_client_frame

ROOT = Path(__file__).resolve().parents[1]
def prefix_args(value):
    # Each child uses an isolated cwd. Keep caller-selected log files rooted at
    # the invoking checkout, preserving one argv item even for paths with spaces.
    args = shlex.split(value)
    return ['--log-file=' + str((ROOT / arg[len('--log-file='):]).resolve())
            if arg.startswith('--log-file=') else arg for arg in args]


PREFIX = prefix_args(os.environ.get('GIN_ACCOUNT_DYNAMIC_PREFIX', ''))
SETUP_PROFILE = os.environ.get('GIN_ACCOUNT_DYNAMIC_SETUP_PROFILE', '')
if SETUP_PROFILE not in ('', 'instrumented-positive'):
    raise ValueError('unknown dynamic fixture setup profile')
USER = 'grappa:user:Alice'
NETWORK = USER + '/network:one'
TOPICS = [USER, NETWORK, NETWORK + '/channel:$server',
          NETWORK + '/channel:peer', NETWORK + '/channel:own1']
NEW = NETWORK + '/channel:aaron'
ZULU = NETWORK + '/channel:zulu'
WS = '/socket/websocket?vsn=2.0.0&client_proto=36'
BOOT = {'networks': [{'id': 1, 'slug': 'one', 'nick': 'Own1'}],
        'channels': {'one': []}, 'heads': {}}


def inventory(peers):
    return {'kind': 'query_windows_list', 'windows': {'1': [
        {'network_id': 1, 'target_nick': peer, 'opened_at': 'opaque'}
        for peer in peers]}}


def path(peer, after=0):
    return '/networks/one/channels/' + quote(peer, safe='') + '/messages?limit=50&after=' + str(after)


def row(peer, ident):
    value = {'id': ident, 'server_time': 123, 'network': 'one',
             'channel': peer, 'kind': 'privmsg', 'sender': 'sender',
             'body': 'row' + str(ident)}
    if peer != '$server' and not peer.startswith('#'):
        value['dm_with'] = peer
    elif peer == '$server':
        value['kind'] = 'notice'
    return value


def line(ident):
    return ('[1970-01-01T00:00:00.123Z] privmsg sender="sender" body="row' +
            str(ident) + '"\n').encode()


EXPECTED = [('GET', '/api/config'), ('POST', '/auth/login')]
EXPECTED += [('GET', p) for p in ['/api/config', '/me', '/boot', '/api/config',
                                '/me', WS, '/api/config', '/me', WS]]
for target in ('$server', 'Peer', 'Aaron'):
    EXPECTED += [('GET', p) for p in ('/api/config', '/me', path(target))]


def verified_stop_reset(exc, attempt, target, requested, verified):
    return (isinstance(exc, ConnectionResetError) and attempt == 2 and target == WS
            and requested is True and verified is True)


def cancelled_operation_eof(exc, method, target, expected, verified):
    # Only the read proving a previously cancelled exact mutation closed.
    return (verified is True and method == expected['method'] and target == expected['target']
            and method in ('POST', 'DELETE')
            and isinstance(exc, (ConnectionResetError, ssl.SSLEOFError, BrokenPipeError)))


class ClosePolicy(unittest.TestCase):
    def test_cancelled_mutation_close_requires_exact_route_and_parent_proof(self):
        expected = {'method': 'POST', 'target': '/networks/one/channels/Aaron/messages'}
        for exc in (ConnectionResetError(), ssl.SSLEOFError(), BrokenPipeError()):
            self.assertTrue(cancelled_operation_eof(exc, 'POST', expected['target'], expected, True))
            self.assertFalse(cancelled_operation_eof(exc, 'POST', expected['target'], expected, False))
            self.assertFalse(cancelled_operation_eof(exc, 'GET', expected['target'], expected, True))
            self.assertFalse(cancelled_operation_eof(exc, 'POST', '/auth/login', expected, True))
        self.assertFalse(cancelled_operation_eof(TimeoutError(), 'POST', expected['target'], expected, True))

    def test_only_verified_current_wss_stop_accepts_tcp_reset(self):
        good = [ConnectionResetError(), 2, WS, True, True]
        self.assertTrue(verified_stop_reset(*good))
        for index, value in ((0, ssl.SSLEOFError()), (0, TimeoutError()),
                             (1, 0), (1, 1), (2, '/auth/login'),
                             (3, False), (4, False)):
            args = good[:]
            args[index] = value
            self.assertFalse(verified_stop_reset(*args))


class DynamicAccount(unittest.TestCase):
    tls = test_http.HTTPTests.tls
    lock_available = legacy.CLI.lock_available

    @classmethod
    def setUpClass(cls):
        test_http.HTTPTests.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        test_http.HTTPTests.tearDownClass.__func__(cls)

    @contextlib.contextmanager
    def fixture(self, mode='observed', operations=(), channels=(), reconnect_mode=None, bound=None, resumed=()):
        explicit = mode.startswith('explicit') or mode in ('heartbeat-query', 'cancel-command', 'fifo-query')
        targets = ['$server', *channels, 'Peer', 'Aaron']
        if mode in ('lifecycle', 'cold-kicked', 'snapshot'):
            targets.remove('Aaron')
        runtime_topics = TOPICS[:3] + [NETWORK + '/channel:' + c.lower() for c in channels] + TOPICS[3:]
        boot = dict(BOOT, channels={'one': [{'name': c, 'joined': True, 'source': 'joined'} for c in channels]})
        if mode in ('equivalent-http', 'changed-http'):
            targets.append('Aaron')
        if mode in ('batch', 'generation', 'changed-http', 'fifo-query'):
            targets.append('Zulu')
        expected = EXPECTED[:11]
        def history(target, after):
            return [('GET', p) for p in ('/api/config', '/me', path(target, after))]

        upgrade = EXPECTED[8:11]
        recovery = [request for target in targets
                    for request in history(target, 0 if target == '$server' else 10)]
        for target in targets:
            if mode == 'fifo-history' and target == 'Aaron':
                # Aaron first appears after reconnect, so only Peer has a checkpoint.
                expected += upgrade + recovery[:-3]
            expected += history(target, 10 if target in resumed else 0)
        if reconnect_mode == 'real' and mode not in ('fifo-replay', 'fifo-history'):
            expected += upgrade
            if mode == 'fifo-expiry':
                expected.pop()
            elif mode not in ('fifo-backoff', 'stop-rejoin'):
                expected += recovery
        for operation in operations:
            expected += [('GET', '/api/config'), ('GET', '/me'),
                         (operation['method'], operation['target'])]
        if reconnect_mode == 'real' and mode == 'fifo-replay':
            expected += upgrade + recovery
        with contextlib.closing(bound.dup() if bound is not None else socket.socket()) as listener:
            if bound is None:
                listener.bind(('127.0.0.1', 0))
            listener.listen(24)
            listener.settimeout(.05)
            ctx = self.tls()
            stop = threading.Event()
            state = {key: threading.Event() for key in
                     ('begin', 'joined', 'ack', 'http', 'release', 'late',
                      'startup', 'startup_release', 'query_sent', 'query_ack',
                      'extend', 'joined2', 'ack2', 'http2', 'release2',
                      'metadata', 'http_second', 'heartbeat_ack', 'heartbeat_http',
                      'release_second_live',
                      'heartbeat_query', 'cancelled', 'shutdown_requested',
                      'shutdown_verified', 'wss_closed', 'burst_sent')}
            state.update(records=[], joins=[], errors=[], workers=[], eof=[], ws=0,
                         queries=[], focused_gets=0, expected=expected)
            state['events'] = queue.Queue(maxsize=32)
            state['operations'] = []
            state['operation_entered'] = [threading.Event() for _ in operations]
            state['operation_release'] = [threading.Event() for _ in operations]
            state['operation_cancelled'] = [threading.Event() for _ in operations]

            def worker(raw):
                stream = None
                attempt = 0
                target = None
                status = 200
                phase = 'tls'
                try:
                    raw.settimeout(8)
                    stream = ctx.wrap_socket(raw, server_side=True)
                    data = b''
                    while b'\r\n\r\n' not in data:
                        block = stream.recv(4096)
                        assert block, 'header EOF'
                        data += block
                        assert len(data) < 16384
                    head, body = data.split(b'\r\n\r\n', 1)
                    lines = head.decode().split('\r\n')
                    method, target, _ = lines[0].split()
                    phase = 'request'
                    headers = dict(x.split(': ', 1) for x in lines[1:])
                    size = int(headers.get('Content-Length', '0'))
                    while len(body) < size:
                        block = stream.recv(4096)
                        assert block
                        body += block
                    assert len(body) == size
                    state['records'].append((method, target))
                    assert state['records'] == expected[:len(state['records'])], ('request ledger', state['records'])
                    if target == WS:
                        phase = 'wss'
                        assert method == 'GET' and not body
                        assert 'Authorization' not in headers
                        token = base64.b64encode(wire.TOKEN.encode()).decode().rstrip('=')
                        assert headers['Sec-WebSocket-Protocol'] == 'phoenix,base64url.bearer.phx.' + token
                        state['ws'] += 1
                        attempt = state['ws']
                        if reconnect_mode == 'real':
                            assert attempt <= 3
                        else:
                            assert attempt <= 2
                        if attempt == 2:
                            assert state['eof'] == [1]
                        if attempt == 3:
                            assert state['eof'] == [1, 2]
                        if attempt == 3 and mode == 'fifo-backoff':
                            stream.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                            return
                        accept = base64.b64encode(hashlib.sha1((headers['Sec-WebSocket-Key'] +
                            '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
                        stream.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                                       b'Connection: Upgrade\r\nSec-WebSocket-Protocol: phoenix\r\n'
                                       b'Sec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
                        buffered = bytearray()

                        def send(frame):
                            stream.sendall(server_frame(json.dumps(frame).encode()))

                        def message(peer, ident):
                            send([None, None, NETWORK + '/channel:' + peer.lower(),
                                  'event', {'kind': 'message', 'message': row(peer, ident)}])

                        if attempt == 1:
                            topics = [USER]
                        elif attempt == 3 and reconnect_mode == 'real':
                            topics = runtime_topics if mode == 'fifo-history' else runtime_topics + [NEW]
                        else:
                            topics = runtime_topics
                        for topic in topics:
                            frame = None
                            while frame is None:
                                frame = take_client_frame(buffered)
                                if frame is not None:
                                    break
                                block = stream.recv(16384)
                                if not block and not buffered and attempt == 3 and reconnect_mode == 'real' and state['shutdown_requested'].is_set():
                                    state['eof'].append(attempt)
                                    state['wss_closed'].set()
                                    return
                                assert block, 'join EOF'
                                buffered.extend(block)
                            assert frame[0] == 1 and frame[1]
                            jr, ref, got, event, value = json.loads(frame[2])
                            assert jr == ref and got == topic and event == 'phx_join' and value == {}
                            state['joins'].append((topic, ref))
                            if attempt == 3 and mode == 'stop-rejoin' and (topic == USER):
                                state['startup'].set()
                                assert state['startup_release'].wait(8)
                                assert state['shutdown_requested'].is_set()
                                return
                            if attempt == 2 and mode == 'startup' and topic == TOPICS[-1]:
                                state['startup'].set()
                                assert state['startup_release'].wait(8), 'startup ACK release'
                            send([jr, ref, topic, 'phx_reply', {'status': 'ok',
                                 'response': {'protocol_version': 40} if topic == USER else {}}])
                            if attempt == 2 and mode == 'snapshot' and topic == NETWORK + '/channel:#old':
                                send([jr, None, topic, 'event', {'kind': 'joined', 'network': 'one',
                                      'channel': '#old', 'state': 'joined'}])
                            if attempt == 2 and mode == 'cold-kicked' and topic == USER:
                                send([jr, None, USER, 'event', {'kind': 'kicked', 'network': 'one',
                                      'channel': '#old', 'state': 'kicked'}])
                            if attempt == 2 and mode == 'restart-live' and (topic == NETWORK + '/channel:peer'):
                                message('Peer', 942)
                            if attempt == 2 and mode == 'startup' and topic == NETWORK + '/channel:peer':
                                message('Peer', 5)
                            if attempt == 2 and mode == 'startup-inventory' and topic == USER:
                                send([jr, None, USER, 'event', inventory(['Peer', 'Aaron'])])
                            if attempt == 2 and mode == 'startup-inventory' and topic == TOPICS[-1]:
                                value = row('Aaron', 15)
                                value['channel'] = 'Own1'
                                send([None, None, topic, 'event', {'kind': 'message', 'message': value}])
                            if attempt == 1:
                                send([jr, None, USER, 'event', inventory(['Peer'])])
                            elif (attempt == 3 and reconnect_mode == 'real' and topic == USER):
                                send([jr, None, USER, 'event', inventory(['Peer', 'Aaron'])])
                        stream.settimeout(.02)
                        close_sent = False
                        begun = mode == 'startup-inventory'
                        acknowledged = held = late = extended = held2 = metadata = False
                        pending = None
                        pending2 = None
                        query_pending = None
                        while not stop.is_set():
                            if not close_sent and (attempt == 2 or (attempt == 3 and reconnect_mode == 'real')):
                                for _ in range(16):
                                    try:
                                        event = state['events'].get_nowait()
                                    except queue.Empty:
                                        break
                                    if isinstance(event, tuple):
                                        payload, opcode, final, sent = event
                                        if mode == 'fifo-drop' and opcode == 8 and attempt == 2:
                                            # Drop TCP without a WebSocket close frame or TLS close_notify.
                                            state['eof'].append(attempt)
                                            stream.shutdown(socket.SHUT_RDWR)
                                            sent.set()
                                            return
                                        stream.sendall(server_frame(payload, opcode, final))
                                        sent.set()
                                        if opcode == 8:
                                            # No application frames after Close. Leave later events
                                            # for the replacement socket and still require EOF here.
                                            close_sent = True
                                            break
                                    else:
                                        send(event)
                            if not close_sent and (attempt == 2 or (attempt == 3 and mode == 'fifo-history')):
                                if state['begin'].is_set() and not begun and (not explicit or mode == 'fifo-query'):
                                    peers = (['Peer', 'Aaron', 'Zulu'] if mode == 'batch' else
                                             ['Aaron'] if mode == 'removal' else ['Peer', 'Aaron'])
                                    send([None, None, USER, 'event', inventory(peers)])
                                    if mode == 'equivalent-before':
                                        send([None, None, USER, 'event', inventory(peers)])
                                    begun = True
                                if state['extend'].is_set() and not extended:
                                    send([None, None, USER, 'event', inventory(['Peer', 'Aaron', 'Zulu'])])
                                    extended = True
                                if query_pending and state['query_ack'].is_set():
                                    send([*query_pending, 'phx_reply', {'status': 'ok', 'response': {}}])
                                    if mode == 'explicit-after':
                                        send([None, None, USER, 'event', inventory(['Peer', 'Aaron'])])
                                    query_pending = None
                                if pending and state['ack'].is_set() and not acknowledged:
                                    send([*pending, 'phx_reply', {'status': 'error' if mode == 'reject-ack' else 'ok', 'response': {}}])
                                    if mode == 'encrypted':
                                        send([None, None, NEW, 'event', {'kind': 'e2e_message'}])
                                    elif mode != 'reject-ack':
                                        if mode != 'fifo-history':
                                            message('Aaron', 10)
                                        message('Aaron', 20)
                                    acknowledged = True
                                if pending2 and (mode != 'generation' or state['ack2'].is_set()):
                                    send([*pending2, 'phx_reply', {'status': 'ok', 'response': {}}])
                                    message('Zulu', 10)
                                    message('Zulu', 20)
                                    pending2 = None
                                if state['http'].is_set() and not held:
                                    message('Peer', 30)
                                    if mode == 'history-overflow':
                                        # Two rows were sent with ACK. Hold REST past the
                                        # 512-row recovery budget and account for every send.
                                        # The 20 ms read poll also limits writes. Give the
                                        # whole burst one deadline below the 5 s client wait.
                                        poll_timeout = stream.gettimeout()
                                        deadline = time.monotonic() + 4
                                        try:
                                            for ident in range(21, 532):
                                                remaining = deadline - time.monotonic()
                                                if remaining <= 0:
                                                    raise TimeoutError('history overflow burst stalled')
                                                stream.settimeout(remaining)
                                                message('Aaron', ident)
                                        finally:
                                            stream.settimeout(poll_timeout)
                                        state['burst_sent'].set()
                                    held = True
                                if state['metadata'].is_set() and not metadata:
                                    message('Aaron', 25)
                                    peers = ['Peer', 'Aaron', 'Zulu'] if mode == 'changed-http' else ['Peer', 'Aaron']
                                    send([None, None, USER, 'event', inventory(peers)])
                                    message('Aaron', 999)
                                    metadata = True
                                if (state['http2'].is_set() and not held2 and
                                        (mode != 'fifo-query' or state['release_second_live'].is_set())):
                                    message('Aaron', 10)
                                    message('Aaron', 26 if mode == 'generation' else 25)
                                    message('Zulu', 30)
                                    message('Peer', 36 if mode == 'generation' else 35)
                                    held2 = True
                                if state['late'].is_set() and not late:
                                    if mode == 'late-conflict':
                                        value = row('Aaron', 10)
                                        value['body'] = 'conflicting LIVE'
                                        send([None, None, NEW, 'event', {'kind': 'message', 'message': value}])
                                    else:
                                        message('Aaron', 10)
                                        message('Aaron', 40)
                                        message('Peer', 40)
                                    if mode in ('batch', 'generation', 'changed-http'):
                                        message('Zulu', 10)
                                        message('Zulu', 40)
                                    late = True
                            frame = take_client_frame(buffered)
                            if frame is None:
                                try:
                                    block = stream.recv(16384)
                                except socket.timeout:
                                    continue
                                if not block:
                                    assert not buffered
                                    state['eof'].append(attempt)
                                    if attempt == 2 or (attempt == 3 and state['shutdown_requested'].is_set()):
                                        state['wss_closed'].set()
                                    return
                                buffered.extend(block)
                                continue
                            opcode, final, payload = frame
                            assert final
                            if opcode == 8:
                                continue
                            assert opcode == 1
                            jr, ref, topic, event, value = json.loads(payload)
                            if event == 'open_query_window':
                                assert explicit and topic == USER
                                assert value == {'network_id': 1, 'target_nick': 'Zulu' if mode == 'fifo-query' else 'Aaron'}
                                assert not state['queries']
                                state['queries'].append([jr, ref, topic, event, value])
                                query_pending = [jr, ref, topic]
                                message('Peer', 11)
                                if mode in ('explicit-before', 'heartbeat-query', 'fifo-query'):
                                    send([None, None, USER, 'event', inventory(['Peer', 'Aaron', 'Zulu'] if mode == 'fifo-query' else ['Peer', 'Aaron'])])
                                state['query_sent'].set()
                                continue
                            if topic == ZULU:
                                assert mode in ('batch', 'generation', 'changed-http', 'fifo-query')
                                assert attempt == 2 and jr == ref and event == 'phx_join' and value == {}
                                assert not pending2
                                pending2 = [jr, ref, topic]
                                state['joins'].append((topic, ref))
                                if mode == 'generation':
                                    message('Aaron', 10)
                                    message('Aaron', 25)
                                    message('Peer', 35)
                                state['joined2'].set()
                            elif topic == NEW:
                                assert attempt == (3 if mode == 'fifo-history' else 2) and (not pending)
                                assert jr == ref and event == 'phx_join' and value == {}
                                pending = [jr, ref, topic]
                                state['joins'].append((topic, ref))
                                message('Peer', 20)
                                if mode == 'lifecycle-pre-ack':
                                    send([None, None, USER, 'event', {'kind': 'joined', 'network': 'one',
                                          'channel': 'Aaron', 'state': 'joined'}])
                                if mode == 'pre-ack-live':
                                    value = row('Aaron', 15)
                                    value['channel'] = 'Own1'
                                    send([None, None, NETWORK + '/channel:own1', 'event',
                                          {'kind': 'message', 'message': value}])
                                state['joined'].set()
                            else:
                                assert topic == 'phoenix' and event == 'heartbeat' and value == {}
                                if mode == 'fifo-heartbeat' and attempt == 2:
                                    state['heartbeat_ack'].set()
                                    continue
                                send([None, ref, topic, 'phx_reply', {'status': 'ok', 'response': {}}])
                                if query_pending:
                                    state['heartbeat_query'].set()
                                if pending and not acknowledged:
                                    state['heartbeat_ack'].set()
                                if state['http'].is_set() and not state['release'].is_set():
                                    state['heartbeat_http'].set()
                    else:
                        operation_index = len(state['operations'])
                        if operation_index < len(operations) and (method, target) == (
                                operations[operation_index]['method'], operations[operation_index]['target']):
                            operation = operations[operation_index]
                            assert headers['Authorization'] == 'Bearer ' + wire.TOKEN
                            assert (json.loads(body) if body else None) == operation['body']
                            state['operations'].append((method, target))
                            state['operation_entered'][operation_index].set()
                            assert state['operation_release'][operation_index].wait(15), 'operation response release'
                            if state['operation_cancelled'][operation_index].is_set():
                                phase = 'cancelled-operation-read'
                                try:
                                    closed = stream.recv(1)
                                except (ConnectionResetError, ssl.SSLEOFError, BrokenPipeError) as exc:
                                    assert cancelled_operation_eof(exc, method, target, operation,
                                        state['operation_cancelled'][operation_index].is_set())
                                    closed = b''
                                assert closed == b'', 'cancelled operation retained'
                                return
                            phase = 'operation-response'
                            status = operation.get('status', 202)
                            value = operation.get('reply', {'ok': True})
                        elif target == '/auth/login':
                            assert method == 'POST' and 'Authorization' not in headers
                            assert json.loads(body) == {'identifier': 'SyntheticUser', 'password': 'HiddenSentinel'}
                            value = {'token': wire.TOKEN, 'subject': wire.ME}
                        else:
                            assert method == 'GET' and not body
                            if target == '/api/config':
                                assert 'Authorization' not in headers
                                value = {'server': 'grappa', 'protocol_version': 40, 'min_protocol_version': 3}
                            else:
                                assert headers['Authorization'] == 'Bearer ' + wire.TOKEN
                                if target == '/me':
                                    if mode == 'fifo-expiry' and len(state['records']) == len(expected):
                                        status = 401
                                        value = {'error': 'expired'}
                                    else:
                                        value = wire.ME
                                elif mode == 'restart-anchor' and target == path('Peer', 10):
                                    value = [row('Peer', 11)]
                                elif target == '/boot':
                                    value = boot
                                else:
                                    after = 10 if target.endswith('&after=10') else 0
                                    peer = next(p for p in ('$server', *channels, 'Peer', 'Aaron', 'Zulu') if path(p, after) == target)
                                    value = [] if peer == '$server' or after else [row(peer, 10)]
                                    if mode in ('fifo-gap', 'fifo-drop') and state['ws'] == 3 and peer != '$server':
                                        # This row exists only in REST history after the interruption.
                                        value.append(row(peer, 81 if peer == 'Peer' else 82))
                                    if mode == 'restart-encrypted' and peer == 'Peer':
                                        value = [dict(row('Peer', 11), kind='e2e_message', body='PrivateRestartSentinel')]
                                    if peer == 'Aaron':
                                        state['focused_gets'] += 1
                                        state['http'].set()
                                        if mode in ('equivalent-http', 'changed-http'):
                                            if state['focused_gets'] == 1:
                                                deadline = time.monotonic() + 8
                                                while not state['http_second'].wait(.02):
                                                    if stop.is_set():
                                                        return
                                                    assert time.monotonic() < deadline, 'cancelled focus did not unwind'
                                                assert state['focused_gets'] == 2, 'missing successor request proof'
                                                try:
                                                    closed = stream.recv(1)
                                                except (ConnectionResetError, ssl.SSLEOFError):
                                                    closed = b''
                                                assert closed == b'', 'first focused request not closed'
                                                return
                                            state['http_second'].set()
                                        assert state['release'].wait(8), 'focused HTTP release'
                                        if mode in ('cancel-http', 'stop-eof', 'history-overflow'):
                                            assert state['cancelled'].is_set(), 'client cancellation not observed'
                                            try:
                                                closed = stream.recv(1)
                                            except (ConnectionResetError, ssl.SSLEOFError):
                                                closed = b''
                                            assert closed == b'', 'cancelled focused HTTP retained'
                                            return
                                        if mode == 'http-failure':
                                            status = 503
                                            value = {'error': 'synthetic history failure'}
                                        if mode == 'rest-conflict':
                                            value[0]['body'] = 'conflicting REST'
                                    if peer == 'Zulu':
                                        state['http2'].set()
                                        assert state['release2'].wait(8), 'second focused HTTP release'
                        payload = json.dumps(value).encode()
                        stream.sendall(('HTTP/1.1 ' + str(status) + ' Fixture\r\n').encode() + b'Connection: close\r\nContent-Length: ' +
                                       str(len(payload)).encode() + b'\r\n\r\n' + payload)
                except BaseException as exc:
                    # A heartbeat reply can race an independently reaped,
                    # successful SIGTERM stop. Only this current WSS close
                    # variant is allowed after parent validation; all unrelated
                    # resets, unconfirmed stops and timeouts remain failures.
                    closing = (isinstance(exc, ConnectionResetError) and attempt == 2 and
                               target == WS and state['shutdown_requested'].is_set())
                    verified = closing and state['shutdown_verified'].wait(3)
                    if verified_stop_reset(exc, attempt, target,
                                           state['shutdown_requested'].is_set(), bool(verified)):
                        state['eof'].append(attempt)
                        state['wss_closed'].set()
                    else:
                        state['errors'].append(type(exc).__name__ + ': ' + str(exc) + ' route=' + str(target) + ' phase=' + phase)
                finally:
                    if stream is not None:
                        stream.close()
                    raw.close()

            def accept_loop():
                while not stop.is_set():
                    try:
                        raw, _ = listener.accept()
                    except socket.timeout:
                        continue
                    if len(state['workers']) >= len(expected):
                        raw.close()
                        state['errors'].append('request admission cap exceeded')
                        return
                    thread = threading.Thread(target=worker, args=(raw,))
                    state['workers'].append(thread)
                    thread.start()

            acceptor = threading.Thread(target=accept_loop)
            acceptor.start()
            try:
                yield state, 'https://127.0.0.1:' + str(listener.getsockname()[1])
            finally:
                stop.set()
                state['ack'].set()
                state['release'].set()
                state['startup_release'].set()
                state['query_ack'].set()
                state['release2'].set()
                state['ack2'].set()
                for release in state['operation_release']:
                    release.set()
                acceptor.join(2)
                assert not acceptor.is_alive()
                deadline = time.monotonic() + 8
                for worker_thread in state['workers']:
                    worker_thread.join(max(0, deadline - time.monotonic()))
                    assert not worker_thread.is_alive(), 'worker leak'
                assert not state['errors'], state['errors']

    def test_observed_query_admission_preserves_old_service_and_live_fence(self):
        self.run_admission('observed')

    def test_cold_join_interleaving_retains_live_for_bootstrap(self):
        self.run_admission('startup')

    def test_inventory_and_new_live_during_cold_bootstrap_are_retained(self):
        self.run_admission('startup-inventory')

    def test_new_query_own_nick_live_before_subscription_ack(self):
        self.run_admission('pre-ack-live')

    def test_explicit_query_inventory_before_operation_ack(self):
        self.run_admission('explicit-before')

    def test_explicit_query_inventory_after_operation_ack(self):
        self.run_admission('explicit-after')

    def test_multiple_additions_capture_early_live_for_each_query(self):
        self.run_admission('batch')

    def test_later_generation_preserves_old_query_fence_and_descriptors(self):
        self.run_admission('generation')

    def test_same_generation_metadata_before_subscription(self):
        self.run_admission('equivalent-before')

    def test_same_generation_metadata_during_focused_http_retains_live(self):
        self.run_admission('equivalent-http')

    def test_changed_generation_during_focused_http_retains_live(self):
        self.run_admission('changed-http')

    def test_owner_heartbeat_during_held_subscription_and_http(self):
        self.run_admission('heartbeat')

    def test_owner_heartbeat_services_pending_query_receipt(self):
        self.run_admission('heartbeat-query')

    def test_dynamic_admission_failures_preserve_committed_old_window(self):
        for mode in ('unsafe-path', 'removal', 'reject-ack', 'encrypted',
                     'lifecycle-pre-ack', 'http-failure', 'rest-conflict',
                     'unsafe-output', 'late-conflict', 'cancel-ack', 'cancel-http', 'cancel-command'):
            with self.subTest(mode=mode):
                self.run_failure(mode)

    def run_failure(self, mode):
        with tempfile.TemporaryDirectory(prefix='gin-dynamic-fault-', dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            master, slave = pty.openpty()
            before = termios.tcgetattr(slave)
            collector = fifo.PTYTranscript(master)
            status_r, status_w = os.pipe()
            for fd in (status_r, status_w):
                fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_NONBLOCK)
            proc = None
            try:
                with self.fixture(mode) as (state, origin):
                    observed = mode == 'cancel-command'
                    binary = ROOT / ('.build/gin_account_admission_observer' if observed or SETUP_PROFILE else '.build/gin')
                    env = dict(os.environ, GIN_ADMISSION_STATUS_FD=str(status_w), GIN_ADMISSION_COMMAND_STOP='1')
                    proc = PtyProcess(PREFIX + [str(binary), origin, 'SyntheticUser',
                                       '-d', str(root), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp,
                                       env=env, pass_fds=(status_w,) if observed or SETUP_PROFILE else ())
                    prompted = False

                    def until(predicate):
                        nonlocal prompted
                        deadline = time.monotonic() + (30 if PREFIX else 5)
                        while time.monotonic() < deadline:
                            if not prompted and b'Password: ' in collector.data:
                                self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                                os.write(master, b'HiddenSentinel\n')
                                prompted = True
                            if predicate():
                                return True
                            if proc.poll() is not None:
                                return False
                            time.sleep(.01)
                        return False

                    old = root / 'one/@peer/out'
                    new = root / 'one/@aaron/out'
                    expected_old = line(10)
                    expected_new = b''
                    try:
                        self.assertTrue(until(lambda: old.exists() and old.read_bytes() == expected_old),
                                        'cold history: requests=' + repr(state['records']) + ' exit=' + repr(proc.poll()))
                        identity = (old.stat().st_dev, old.stat().st_ino)
                        if mode == 'unsafe-path':
                            (new.parent).symlink_to(old.parent, target_is_directory=True)
                        self.assertFalse(self.lock_available(root))
                        state['begin'].set()
                        if mode == 'cancel-command':
                            fd = os.open(root / 'one/in', os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                            try:
                                self.assertEqual(os.write(fd, b'/query Aaron\n'), 13)
                            finally:
                                os.close(fd)
                        if mode not in ('unsafe-path', 'removal', 'cancel-command'):
                            self.assertTrue(until(state['joined'].is_set), 'new subscription absent')
                            expected_old += line(20)
                            self.assertTrue(until(lambda: old.read_bytes() == expected_old), 'old LIVE before failure')
                            if mode == 'unsafe-output':
                                new.chmod(0o644)
                            if mode == 'cancel-ack':
                                proc.send_signal(signal.SIGTERM)
                            elif mode != 'lifecycle-pre-ack':
                                state['ack'].set()
                                if mode not in ('reject-ack', 'encrypted'):
                                    self.assertTrue(until(state['http'].is_set), 'focused HTTP absent')
                                    expected_old += line(30)
                                    self.assertTrue(until(lambda: old.read_bytes() == expected_old), 'old LIVE during HTTP')
                                    self.assertFalse(self.lock_available(root))
                                    if mode == 'cancel-http':
                                        proc.send_signal(signal.SIGTERM)
                                    else:
                                        state['release'].set()
                                        if mode == 'late-conflict':
                                            expected_new = line(10) + line(20)
                                            self.assertTrue(until(lambda: new.read_bytes() == expected_new), 'handoff baseline absent')
                                            state['late'].set()
                        proc.wait(timeout=10 if PREFIX else 5)
                        self.assertEqual(proc.returncode, 0 if mode.startswith('cancel') else 1, bytes(collector.data))
                        if mode == 'cancel-http':
                            state['cancelled'].set()
                        state['release'].set()
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=3)
                        state['release'].set()
                    self.assertEqual(old.read_bytes(), expected_old)
                    self.assertEqual((old.stat().st_dev, old.stat().st_ino), identity)
                    self.assertTrue(self.lock_available(root))
                    if mode == 'unsafe-path':
                        self.assertTrue(new.parent.is_symlink())
                        self.assertEqual(os.readlink(new.parent), str(old.parent))
                    elif mode in ('removal', 'cancel-command'):
                        self.assertFalse(new.parent.exists())
                    else:
                        self.assertEqual(new.read_bytes(), expected_new)
                        if not expected_new:
                            self.assertFalse((new.parent / '.gin.checkpoint').exists())
                    focused = [('GET', path('Aaron'))] if mode in ('http-failure', 'rest-conflict', 'unsafe-output', 'late-conflict', 'cancel-http') else []
                    self.assertEqual([record for record in state['records'] if record[1] == path('Aaron')], focused)
                    self.assertEqual(state['ws'], 2, 'admission failure reconnected or replayed')
                    if observed:
                        status = os.read(status_r, 4096).split()
                        self.assertEqual(status[1], b'0')
                        self.assertEqual(status[8], b'1')
                        self.assertEqual(status[13:16], [b'0', b'0', b'1'])
                        self.assertFalse(state['queries'], 'unsubmitted command created a Native operation')
                    self.assertEqual(termios.tcgetattr(slave), before)
                    for secret in (wire.TOKEN.encode(), b'HiddenSentinel'):
                        self.assertNotIn(secret, collector.data)
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=3)
                    proc.close()
                collector.finish()
                os.close(master)
                os.close(slave)
                os.close(status_r)
                os.close(status_w)

    def run_admission(self, mode):
        with tempfile.TemporaryDirectory(prefix='gin-dynamic-', dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            master, slave = pty.openpty()
            before = termios.tcgetattr(slave)
            collector = fifo.PTYTranscript(master)
            status_r, status_w = os.pipe()
            for fd in (status_r, status_w):
                fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_NONBLOCK)
            proc = None
            pending_input = None
            try:
                with self.fixture(mode) as (state, origin):
                    observed = mode.startswith('heartbeat')
                    binary = ROOT / ('.build/gin_account_admission_observer' if observed or SETUP_PROFILE else '.build/gin')
                    env = dict(os.environ, GIN_ADMISSION_STATUS_FD=str(status_w))
                    if observed:
                        env['GIN_ADMISSION_HEARTBEAT_TEST'] = '1'
                    proc = PtyProcess(PREFIX + [str(binary), origin, 'SyntheticUser',
                                       '-d', str(root), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp,
                                       env=env, pass_fds=(status_w,) if observed or SETUP_PROFILE else ())
                    prompted = False

                    def until(predicate, seconds=30 if PREFIX else 5):
                        nonlocal prompted
                        deadline = time.monotonic() + seconds
                        while time.monotonic() < deadline:
                            if not prompted and b'Password: ' in collector.data:
                                self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                                os.write(master, b'HiddenSentinel\n')
                                prompted = True
                            if predicate():
                                return True
                            if proc.poll() is not None:
                                return False
                            time.sleep(.01)
                        return False

                    old = root / 'one/@peer/out'
                    new = root / 'one/@aaron/out'
                    try:
                        old_base = (line(5) if mode == 'startup' else b'') + line(10)
                        new_base = line(10) + (line(15) if mode in ('pre-ack-live', 'startup-inventory') else b'') + line(20)
                        if mode == 'startup':
                            self.assertTrue(until(state['startup'].is_set), 'cold JOIN gate absent')
                            deadline = time.monotonic() + .2
                            while time.monotonic() < deadline:
                                self.assertIsNone(proc.poll(), 'queued cold LIVE terminated startup')
                                time.sleep(.01)
                            state['startup_release'].set()
                        self.assertTrue(until(lambda: old.exists() and old.read_bytes().startswith(old_base)),
                                        'cold history: requests=' + repr(state['records']) + ' exit=' + repr(proc.poll()))
                        old_identity = (old.stat().st_dev, old.stat().st_ino)
                        self.assertFalse(self.lock_available(root))
                        state['begin'].set()
                        if mode.startswith('explicit') or mode == 'heartbeat-query':
                            fd = os.open(root / 'one/in', os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                            try:
                                self.assertEqual(os.write(fd, b'/query Aaron\n'), 13)
                            finally:
                                os.close(fd)
                            self.assertTrue(until(state['query_sent'].is_set), 'query operation absent')
                            old_base += line(11)
                            self.assertTrue(until(lambda: old.read_bytes() == old_base), 'old LIVE stalled during query operation')
                            if mode == 'heartbeat-query':
                                self.assertTrue(until(state['heartbeat_query'].is_set), 'pending QUERY blocked heartbeats')
                            state['query_ack'].set()
                        self.assertTrue(until(state['joined'].is_set), 'dynamic owner did not subscribe the new QUERY')
                        self.assertTrue(until(lambda: old.read_bytes() == old_base + line(20)), 'old LIVE stalled before ACK')
                        self.assertNotIn(('GET', path('Aaron')), state['records'])
                        self.assertTrue(not new.exists() or not new.read_bytes(), 'history exposed before ACK')
                        if mode == 'observed':
                            pending_input = os.open(new.parent / 'in', os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
                            self.assertEqual(os.write(pending_input, b'\n'), 1)
                            waiting = array.array('i', [0])
                            fcntl.ioctl(pending_input, termios.FIONREAD, waiting, True)
                            self.assertEqual(waiting[0], 1, 'new input consumed before subscription ACK')
                        if observed:
                            self.assertTrue(until(state['heartbeat_ack'].is_set), 'subscription blocked heartbeats')
                        state['ack'].set()
                        self.assertTrue(until(state['http'].is_set), 'new focused HTTP absent')
                        self.assertTrue(until(lambda: old.read_bytes() == old_base + line(20) + line(30)), 'old LIVE stalled during HTTP')
                        self.assertEqual(new.read_bytes(), b'')
                        self.assertFalse(self.lock_available(root))
                        if observed:
                            self.assertTrue(until(state['heartbeat_http'].is_set), 'HTTP blocked heartbeats')
                        if mode in ('equivalent-http', 'changed-http'):
                            state['metadata'].set()
                            self.assertTrue(until(state['http_second'].is_set), 'pending metadata not reconciled')
                            self.assertEqual(new.read_bytes(), b'')
                            new_base = line(10) + line(20) + line(25) + line(999)
                        state['release'].set()
                        self.assertTrue(until(lambda: new.read_bytes().startswith(new_base)), 'REST/LIVE recovery not committed')
                        if mode == 'generation':
                            new_identity = (new.stat().st_dev, new.stat().st_ino)
                            state['extend'].set()
                            self.assertTrue(until(state['joined2'].is_set), 'second-generation subscription absent')
                            self.assertTrue(until(lambda: new.read_bytes() == new_base + line(25)), 'old fence stalled while new source joined')
                            self.assertNotIn(('GET', path('Zulu')), state['records'])
                            state['ack2'].set()
                        if mode in ('batch', 'generation', 'changed-http'):
                            self.assertTrue(until(state['http2'].is_set), 'second focused scope absent')
                            if mode == 'generation':
                                new_base += line(25) + line(26)
                            elif mode == 'batch':
                                new_base += line(25)
                            self.assertTrue(until(lambda: new.read_bytes() == new_base), 'old new-query fence failed during next HTTP')
                            self.assertEqual((root / 'one/@zulu/out').read_bytes(), b'')
                            self.assertTrue(until(lambda: old.read_bytes().endswith(
                                line(36 if mode == 'generation' else 35))),
                                'old output did not confirm selected LIVE before second REST release')
                            state['release2'].set()
                            self.assertTrue(until(lambda: (root / 'one/@zulu/out').read_bytes() == line(10) + line(20) + line(30)))
                            if mode == 'generation':
                                self.assertEqual((new.stat().st_dev, new.stat().st_ino), new_identity)
                        state['late'].set()
                        self.assertTrue(until(lambda: new.read_bytes() == new_base + line(40)), 'post-return LIVE overlap fence')
                        self.assertTrue(until(lambda: old.read_bytes().endswith(line(40))))
                        self.assertEqual((old.stat().st_dev, old.stat().st_ino), old_identity)
                        if mode in ('batch', 'generation', 'changed-http'):
                            self.assertTrue(until(lambda: (root / 'one/@zulu/out').read_bytes() == line(10) + line(20) + line(30) + line(40)))
                        self.assertEqual(state['records'], state['expected'])
                        self.assertEqual([topic for topic, ref in state['joins']], [USER] + TOPICS + [NEW] +
                                         ([ZULU] if mode in ('batch', 'generation', 'changed-http') else []))
                        self.assertIsNone(proc.poll())
                        if pending_input is not None:
                            waiting = array.array('i', [0])
                            def consumed_new_input():
                                fcntl.ioctl(pending_input, termios.FIONREAD, waiting, True)
                                return waiting[0] == 0
                            self.assertTrue(until(consumed_new_input), 'admitted new parser did not consume empty record')
                    finally:
                        state['release'].set()
                        if proc.poll() is None:
                            state['shutdown_requested'].set()
                            proc.send_signal(signal.SIGTERM)
                        proc.wait(timeout=5)
                    self.assertEqual(proc.returncode, 0, bytes(collector.data))
                    if observed:
                        status = os.read(status_r, 4096).split()
                        self.assertEqual(status[:13], [b'D', b'0', b'5', b'1', b'1', b'1', b'0',
                                                       b'0', b'1', b'0', b'0', b'0', b'1'])
                        self.assertEqual(status[13:15], [b'1', b'3'] if mode == 'heartbeat-query' else [b'0', b'0'])
                        self.assertEqual(status[15:], [b'0'])
                    state['shutdown_verified'].set()
                    self.assertTrue(state['wss_closed'].wait(3), 'current WSS close not observed')
                    self.assertEqual(state['eof'], [1, 2])
                    self.assertTrue(self.lock_available(root))
                    self.assertFalse((root / '.gin.credentials').exists())
                    for secret in (wire.TOKEN.encode(), b'HiddenSentinel'):
                        self.assertNotIn(secret, collector.data)
                        for file in root.rglob('*'):
                            if file.is_file():
                                self.assertNotIn(secret, file.read_bytes())
                    self.assertEqual(termios.tcgetattr(slave), before)
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=3)
                    proc.close()
                collector.finish()
                if pending_input is not None:
                    os.close(pending_input)
                os.close(master)
                os.close(slave)
                os.close(status_r)
                os.close(status_w)

    def test_beta_root_foreign(self):
        """Reject unauthorized root ownership or mode without repair, see docs/RESOURCE_ADMISSION.md."""
        with tempfile.TemporaryDirectory(prefix='gin-dynamic-fault-', dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            root.mkdir()
            root.chmod(0o777)
            with self.fixture() as (state, origin), contextlib.ExitStack() as cleanup:
                binary = ROOT / ('.build/gin_account_admission_observer' if SETUP_PROFILE else '.build/gin')
                proc, until = self.start_beta_cli(cleanup, tmp, root, origin, binary=binary)
                self.assertTrue(until(lambda: proc.poll() is not None))
                self.assertEqual(proc.returncode, 1, msg='GIN_ROOT_FOREIGN')
                self.assertEqual(root.stat().st_mode & 0o777, 0o777)
                self.assertTrue(root.is_dir())

    def test_beta_root_symlink(self):
        """Reject symlink ancestor without touching its store per docs/RESOURCE_ADMISSION.md."""
        with tempfile.TemporaryDirectory(prefix='gin-beta-symlink-', dir=str(ROOT / '.build')) as tmp:
            real = Path(tmp) / 'real'
            real.mkdir()
            link = Path(tmp) / 'link'
            link.symlink_to(real, target_is_directory=True)
            root = link / 'irc'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                proc, until = self.start_beta_cli(cleanup, tmp, root, origin)
                self.assertTrue(until(lambda: proc.poll() is not None))
                self.assertEqual(proc.returncode, 1, msg='GIN_ROOT_SYMLINK')
                self.assertEqual(list(real.iterdir()), [])

    def test_beta_root_hardlink(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            target = root / 'one/@aaron/out'
            master, slave = pty.openpty()
            collector = fifo.PTYTranscript(master)
            proc = None
            try:
                with self.fixture('unsafe-path') as (state, origin):
                    proc = PtyProcess(PREFIX + [str(ROOT / '.build/gin'), origin, 'SyntheticUser',
                                      '-d', str(root), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp)
                    try:
                        def until(predicate):
                            deadline = time.monotonic() + (30 if PREFIX else 5)
                            prompted = False
                            while time.monotonic() < deadline:
                                if predicate():
                                    return True
                                if proc.poll() is not None:
                                    return predicate()
                                if not prompted and b'Password: ' in collector.data:
                                    self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                                    os.write(master, b'HiddenSentinel\n')
                                    prompted = True
                                collector.stop.wait(.01)
                            return predicate()
                        self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                        self.assertFalse(self.lock_available(root))
                        target.parent.mkdir(mode=0o700)
                        target.write_bytes(b'preserve-me')
                        target.chmod(0o600)
                        alias = root / 'alias'
                        os.link(target, alias)
                        identity = target.stat()
                        state['begin'].set()
                        self.assertEqual(proc.wait(timeout=10 if PREFIX else 5), 1, msg='GIN_ROOT_HARDLINK')
                        self.assertEqual(old.read_bytes(), line(10))
                        self.assertTrue(self.lock_available(root))
                        self.assertEqual(state['ws'], 2)
                        self.assertFalse(state['joined'].is_set())
                        for entry in (target, alias):
                            self.assertFalse(entry.is_symlink())
                            self.assertTrue(entry.is_file())
                            self.assertTrue(os.path.samestat(entry.stat(), identity))
                            self.assertEqual(entry.stat().st_nlink, identity.st_nlink)
                            self.assertEqual(entry.read_bytes(), b'preserve-me')
                    finally:
                        state['release'].set()
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=3)
            finally:
                if proc is not None:
                    proc.close()
                collector.finish()
                os.close(master)
                os.close(slave)

    def test_beta_root_fifo(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            target = root / 'one/@aaron/in'
            master, slave = pty.openpty()
            collector = fifo.PTYTranscript(master)
            proc = None
            try:
                with self.fixture('unsafe-path') as (state, origin):
                    proc = PtyProcess(PREFIX + [str(ROOT / '.build/gin'), origin, 'SyntheticUser',
                                      '-d', str(root), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp)
                    try:
                        def until(predicate):
                            deadline = time.monotonic() + (30 if PREFIX else 5)
                            prompted = False
                            while time.monotonic() < deadline:
                                if predicate():
                                    return True
                                if proc.poll() is not None:
                                    return predicate()
                                if not prompted and b'Password: ' in collector.data:
                                    self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                                    os.write(master, b'HiddenSentinel\n')
                                    prompted = True
                                collector.stop.wait(.01)
                            return predicate()
                        self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                        self.assertFalse(self.lock_available(root))
                        target.parent.mkdir(mode=0o700)
                        target.write_bytes(b'preserve-me')
                        target.chmod(0o600)
                        identity = target.stat()
                        state['begin'].set()
                        self.assertEqual(proc.wait(timeout=10 if PREFIX else 5), 1, msg='GIN_ROOT_FIFO')
                        self.assertEqual(old.read_bytes(), line(10))
                        self.assertTrue(self.lock_available(root))
                        self.assertEqual(state['ws'], 2)
                        self.assertFalse(state['joined'].is_set())
                        for entry in (target,):
                            self.assertFalse(entry.is_symlink())
                            self.assertTrue(entry.is_file())
                            self.assertTrue(os.path.samestat(entry.stat(), identity))
                            self.assertEqual(entry.stat().st_nlink, identity.st_nlink)
                            self.assertEqual(entry.read_bytes(), b'preserve-me')
                    finally:
                        state['release'].set()
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=3)
            finally:
                if proc is not None:
                    proc.close()
                collector.finish()
                os.close(master)
                os.close(slave)

    def test_beta_root_permissions(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            root.mkdir()
            root.chmod(0o755)
            identity = root.stat()
            master, slave = pty.openpty()
            collector = fifo.PTYTranscript(master)
            proc = None
            try:
                with self.fixture('unsafe-path') as (state, origin):
                    proc = PtyProcess(PREFIX + [str(ROOT / '.build/gin'), origin, 'SyntheticUser',
                                      '-d', str(root), '-a', str(self.certdir / 'ca.pem')], slave, cwd=tmp)
                    try:
                        def until(predicate):
                            deadline = time.monotonic() + (30 if PREFIX else 5)
                            prompted = False
                            while time.monotonic() < deadline:
                                if predicate():
                                    return True
                                if proc.poll() is not None:
                                    return predicate()
                                if not prompted and b'Password: ' in collector.data:
                                    self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                                    os.write(master, b'HiddenSentinel\n')
                                    prompted = True
                                collector.stop.wait(.01)
                            return predicate()
                        self.assertTrue(until(lambda: proc.poll() is not None))
                        self.assertEqual(proc.wait(timeout=10 if PREFIX else 5), 1, msg='GIN_ROOT_PERMISSIONS')
                        self.assertEqual(root.stat().st_mode & 0o777, 0o755)
                        self.assertTrue(os.path.samestat(root.stat(), identity))
                    finally:
                        state['release'].set()
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=3)
            finally:
                if proc is not None:
                    proc.close()
                collector.finish()
                os.close(master)
                os.close(slave)

    def start_beta_cli(self, cleanup, tmp, root, endpoint, limit=None, binary=ROOT / '.build/gin'):
        master, slave = pty.openpty()
        cleanup.callback(os.close, master)
        cleanup.callback(os.close, slave)
        transcript = fifo.PTYTranscript(master)
        cleanup.callback(transcript.finish)
        args = PREFIX + [str(binary), endpoint, 'SyntheticUser',
                         '-d', str(root), '-a', str(self.certdir / 'ca.pem')]
        if limit is not None:
            args = [os.sys.executable, '-c', 'import os,resource,sys; n=int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_NOFILE,(n,n)); os.execvp(sys.argv[2],sys.argv[2:])', str(limit)] + args
        child = PtyProcess(args, slave, cwd=tmp)
        cleanup.callback(child.close)
        def reap():
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3)
        cleanup.callback(reap)
        sent = threading.Event()
        def until(predicate):
            deadline = time.monotonic() + (30 if PREFIX else 5)
            while time.monotonic() < deadline:
                if predicate():
                    return True
                if child.poll() is not None:
                    return predicate()
                if not sent.is_set() and b'Password: ' in transcript.data:
                    self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
                    os.write(master, b'HiddenSentinel\n')
                    sent.set()
                transcript.stop.wait(.01)
            return predicate()
        return child, until

    def test_beta_lease_reentry(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                owner, until = start()
                self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                self.assertFalse(self.lock_available(root))
                identity = (root / '.gin.lock').stat()
                with self.fixture('unsafe-path') as (second, other_origin):
                    other, wait_other = start(other_origin)
                    self.assertTrue(wait_other(lambda: other.poll() is not None))
                    self.assertEqual(other.returncode, 1)
                    self.assertEqual(second['records'], EXPECTED[:8])
                self.assertIsNone(owner.poll())
                self.assertTrue(os.path.samestat(identity, (root / '.gin.lock').stat()))
                self.assertFalse(self.lock_available(root), msg='GIN_LEASE_REENTRY')
                self.assertEqual(old.read_bytes(), line(10))
                state['shutdown_requested'].set()
                owner.send_signal(signal.SIGTERM)
                self.assertEqual(owner.wait(timeout=5), 0)
                self.assertTrue(self.lock_available(root))

    def test_beta_lease_pre_publish(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                old.parent.mkdir(parents=True, mode=0o700)
                root.chmod(0o700)
                (root / 'one').chmod(0o700)
                old.mkdir(mode=0o700)
                proc, until = start()
                self.assertTrue(until(lambda: proc.poll() is not None))
                self.assertEqual(proc.returncode, 1)
                self.assertTrue(old.is_dir())
                self.assertFalse((root / '.gin.checkpoint').exists())
                self.assertTrue((root / '.gin.lock').is_file())
                self.assertTrue(self.lock_available(root), msg='GIN_LEASE_PRE_PUBLISH')

    def test_beta_lease_post_publish(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                proc, until = start()
                self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                self.assertFalse(self.lock_available(root))
                new = root / 'one/@aaron/out'
                new.parent.symlink_to(old.parent, target_is_directory=True)
                state['begin'].set()
                self.assertEqual(proc.wait(timeout=5), 1)
                self.assertFalse(state['joined'].is_set())
                self.assertEqual(old.read_bytes(), line(10))
                self.assertTrue(new.parent.is_symlink())
                self.assertTrue(self.lock_available(root), msg='GIN_LEASE_POST_PUBLISH')

    def test_beta_fd_setup(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                proc, until = start(limit=16)
                self.assertTrue(until(lambda: proc.poll() is not None))
                self.assertEqual(proc.returncode, 1)
                self.assertTrue((root / '.gin.lock').is_file())
                self.assertTrue(self.lock_available(root), msg='GIN_FD_SETUP')
                self.assertFalse(old.exists() and old.read_bytes())

    def test_beta_fd_recovery(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp, contextlib.closing(socket.socket()) as bound:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            bound.bind(('127.0.0.1', 0))
            with self.fixture('unsafe-path', bound=bound) as (state, origin), contextlib.ExitStack() as cleanup:
                proc, until = self.start_beta_cli(cleanup, tmp, root, origin, 16)
                self.assertTrue(until(lambda: proc.poll() is not None))
                self.assertEqual(proc.returncode, 1)
                self.assertTrue(self.lock_available(root))
            with self.fixture('unsafe-path', bound=bound) as (fresh, endpoint), contextlib.ExitStack() as cleanup:
                self.assertEqual(endpoint, origin)
                retry, ready = self.start_beta_cli(cleanup, tmp, root, endpoint)
                self.assertTrue(ready(lambda: old.exists() and old.read_bytes() == line(10)), msg='GIN_FD_RECOVERY')
                self.assertIsNone(retry.poll())
                self.assertFalse(self.lock_available(root))
                fresh['shutdown_requested'].set()
                retry.send_signal(signal.SIGTERM)
                self.assertEqual(retry.wait(timeout=5), 0)
            self.assertTrue(self.lock_available(root))

    def test_beta_fd_cancel(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('fifo', [{'method':'POST','target':'/networks/one/channels/Peer/messages','body':{'body':'pending'}}]) as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                proc, until = start()
                self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                state['begin'].set()
                self.assertTrue(until(state['joined'].is_set))
                state['ack'].set()
                self.assertTrue(until(state['http'].is_set))
                state['release'].set()
                self.assertTrue(until(lambda: (root / 'one/@aaron/out').read_bytes() == line(10) + line(20)))
                fd = os.open(root / 'one/@peer/in', os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                cleanup.callback(os.close, fd)
                self.assertEqual(os.write(fd, b'pending\n'), 8)
                self.assertTrue(until(state['operation_entered'][0].is_set))
                state['shutdown_requested'].set()
                proc.send_signal(signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=5), 0)
                state['operation_cancelled'][0].set()
                state['operation_release'][0].set()
                self.assertEqual(state['operations'], [('POST', '/networks/one/channels/Peer/messages')], msg='GIN_FD_CANCEL')
                self.assertTrue(self.lock_available(root))

    def test_beta_fault_prefix(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            with self.fixture('unsafe-output') as (state, origin), contextlib.ExitStack() as cleanup:
                def start(endpoint=origin, limit=None):
                    return self.start_beta_cli(cleanup, tmp, root, endpoint, limit)
                proc, until = start()
                self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                identity = old.stat()
                state['begin'].set()
                self.assertTrue(until(state['joined'].is_set))
                self.assertTrue(until(lambda: old.read_bytes() == line(10) + line(20)))
                prefix = old.read_bytes()
                new = root / 'one/@aaron/out'
                new.chmod(0o644)
                state['ack'].set()
                self.assertTrue(until(state['http'].is_set))
                self.assertTrue(until(lambda: old.read_bytes() == prefix + line(30)))
                state['release'].set()
                self.assertEqual(proc.wait(timeout=5), 1)
                self.assertTrue(os.path.samestat(identity, old.stat()))
                self.assertEqual(old.read_bytes(), prefix + line(30), msg='GIN_FAULT_PREFIX')
                self.assertEqual(new.read_bytes(), b'')

    def test_reject_directory_in_place_of_new_output(self):
        with tempfile.TemporaryDirectory(dir=str(ROOT / '.build')) as tmp:
            root = Path(tmp) / 'irc'
            old = root / 'one/@peer/out'
            target = root / 'one/@aaron/out'
            with self.fixture('unsafe-path') as (state, origin), contextlib.ExitStack() as cleanup:
                proc, until = self.start_beta_cli(cleanup, tmp, root, origin)
                self.assertTrue(until(lambda: old.exists() and old.read_bytes() == line(10)))
                self.assertFalse(self.lock_available(root))
                target.parent.mkdir(mode=0o700)
                target.mkdir(mode=0o700)
                state['begin'].set()
                self.assertEqual(proc.wait(timeout=10 if PREFIX else 5), 1)
                self.assertEqual(old.read_bytes(), line(10))
                self.assertEqual(state['ws'], 2)
                self.assertFalse(state['joined'].is_set())


if __name__ == '__main__':
    unittest.main(verbosity=2)
