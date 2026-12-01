#!/usr/bin/env python3
"""Fake camera sources for testing the Cameras app on the PC (never point tests at real cameras).

  python3 scripts/mocks/cameras-mock.py <video.ts> <still.jpg>

Serves, with every port 20000 higher than the real one (tvshell: NOTATV_CAMSCAN_PORTOFF=20000
NOTATV_CAMSCAN_HOSTS=127.0.0.2,127.0.0.3,127.0.0.4,127.0.0.5):
  127.0.0.2:20080  Reolink camera (HTTP API): user admin / password secret, RTSP off until SetNetPort,
                   no RTSP server (the app falls back to the camera's FLV stream = the video), Snap = the still
  127.0.0.3:25000  Synology Surveillance Station: user nas / password pw, asks for a 2-step code (123456)
                   unless the device token from that login is sent; two cameras, live path = the video
  127.0.0.4:20554  something answering on the RTSP port, but no stream (the "no video" path)
  127.0.0.5:28123  Home Assistant: token hatoken, camera.front with access_token, WebSocket camera/stream -> HLS
MOCK_SNAP_DELAY=<seconds>: every still answers that much later (a slow camera; shows whether the tiles load at once)
"""
import base64, hashlib, json, os, socket, struct, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VIDEO = open(sys.argv[1], 'rb').read()
STILL = open(sys.argv[2], 'rb').read()
state = {'rtsp': 0, 'tokens': set(), 'sids': set(), 'did': 'dev-notatv-1', 'log': []}


T0 = time.time()
SNAP_DELAY = float(os.environ.get('MOCK_SNAP_DELAY') or 0)


def log(*a):
    print('%6.2f' % (time.time() - T0), *a, flush=True)


class Base(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n).decode() if n else ''


class Reolink(Base):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == '/cgi-bin/api.cgi' and q.get('cmd') == ['Snap']:
            ok = q.get('user') == ['admin'] and q.get('password') == ['secret']
            log('reolink Snap', q.get('channel', ['?'])[0], 'ok' if ok else 'denied', 'small' if 'width' in q else 'full')
            time.sleep(SNAP_DELAY)
            return self.send(200, STILL, 'image/jpeg') if ok else self.send(200, [{'cmd': 'Snap', 'code': 1}])
        if u.path == '/flv':
            ok = q.get('user') == ['admin'] and q.get('password') == ['secret']
            log('reolink flv', 'ok' if ok else 'denied')
            return self.send(200, VIDEO, 'video/mp2t') if ok else self.send(401, 'no')
        self.send(404, 'no')

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            req = json.loads(self.body() or '[]')[0]
        except Exception:
            return self.send(400, 'bad')
        cmd = req.get('cmd')
        tok = (q.get('token') or [''])[0]
        log('reolink', cmd)
        if cmd == 'Login':
            usr = req['param']['User']
            if usr.get('userName') == 'admin' and usr.get('password') == 'secret':
                state['tokens'].add('tok123')
                return self.send(200, [{'cmd': 'Login', 'code': 0, 'value': {'Token': {'leaseTime': 3600, 'name': 'tok123'}}}])
            return self.send(200, [{'cmd': 'Login', 'code': 1, 'error': {'detail': 'login failed', 'rspCode': -7}}])
        if tok not in state['tokens']:
            return self.send(200, [{'cmd': cmd, 'code': 1, 'error': {'detail': 'please login first', 'rspCode': -6}}])
        v = None
        if cmd == 'GetDevInfo':
            v = {'DevInfo': {'model': 'RLC-810A', 'name': 'Indkoersel', 'channelNum': 1, 'type': 'IPC'}}
        elif cmd == 'GetNetPort':
            v = {'NetPort': {'httpPort': 80, 'httpsPort': 443, 'rtspPort': 20554 + 1000, 'rtspEnable': state['rtsp'], 'onvifEnable': 0}}
        elif cmd == 'SetNetPort':
            state['rtsp'] = req['param']['NetPort']['rtspEnable']
            log('reolink RTSP turned', 'on' if state['rtsp'] else 'off')
            v = {'rspCode': 200}
        elif cmd == 'GetEnc':
            v = {'Enc': {'channel': 0, 'mainStream': {'size': '3840*2160', 'vType': 'h265'}}}
        elif cmd == 'Logout':
            state['tokens'].discard(tok)
            v = {'rspCode': 200}
        if v is None:
            return self.send(200, [{'cmd': cmd, 'code': 1, 'error': {'detail': 'not supported', 'rspCode': -9}}])
        self.send(200, [{'cmd': cmd, 'code': 0, 'value': v}])


