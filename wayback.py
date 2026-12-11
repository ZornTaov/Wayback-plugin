#the Internet Archive's Wayback Machine, as this plugin talks to it: a page or a picture as it was captured
#near one moment, the captures there are of one address, and the comic found on a captured page. every
#request waits its turn and backs off when archive.org says it is busy, since it shuts out a client that asks
#too fast for a good while after. and every one is pinned to the moment the comic was added with: a dead
#comic's domain is often somebody else's by now, and "the latest capture" of a page would be their site
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urldefrag, urljoin, urlsplit

import requests
from lxml import etree, html

ARCHIVE = "https://web.archive.org"
#plain, and naming no one
AGENT = "ZornCoMix Wayback plugin (python-requests)"
#archive.org's ways of saying "not now": too many requests, or a gateway that gave up waiting - the listing
#of a busy site's captures times out this way more often than not. any other answer is about the capture
BUSY = (429, 502, 503, 504)
#how long it is left alone after a busy answer that says nothing of when to come back: a minute, doubling
#each time it says so again, to a quarter of an hour. an answer asking for longer than that is a client shut
#out for now, and a run that sat waiting it out would only be stopped at its deadline having done nothing
BACKOFF, LONGEST = 60, 15 * 60
#busy answers in a row, or connections refused, before the run gives up for the day. archive.org drops the
#connection of a client it has shut out rather than saying so
GIVE_UP = 4
#seconds to connect, and to wait for an answer: a listing of a few hundred captures can take most of a minute
TIMEOUT = (30, 120)
#rows in each answer of a listing: a few hundred pages of a site per request
LISTED_ROWS = 2000
CAPTURE = re.compile(r"^/web/(\d{1,14})([a-z]{2}_)?/(.*)$", re.S)


class Blocked(Exception):
    #archive.org is refusing this client for now. what was done is kept, and the next run carries on
    pass


def stamp_time(stamp):
    #a capture's moment, from its 14 digits or as few of them as an address gives: 2016 is the start of 2016
    stamp = (stamp or "")[:14]
    return datetime.strptime(stamp + "20000101000000"[len(stamp):], "%Y%m%d%H%M%S")


def split_capture(url):
    #(the moment, the original address) of a Wayback address, or None for one that is not. the original is
    #everything after the moment, query and all, and an http:/ that something along the way folded to one
    #slash is given its second back
    parts = urlsplit(url or "")
    if not parts.netloc:
        return None
    found = CAPTURE.match(url[len(parts.scheme) + 3 + len(parts.netloc):])
    if not found:
        return None
    original = re.sub(r"^(https?):/+", r"\1://", found.group(3), flags=re.I)
    return found.group(1), original


def page_key(url):
    #an address as the Wayback files it, near enough to tell whether a capture is of the page asked for: the
    #site's own links end in a slash that its captures do not, http and https and www are one site, and
    #:80 is the port anyway. a path's doubled slash - a site that wrote files//comics in every page - is
    #folded too, as the Wayback folds it. the fragment never reaches the server, so it is no part of the page
    url = urldefrag((url or "").strip())[0]
    url = re.sub(r"^[a-z]+:/*", "", url, flags=re.I)
    host, _, rest = url.partition("/")
    host = re.sub(r"(:80|:443)$", "", host.lower())
    host = host[4:] if host.startswith("www.") else host
    path, mark, query = rest.partition("?")
    path = re.sub(r"/{2,}", "/", path).rstrip("/")
    return (host + "/" + path + mark + query).lower()


def same_page(one, other):
    return page_key(one) == page_key(other)


def variants(url):
    #the other ways an address may have been captured under, for a page the Wayback holds no capture of as
    #its link has it: with the trailing slash and without, with www and without. the address itself first
    parts = urlsplit(url)
    host = parts.netloc
    hosts = [host, host[4:] if host.lower().startswith("www.") else "www." + host]
    path = parts.path or "/"
    paths = [path, path.rstrip("/") if path.endswith("/") and path != "/" else path + "/"]
    found = []
    for one in hosts:
        for way in paths:
            address = "{0}://{1}{2}{3}".format(parts.scheme or "http", one, way,
                                               "?" + parts.query if parts.query else "")
            if address not in found:
                found.append(address)
    return found


