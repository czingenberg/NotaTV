#!/usr/bin/env python3
"""A fake Jellyfin for the Channels app (Debat 28 / N6): only what the Jellyfin app's library() asks for.

  python3 scripts/mocks/channels-mock.py <video.mp4> [--port 18096]

60 movies (genres Action/Comedy/Drama, 1980-2019, 85-130 min) of which 3 have no length (must be left out), and a
series with 3 seasons of 8 episodes (22 min). Every /Videos/<id>/stream serves <video.mp4>, so playback works with mpv.
Sign Jellyfin in with these settings in the test's notatv.conf:
  jf_url=http://127.0.0.1:18096   jf_token=TOKEN   jf_uid=u1
"""
import http.server
import json
import os
import re
import sys

VIDEO = sys.argv[1] if len(sys.argv) > 1 else ''
PORT = int(sys.argv[sys.argv.index('--port') + 1]) if '--port' in sys.argv else 18096
GENRES = ['Action', 'Comedy', 'Drama']


def items():
    out = []
    for i in range(60):
        it = {"Id": "m%d" % i, "Name": "Movie %d" % i, "Type": "Movie", "ProductionYear": 1980 + (i * 7) % 40,
              "Genres": [GENRES[i % 3]], "RunTimeTicks": (85 + (i * 13) % 46) * 60 * 10 ** 7}
        if i in (5, 17, 33):
            it.pop("RunTimeTicks")  # no known length
        out.append(it)
    for s in range(1, 4):
        for e in range(1, 9):
            out.append({"Id": "e%d_%d" % (s, e), "Name": "Episode %d" % e, "Type": "Episode", "SeriesName": "The Show",
                        "SeriesId": "s1", "ParentIndexNumber": s, "IndexNumber": e, "RunTimeTicks": 22 * 60 * 10 ** 7})
    return out


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        sys.stderr.write('%s\n' % (fmt % a))

    def send_json(self, o):
        b = json.dumps(o).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path, _, q = self.path.partition('?')
        if re.match(r'/Users/\w+/Items$', path):
            if 'IncludeItemTypes=Series' in q:
                return self.send_json({"Items": [{"Id": "s1", "Name": "The Show", "Genres": ["Comedy"]}]})
            return self.send_json({"Items": items()})
        if re.match(r'/Videos/\w+/stream$', path) and VIDEO and os.path.isfile(VIDEO):
            size = os.path.getsize(VIDEO)
            rng = self.headers.get('Range')
            start, end = 0, size - 1
            m = re.match(r'bytes=(\d+)-(\d*)', rng or '')
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            self.send_response(206 if m else 200)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(end - start + 1))
            if m:
                self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
            self.end_headers()
            with open(VIDEO, 'rb') as f:
                f.seek(start)
                self.wfile.write(f.read(end - start + 1))
            return
        self.send_response(404)
        self.end_headers()


if __name__ == '__main__':
    print('fake Jellyfin on http://127.0.0.1:%d (jf_token=TOKEN, jf_uid=u1)' % PORT, flush=True)
    http.server.ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()