class Syno(Base):
    def params(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if self.command == 'POST':
            q.update(dict(urllib.parse.parse_qsl(self.body())))
        return u.path, q

    def do_GET(self):
        self.handle_any()

    def do_POST(self):
        self.handle_any()

    def handle_any(self):
        path, q = self.params()
        api, method = q.get('api', ''), q.get('method', '')
        log('synology', path, api, method, 'otp' if 'otp_code' in q else '', 'did' if 'device_id' in q else '')
        if path == '/webapi/query.cgi':
            d = {'SYNO.API.Auth': {'path': 'auth.cgi', 'minVersion': 1, 'maxVersion': 7},
                 'SYNO.SurveillanceStation.Camera': {'path': 'entry.cgi', 'minVersion': 1, 'maxVersion': 9}}
            return self.send(200, {'success': True, 'data': {k: v for k, v in d.items() if k in q.get('query', '') or q.get('query') == 'ALL'}})
        if path == '/webapi/auth.cgi' and method == 'login':
            if q.get('account') != 'nas' or q.get('passwd') != 'pw':
                return self.send(200, {'success': False, 'error': {'code': 400}})
            if q.get('device_id') != state['did']:
                if 'otp_code' not in q:
                    return self.send(200, {'success': False, 'error': {'code': 403}})
                if q['otp_code'] != '123456':
                    return self.send(200, {'success': False, 'error': {'code': 404}})
            sid = 'sid%d' % (len(state['sids']) + 1)
            state['sids'].add(sid)
            d = {'sid': sid}
            if q.get('enable_device_token') == 'yes':
                d['did'] = state['did']
            return self.send(200, {'success': True, 'data': d})
        if path == '/webapi/entry.cgi':
            if q.get('_sid') not in state['sids']:
                return self.send(200, {'success': False, 'error': {'code': 119}})
            if method == 'List':
                return self.send(200, {'success': True, 'data': {'total': 3, 'cameras': [
                    {'id': 1, 'newName': 'Garage', 'enabled': True},
                    {'id': 2, 'newName': 'Have', 'enabled': True},
                    {'id': 3, 'newName': 'Slukket', 'enabled': False}]}})
            if method == 'GetLiveViewPath':
                host = self.headers.get('Host')
                return self.send(200, {'success': True, 'data': [{'id': int(q.get('idList', '1')),
                                       'rtspPath': '"http://%s/live/%s.ts"' % (host, q.get('idList'))}]})
            if method == 'GetSnapshot':
                return self.send(200, STILL, 'image/jpeg')
        if path.startswith('/live/'):
            return self.send(200, VIDEO, 'video/mp2t')
        self.send(404, 'no')


class HA(Base):
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == '/api/websocket':
            return self.websocket()
        if u.path.startswith('/api/hls/'):
            log('ha hls', u.path.rsplit('/', 1)[-1])
            if u.path.endswith('.m3u8'):
                return self.send(200, '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXT-X-MEDIA-SEQUENCE:0\n'
                                      '#EXTINF:10.0,\nsegment.ts\n#EXT-X-ENDLIST\n', 'application/vnd.apple.mpegurl')
            return self.send(200, VIDEO, 'video/mp2t')
        if u.path.startswith('/api/camera_proxy/'):
            log('ha still', u.path.rsplit('/', 1)[-1], 'size', q.get('width', ['full'])[0], 'x', q.get('height', ['full'])[0])
            time.sleep(SNAP_DELAY)
            return self.send(200, STILL, 'image/jpeg') if q.get('token') == ['camtok'] else self.send(401, 'no')
        if self.headers.get('Authorization') != 'Bearer hatoken':
            return self.send(401, 'no')
        if u.path == '/api/':
            return self.send(200, {'message': 'API running.'})
        if u.path == '/api/states':
            log('ha states')
            time.sleep(SNAP_DELAY * 2)
            return self.send(200, [{'entity_id': 'camera.front', 'state': 'streaming',
                                    'attributes': {'access_token': 'camtok', 'friendly_name': 'Hoveddoer'}},
                                   {'entity_id': 'camera.back', 'state': 'idle',
                                    'attributes': {'access_token': 'camtok', 'friendly_name': 'Bagdoer'}},
                                   {'entity_id': 'binary_sensor.door', 'state': 'off', 'attributes': {}}])
        self.send(404, 'no')

    def websocket(self):
        key = self.headers.get('Sec-WebSocket-Key', '')
        acc = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', acc)
        self.end_headers()
        self.wfile.flush()
        s = self.connection

        def send(o):
            d = json.dumps(o).encode()
            h = bytes([0x81]) + (bytes([len(d)]) if len(d) < 126 else bytes([126]) + struct.pack('>H', len(d)))
            s.sendall(h + d)

        def recv():
            h = s.recv(2)
            if len(h) < 2:
                return None
            n = h[1] & 0x7F
            if n == 126:
                n = struct.unpack('>H', s.recv(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', s.recv(8))[0]
            mask = s.recv(4)
            d = b''
            while len(d) < n:
                d += s.recv(n - len(d))
            return json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(d)))

        send({'type': 'auth_required', 'ha_version': '2026.11.0'})
        m = recv()
        if not m or m.get('access_token') != 'hatoken':
            log('ha ws auth failed')
            send({'type': 'auth_invalid', 'message': 'bad'})
            return
        send({'type': 'auth_ok', 'ha_version': '2026.11.0'})
        m = recv()
        log('ha ws', m.get('type'), m.get('entity_id'))
        send({'type': 'event', 'id': 99, 'event': {}})  # something else first
        send({'id': m['id'], 'type': 'result', 'success': True, 'result': {'url': '/api/hls/abc123/master_playlist.m3u8'}})
        self.close_connection = True


def serve(addr, cls):
    ThreadingHTTPServer(addr, cls).serve_forever()


def rtsp_dummy():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('127.0.0.4', 20554))
    s.listen(8)
    while True:
        c, _ = s.accept()
        c.close()


for a, c in [(('127.0.0.2', 20080), Reolink), (('127.0.0.3', 25000), Syno), (('127.0.0.5', 28123), HA)]:
    threading.Thread(target=serve, args=(a, c), daemon=True).start()
threading.Thread(target=rtsp_dummy, daemon=True).start()
log('cameras-mock ready')
threading.Event().wait()