def site_of(url):
    #the site an address belongs to, with the www that some links carry and others do not left off
    host = (urlsplit(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def same_site(one, other):
    there, ours = site_of(one), site_of(other)
    return bool(there and ours) and (there == ours or there.endswith("." + ours) or ours.endswith("." + there))


class Capture:
    #one page as a capture holds it: the address it was asked for by, the moment of the capture that
    #answered, the HTML the site served then, and the character set its answer said that is in, if it did
    def __init__(self, url, stamp, body, charset=None):
        self.url = url
        self.stamp = stamp
        self.body = body
        self.charset = charset


def charset_of(answer):
    #only what the answer's own header says: requests fills in Latin-1 for any text that says nothing
    found = re.search(r"charset=[\"']?([\w.:-]+)", answer.headers.get("Content-Type") or "", re.I)
    return found.group(1) if found else None


class Wayback:
    #every request this plugin makes, one at a time, each pinned to a moment. sleep and clock are swapped
    #out by the tests, so a quarter hour's backing off takes no time at all
    def __init__(self, stamp, wait=5.0, base=ARCHIVE, session=None, sleep=time.sleep, clock=time.monotonic,
                 say=None):
        self.stamp = stamp
        self.wait = float(wait)
        self.base = base.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = AGENT
        self.sleep = sleep
        self.clock = clock
        self.say = say or (lambda line: print(line, flush=True))
        self.failures = 0
        self.next_at = None
        #what archive.org has seen of this run, redirects and all, for saying how hard it was asked
        self.sent = 0
        self.busy = 0
        self.began = None
        #page_key -> (moment, address as captured) of each page's capture, from a listing (exact_from)
        self.exact = {}

    def address(self, url, stamp=None, flag="id_"):
        #id_ is the page as the site served it - no toolbar, no rewritten links - and im_ a picture's own
        #bytes. either way the Wayback answers with the capture nearest the moment, by a redirect
        return "{0}/web/{1}{2}/{3}".format(self.base, stamp or self.stamp, flag, url)

    def take_turn(self):
        #a few seconds between requests, and a little more by chance, so a long run does not knock at exactly
        #the same beat all night - the beat is what a rate limit is looking for
        now = self.clock()
        if self.began is None:
            self.began = now
        if self.next_at is not None and now < self.next_at:
            self.sleep(self.next_at - now)

    def done_turn(self, hops=1):
        #the wait is for every request archive.org saw, and a page asked for at any moment but its capture's
        #own is two: the redirect to the nearest capture, then the capture. counted as one, a run said to ask
        #every 5s asks every 2.5s, which is the difference between under the limit and over it
        self.sent += hops
        self.next_at = self.clock() + self.wait * hops + random.uniform(0, self.wait / 5)

    def pace(self):
        #how hard this run asked, in a line
        if not self.sent or self.began is None:
            return "No requests were made to archive.org."
        minutes = max(self.clock() - self.began, 1) / 60
        return "{0} request(s) to archive.org in {1:.1f} min, {2:.1f} a minute; {3} busy answer(s).".format(
            self.sent, minutes, self.sent / minutes, self.busy)

    def back_off(self, why, asked=None):
        #counted towards giving up whatever the reason, and waited out unless it is time to give up already
        self.failures += 1
        if asked is not None and asked > LONGEST:
            raise Blocked("archive.org asks to be left alone for {0:.0f} minutes ({1})".format(asked / 60, why))
        if self.failures >= GIVE_UP:
            raise Blocked("archive.org refused {0} requests in a row, the last {1}".format(self.failures, why))
        wait = asked if asked is not None else min(BACKOFF * 2 ** (self.failures - 1), LONGEST)
        self.say("  archive.org is busy ({0}); waiting {1:.0f}s".format(why, wait))
        self.sleep(wait)

    def get(self, url, params=None, busy=BUSY):
        #the answer to one request, after however many tries it takes; None for an address that redirects
        #round and round, which is no capture at all. raises Blocked when archive.org will not answer. busy is
        #the answers waited out and asked again; any other is handed back
        while True:
            self.take_turn()
            try:
                answer = self.session.get(url, params=params, timeout=TIMEOUT)
            except requests.TooManyRedirects:
                self.done_turn(30)
                self.failures = 0
                return None
            except (requests.ConnectionError, requests.Timeout) as error:
                self.done_turn()
                self.busy += 1
                self.back_off(type(error).__name__)
                continue
            self.done_turn(1 + len(answer.history))
            if answer.status_code in busy:
                self.busy += 1
                self.back_off("HTTP {0}".format(answer.status_code), retry_after(answer))
                continue
            self.failures = 0
            return answer

    def page(self, url, stamp=None):
        #the page at url as captured nearest the moment, or None: never captured, or the capture nearest is
        #of somewhere else. the Wayback keeps a page that redirected - to the home page, to the parked
        #domain it became - as a redirect, and follows it, so a capture that lands elsewhere is no capture
        #of this page, however much it looks like one. a page the listing found is asked for at its own
        #capture, under the address it was captured as, which the Wayback answers without a redirect
        listed = self.exact.get(page_key(url)) if stamp is None else None
        answer = self.get(self.address(listed[1], listed[0], "id_") if listed else self.address(url, stamp, "id_"))
        if answer is None or answer.status_code != 200:
            return None
        landed = split_capture(answer.url)
        if not landed or not same_page(landed[1], url):
            self.say("  {0}: the capture nearest {1} is of {2}, so it is no capture of this page".format(
                url, stamp or self.stamp, landed[1] if landed else answer.url))
            return None
        return Capture(url, landed[0], answer.content, charset_of(answer))

    def image(self, src, stamp=None):
        #(the picture's bytes exactly as they were served, the moment of the capture, the type it was served
        #as), or None. a capture that is a web page - an error page, the parked domain - is no picture,
        #whatever its address says
        answer = self.get(self.address(src, stamp, "im_"))
        if answer is None or answer.status_code != 200 or not answer.content:
            return None
        landed = split_capture(answer.url)
        if not landed or not same_page(landed[1], src):
            return None
        kind = (answer.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind.startswith(("text/", "application/xhtml")):
            return None
        return answer.content, landed[0], kind

    def captures(self, url, near=None):
        #every good capture of one address, as (moment, address as captured), nearest the moment first.
        #filtered to 200s and never collapsed: collapsing keeps the first row of each address, which for a
        #page whose link and capture differ by a slash is the 301 between them, and the 200s vanish with it
        answer = self.get(self.base + "/cdx/search/cdx", params={
            "url": url, "output": "json", "fl": "timestamp,original,statuscode", "filter": "statuscode:200"})
        if answer is None or answer.status_code != 200:
            return []
        try:
            rows = answer.json() if answer.content.strip() else []
        except ValueError:
            return []
        found, seen = [], set()
        for row in rows[1:]:
            if len(row) < 3 or row[2] != "200" or row[0] in seen:
                continue
            seen.add(row[0])
            found.append((row[0], row[1]))
        moment = stamp_time(near or self.stamp)
        return sorted(found, key=lambda one: abs((stamp_time(one[0]) - moment).total_seconds()))

    def listing(self, url, days):
        #every page of url's site captured within days either side of the moment, as {page_key: (moment,
        #address as captured)}, the capture nearest the moment for each: a few requests for the whole site,
        #where asking page by page costs a redirect for every page. pages only (text/html), in pages of rows
        #so no one answer is big enough to time out. None when the listing cannot be had - a listing of a
        #whole site is the request archive.org most often gives up on - and the run asks page by page instead
        moment = stamp_time(self.stamp)
        host = site_of(url)
        params = {"url": host + "/", "matchType": "prefix", "output": "json",
                  "fl": "timestamp,original,statuscode,mimetype",
                  "filter": ["statuscode:200", "mimetype:text/html"],
                  "from": (moment - timedelta(days=days)).strftime("%Y%m%d%H%M%S"),
                  "to": (moment + timedelta(days=days)).strftime("%Y%m%d%H%M%S"),
                  "limit": LISTED_ROWS, "showResumeKey": "true"}
        found = {}
        while True:
            #a gateway that gave up is the listing's answer, not something to wait out four times
            answer = self.get(self.base + "/cdx/search/cdx", params=params, busy=(429, 503))
            if answer is None or answer.status_code != 200:
                self.say("  the listing of {0}'s captures failed ({1}); asking page by page instead".format(
                    host, "HTTP {0}".format(answer.status_code) if answer is not None else "redirects"))
                return None
            try:
                rows = answer.json() if answer.content.strip() else []
            except ValueError:
                self.say("  the listing of {0}'s captures came back unreadable; asking page by page instead".format(
                    host))
                return None
            resume = None
            for at, row in enumerate(rows[1:], 1):
                if not row:
                    #an empty row, then the key to carry on from
                    nxt = rows[at + 1] if at + 1 < len(rows) else None
                    resume = nxt[0] if nxt else None
                    break
                if len(row) < 3 or row[2] != "200":
                    continue
                key = page_key(row[1])
                held = found.get(key)
                if held is None or abs((stamp_time(row[0]) - moment).total_seconds()) < \
                        abs((stamp_time(held[0]) - moment).total_seconds()):
                    found[key] = (row[0], row[1])
            if not resume:
                return found
            params["resumeKey"] = resume


def retry_after(answer):
    #seconds the answer asks to be left alone for, by a count or by a date; None when it does not say
    said = (answer.headers.get("Retry-After") or "").strip()
    if not said:
        return None
    if said.isdigit():
        return float(said)
    try:
        when = parsedate_to_datetime(said)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


#where the comic is on a page, and its links back. copied from the updater's shipped element paths, since a
#plugin's program cannot import the updater's own code, with one older ComicPress theme's pane added. an
#image path has to end on the <img> itself
IMAGE = [
    '//*[@id="comic"]//img',
    '//img[@id="cc-comic"]',
    '//img[@id="comic-image" or @id="comicimage" or @id="comic_image"]',
    '//*[contains(concat(" ", normalize-space(@class), " "), " comicpane ")]//img',
    '//*[contains(concat(" ", normalize-space(@class), " "), " comic ")]//img',
    '//img[@alt="Comic" or @alt="comic"]',
]
#the link to the page before, which the walk backwards follows. the comic themes' own classes come before
#rel="prev": on a WordPress site rel="prev" is as often the link to the previous blog post, which on a comic
#that writes news between strips is not the previous strip. the link text last of all, its arrows let go of
#first: "« Previous" and "‹ Back" both read as what they say
PREV = [
    '//a[contains(@class, "cc-prev")]',
    '//a[contains(@class, "comic-nav-previous")]',
    '//a[contains(@class, "navi-prev")]',
    '//a[@rel="prev"]',
    '//a[starts-with(translate(normalize-space(.), "PREVIOUS«‹<  ", "previous"), "prev")]',
    '//a[img[starts-with(translate(@alt, "PREVIOUS", "previous"), "prev")]]',
    '//a[translate(normalize-space(.), "BACK«‹<  ", "back") = "back"]',
    '//a[normalize-space(.) = "«" or normalize-space(.) = "‹" or normalize-space(.) = "<"]',
]
#the link to the page after, which only the walk forwards from the first page follows, to reach the pages
#behind a hole in the walk back. the themes' own first again, for the same reason as PREV's
NEXT = [
    '//a[contains(@class, "cc-next")]',
    '//a[contains(@class, "comic-nav-next")]',
    '//a[contains(@class, "navi-next")]',
    '//a[@rel="next"]',
    '//a[starts-with(translate(normalize-space(.), "NEXT»›>  ", "next"), "next")]',
    '//a[img[starts-with(translate(@alt, "NEXT", "next"), "next")]]',
    '//a[normalize-space(.) = "»" or normalize-space(.) = "›" or normalize-space(.) = ">"]',
]
FIRST = [
    '//*[@rel="first"]',
    '//*[@class="comic-nav-base comic-nav-first"]',
    '//*[@class="navi navi-first"]',
    '//*[@class="comic-nav-first"]',
    '//*[@title="First"]',
    '//*[@alt="First"]',
    '//a[contains(translate(text(),"FIRST","first"), "first")]',
    '//a[img[contains(translate(@src, "FIRST", "first"), "first")]]',
]


#the kinds the library's element_paths.json keeps that this plugin looks for. a "previous" link is this
#plugin's own - the updater only ever walks forwards - so it has no list there, only PREV
SHIPPED = {"image": IMAGE, "next": NEXT, "first": FIRST}


def merge_paths(shipped, saved):
    #the library's file laid over the shipped list, as the updater lays it (elements.merge_paths): the file
    #decides the order and which are turned off, and a shipped path it never mentions is still tried, after
    seen, ordered = set(), []
    for entry in saved or []:
        xpath = (entry or {}).get("xpath") if isinstance(entry, dict) else None
        if not xpath or xpath in seen:
            continue
        seen.add(xpath)
        if entry.get("enabled", True):
            ordered.append(xpath)
    return ordered + [xpath for xpath in shipped if xpath not in seen]


def library_paths(path):
    #{kind: xpaths} from the library's element_paths.json, so a path saved there for some site's pictures or
    #links works on its captures too; the shipped lists alone when there is no such file. a broken file is
    #said and passed over, as the updater does, rather than stopping the comic
    if not path or not os.path.exists(path):
        return dict(SHIPPED)
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            saved = json.load(f)
        return {kind: merge_paths(shipped, saved.get(kind)) for kind, shipped in SHIPPED.items()}
    except (OSError, ValueError, AttributeError, TypeError) as error:
        print("WARNING: ignoring {0}: {1}".format(path, error), file=sys.stderr, flush=True)
        return dict(SHIPPED)


class Page:
    #what a captured page shows of the comic: its pictures, in the order the page lists them, where its
    #links to the page before, the page after and the first page lead, None for a link it does not have,
    #and its title
    def __init__(self, images, prev, first, next=None, title=None):
        self.images = images
        self.prev = prev
        self.first = first
        self.next = next
        self.title = title


def resolve(base, href):
    #a link as the site wrote it, made a whole address. a capture's links are the site's own, but a page
    #saved from the Wayback and put back up can carry its addresses, which are unwrapped to the site's
    if not href or href.strip().lower().startswith(("javascript:", "mailto:", "data:", "#")):
        return None
    address = urldefrag(urljoin(base, href.strip()))[0]
    inner = split_capture(address) if site_of(address) == site_of(ARCHIVE) else None
    return inner[1] if inner else address


def matches(doc, xpath):
    try:
        return doc.xpath(xpath)
    except etree.XPathError as error:
        print("WARNING: the path {0} cannot be searched for ({1}), so it is passed over".format(xpath, error),
              file=sys.stderr, flush=True)
        return []


def images_on(doc, base, paths):
    #the pictures the first path to find any points at, as a reader sees them, each once
    for xpath in paths:
        found = []
        for one in matches(doc, xpath):
            if not isinstance(one, etree._Element):
                continue
            src = resolve(base, one.get("src") or (one.get("href") if one.tag == "a" else None))
            if src and src not in found:
                found.append(src)
        if found:
            return found
    return []


def link_on(doc, base, paths):
    #where the first link any path finds leads, passing over one that leaves the site - a friend's comic
    #in the sidebar whose name says "back" - and one that only leads back to this page
    for xpath in paths:
        for one in matches(doc, xpath):
            if not isinstance(one, etree._Element):
                continue
            link = next(iter(one.xpath("ancestor-or-self::a[@href][1]")), None)
            there = resolve(base, link.get("href")) if link is not None else None
            if there and same_site(there, base) and not same_page(there, base):
                return there
    return None


def parsed(capture):
    #the page's HTML read in the character set a browser would have read it in: the one its answer said,
    #then the one the page says itself, and for a page that says nothing - plenty of hand-built comic sites
    #never did - UTF-8 where the bytes are UTF-8, else Windows' Latin. read as Latin-1, as the parser would
    #on its own, the « of "« Back" is two letters, and the link back is not found
    body = capture.body
    tried = [capture.charset] if capture.charset else []
    if not tried and not re.search(rb"<meta[^>]+charset", body[:4096], re.I):
        try:
            body.decode("utf-8")
            tried.append("utf-8")
        except UnicodeDecodeError:
            tried.append("windows-1252")
    for charset in tried + [None]:
        try:
            parser = html.HTMLParser(encoding=charset) if charset else None
            return html.document_fromstring(body, parser=parser)
        except LookupError:
            continue
        except (etree.ParserError, ValueError):
            return None
    return None


def read_page(capture, image=None, prev=None, first=None, next=None):
    #the comic on a captured page, or None for a page with nothing of the comic on it - an error page, a
    #parked domain - which is a missing capture of this page, never the end of the comic. a page with its
    #links but no picture the paths know - a strip drawn some other way, a capture whose picture was cut -
    #is still a page of the comic, with no images: the walk goes on past it, and it becomes a stand-in.
    #each of image, prev, first and next is a list of paths that replaces the shipped one, for an odd site
    doc = parsed(capture)
    if doc is None:
        return None
    images = images_on(doc, capture.url, image or IMAGE)
    back, onward = link_on(doc, capture.url, prev or PREV), link_on(doc, capture.url, next or NEXT)
    if not (images or back or onward):
        return None
    title = " ".join((doc.findtext(".//title") or "").split()) or None
    return Page(images, back, link_on(doc, capture.url, first or FIRST), onward, title)
