#a Wayback Machine of the tests' own, on a port of this machine: captures of made-up pages, each at a moment,
#answered the way the real one answers - a request at any moment redirected to the capture nearest it, a
#page that redirected kept as the redirect, an address never captured a 404, a listing of an address's
#captures as JSON rows. trouble can be queued, a busy answer for the next request that fits
import json
import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

import wayback


def key(url):
    #the fake's own idea of one address, kept apart from the plugin's so a fault there cannot hide itself
    url = re.sub(r"^[a-z]+:/*", "", url.split("#")[0], flags=re.I)
    host, _, rest = url.partition("/")
    host = host.lower().replace(":80", "")
    host = host[4:] if host.startswith("www.") else host
    path, mark, query = rest.partition("?")
    return host + "/" + re.sub(r"/+", "/", path).rstrip("/") + mark + query


def moment(stamp):
    stamp = stamp[:14]
    return datetime.strptime(stamp + "20000101000000"[len(stamp):], "%Y%m%d%H%M%S")


class Capture:
    def __init__(self, url, stamp, body, status, location, kind):
        self.url, self.stamp, self.body = url, stamp, body
        self.status, self.location, self.kind = status, location, kind


class FakeArchive:
    def __init__(self):
        self.held = {}
        self.trouble = []
        self.asked = []
        self.listed = 0
        self.base = None

    def capture(self, url, stamp, body=b"", status=200, location=None, kind="text/html"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.held.setdefault(key(url), []).append(Capture(url, stamp, body, status, location, kind))

    def busy(self, status=429, headers=None, when=lambda path: True):
        #the next request whose path when() likes is answered with status, once
        self.trouble.append((when, status, headers or {}))

    def nearest(self, url, stamp):
        held = self.held.get(key(url)) or []
        if not held:
            return None
        return min(held, key=lambda one: abs((moment(one.stamp) - moment(stamp)).total_seconds()))


class Handler(BaseHTTPRequestHandler):
    archive = None

    def log_message(self, *args):
        pass

    def answer(self, status, body=b"", headers=None):
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        archive = self.archive
        archive.asked.append(self.path)
        for at, (when, status, headers) in enumerate(archive.trouble):
            if when(self.path):
                del archive.trouble[at]
                return self.answer(status, b"busy", headers)
        if self.path.startswith("/cdx/search/cdx"):
            return self.listing()
        found = re.match(r"^/web/(\d{1,14})([a-z]{2}_)?/(.*)$", self.path, re.S)
        if not found:
            return self.answer(404)
        stamp, flag, url = found.group(1), found.group(2) or "", found.group(3)
        held = archive.nearest(url, stamp)
        if held is None:
            return self.answer(404, b"Wayback Machine has not archived that URL.")
        if held.stamp != stamp:
            return self.answer(302, headers={"Location": "/web/{0}{1}/{2}".format(held.stamp, flag, held.url)})
        if held.location:
            return self.answer(302, headers={"Location": "/web/{0}{1}/{2}".format(stamp, flag, held.location)})
        self.answer(held.status, held.body, {"Content-Type": held.kind})

    def listing(self):
        #one address's captures, or with matchType=prefix every address under it, between from and to,
        #limit rows at a time with the key to carry on from after an empty row, as the real one pages
        query = parse_qs(urlsplit(self.path).query)
        url = query["url"][0]
        filters = query.get("filter", [])
        if query.get("matchType") == ["prefix"]:
            held = [one for where, captures in sorted(self.archive.held.items())
                    if where.startswith(key(url)) for one in captures]
        else:
            held = self.archive.held.get(key(url)) or []
        found = []
        for one in held:
            status = "302" if one.location else str(one.status)
            mimetype = one.kind.split(";")[0]
            if "statuscode:200" in filters and status != "200":
                continue
            if any(f.startswith("mimetype:") and f != "mimetype:" + mimetype for f in filters):
                continue
            if "from" in query and moment(one.stamp) < moment(query["from"][0]):
                continue
            if "to" in query and moment(one.stamp) > moment(query["to"][0]):
                continue
            found.append([one.stamp, one.url, status, mimetype])
        self.archive.listed += 1
        start = int(query.get("resumeKey", ["0"])[0])
        limit = int(query.get("limit", [len(found) or 1])[0])
        rows = [["timestamp", "original", "statuscode", "mimetype"]] + found[start:start + limit]
        if "showResumeKey" in query and start + limit < len(found):
            rows += [[], [str(start + limit)]]
        self.answer(200, json.dumps(rows if len(rows) > 1 else []).encode(), {"Content-Type": "application/json"})


@pytest.fixture(autouse=True)
def no_library_elements(monkeypatch):
    #run from inside a ZornCoMix checkout, plugin.py would find that checkout's own element_paths.json and
    #every test would depend on what is in it. a test that wants a file says so
    import plugin
    monkeypatch.setattr(plugin, "library_elements", lambda: None)


@pytest.fixture
def archive():
    fake = FakeArchive()
    handler = type("Bound", (Handler,), {"archive": fake})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.base = "http://127.0.0.1:{0}".format(server.server_address[1])
    yield fake
    server.shutdown()
    server.server_close()


class Clock:
    #time that passes only when slept through, every sleep written down
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def said():
    return []


@pytest.fixture
def machine(archive, clock, said):
    #a Wayback pinned to the summer of 2016, as a comic added from a capture then would be
    def make(stamp="20160812000000", wait=0, **more):
        return wayback.Wayback(stamp, wait=wait, base=archive.base, sleep=clock.sleep, clock=clock,
                               say=said.append, **more)
    return make
