#the map of a comic as the Wayback holds it: every page from the first to the newest, each with the capture
#that showed it and the pictures that capture points at, found by walking back from the newest page one link
#at a time. pages only, no pictures: a request a page, so the whole map - and its holes - is there to look at
#before a single picture is fetched.
#
#the walk goes backwards because going forwards stalls: a page captured while it was the newest has no
#link to the next one, though the same page a week later did. every capture of every page but the first
#has its link back. a page the Wayback never captured has no link back to follow, so a hole there is
#crossed from the other side: forwards from the first page - where every page did have a page after it -
#until the walk reaches a page the walk back already found.
import json
import os
import re
from collections import Counter

import wayback
from wayback import page_key, read_page, same_page, variants

VERSION = 1
#other captures of one page tried, past the nearest, before it is called missing: each is a request
ALTERNATES = 6
DATED = re.compile(r"/((?:19|20)\d\d)/")


def row_of(url, capture, page):
    #one page of the map. missing is a page the map has no picture for: it becomes a stand-in
    row = {"url": url, "stamp": capture.stamp if capture else None,
           "images": list(page.images) if page else [], "prev": page.prev if page else None,
           "next": page.next if page else None, "first": page.first if page else None,
           "title": page.title if page else None}
    row["missing"] = not row["images"]
    return row


class Map:
    #the map as a file beside the comic, written aside and moved into place after every page, so a run
    #stopped at any moment leaves the map as it was after the last page it finished. back runs newest
    #first, from the page the comic was added with; front oldest first, from the first page. end is None
    #while it is being made, then "done", "gap" for a hole nothing crossed, or "loop" for links that lead
    #round in a circle
    def __init__(self, path, url, stamp, data=None):
        self.path = path
        self.data = data or {"version": VERSION, "url": url, "stamp": stamp, "phase": "back",
                             "back": [], "front": [], "end": None, "loop": None}

    @classmethod
    def load(cls, path, url, stamp, say=print):
        #the map made so far, or a new one. a map of another address or moment is kept aside, never thrown
        #away: hours of walking would be lost to a typo in the comic's settings
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return cls(path, url, stamp)
        if data.get("url") == url and data.get("stamp") == stamp and data.get("version") == VERSION:
            return cls(path, url, stamp, data)
        os.replace(path, path + ".old")
        say("The map in {0} was of {1} at {2}, so it is kept as {0}.old and a new one begun.".format(
            path, data.get("url"), data.get("stamp")))
        return cls(path, url, stamp)

    def save(self):
        writing = self.path + ".writing"
        with open(writing, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(writing, self.path)

    @property
    def back(self):
        return self.data["back"]

    @property
    def front(self):
        return self.data["front"]

    @property
    def url(self):
        return self.data["url"]

    @property
    def end(self):
        return self.data["end"]

    def held(self, rows=None):
        return {page_key(row["url"]) for row in (self.back + self.front if rows is None else rows)}

    def first_link(self):
        #where the pages say the first page is: the link most of them agree on
        said = Counter(page_key(row["first"]) for row in self.back + self.front if row.get("first"))
        if not said:
            return None
        key = said.most_common(1)[0][0]
        return next(row["first"] for row in self.back + self.front if row.get("first") and
                    page_key(row["first"]) == key)

    def pages(self):
        #every page, first to newest. a map that ended in a gap has it between the last of front and the
        #last of back, where gap() says
        return list(self.front) + list(reversed(self.back))

    def gap(self):
        #(the page before the hole or None for the comic's start, the page after it) for a map that ended in
        #one, else None
        if self.end != "gap":
            return None
        return (self.front[-1]["url"] if self.front else None), self.back[-1]["url"]


class Mapper:
    def __init__(self, machine, the_map, paths=None, say=print):
        self.machine = machine
        self.map = the_map
        self.paths = paths or {}
        self.say = say

    def run(self, steps=None):
        #walks until the map is finished, or for at most steps pages. saved after every one
        while self.map.end is None:
            if steps is not None:
                if steps <= 0:
                    return None
                steps -= 1
            if self.map.data["phase"] == "back":
                self.step_back()
            else:
                self.step_front()
            self.map.save()
        return self.map.end

    def read(self, capture):
        return read_page(capture, **self.paths) if capture else None

    def visit(self, url, wants):
        #the page at url from the best capture of it: the one nearest the moment, unless that one lacks the
        #picture or the link the walk needs (wants: "prev" or "next"), when other captures of the page -
        #under every way its address may have been written - are tried, nearest first. a page captured
        #while it was the newest has no next link; one captured mid-redesign may have no picture. the best
        #found is kept: one with its picture over one without, one with the link over one without
        tried, best = set(), (None, None)
        first = self.map.first_link()

        def enough(page):
            #the picture and the link wanted. no link back is all a first page has, so a page with none is
            #enough when it is the one the pages call first - or when none has said, and the end of the walk
            #back decides (reached_start)
            if not (page and page.images):
                return False
            if getattr(page, wants):
                return True
            return wants == "prev" and (first is None or same_page(first, url))

        def better(capture, page):
            def score(page):
                return (bool(page and page.images), bool(page and getattr(page, wants)))
            return score(page) > score(best[1]) or best[0] is None and capture is not None

        capture = self.machine.page(url)
        page = self.read(capture)
        if capture:
            tried.add(capture.stamp)
            best = (capture, page)
        if enough(page):
            return row_of(url, capture, page)
        others = []
        for address in variants(url):
            for stamp, original in self.machine.captures(address):
                if stamp not in tried and all(stamp != one[0] for one in others):
                    others.append((stamp, original))
        moment = wayback.stamp_time(self.machine.stamp)
        others.sort(key=lambda one: abs((wayback.stamp_time(one[0]) - moment).total_seconds()))
        for stamp, original in others[:ALTERNATES]:
            capture = self.machine.page(original, stamp)
            if capture is None:
                continue
            capture.url = url
            page = self.read(capture)
            if better(capture, page):
                best = (capture, page)
            if enough(page):
                break
        return row_of(url, *best)

    def note(self, way, row):
        if row["missing"]:
            how = "no capture with its picture" if row["stamp"] else "never captured"
        else:
            how = "{0} picture(s), captured {1}".format(len(row["images"]), row["stamp"])
        self.say("  {0} {1}: {2}".format(way, row["url"], how))

    def step_back(self):
        the_map = self.map
        rows = the_map.back
        if not rows:
            url = the_map.url
        else:
            url = rows[-1]["prev"]
            if url is None:
                return self.reached_start()
            if page_key(url) in the_map.held():
                the_map.data["end"] = "loop"
                the_map.data["loop"] = {"from": rows[-1]["url"], "to": url}
                return None
        row = self.visit(url, "prev")
        if rows and row["images"] and row["images"] == rows[-1]["images"]:
            #the page before showing the very picture of the page after: a capture of something else, or
            #links leading round, and either way not a page of its own
            the_map.data["end"] = "loop"
            the_map.data["loop"] = {"from": rows[-1]["url"], "to": url}
            return None
        rows.append(row)
        self.note("back", row)
        return None

    def reached_start(self):
        #the walk back has come to a page with no link back: the first page, if it is the one the pages
        #call first; else a hole in the walk, crossed by walking forwards from the first page
        the_map = self.map
        last = the_map.back[-1]
        first = the_map.first_link()
        if not last["missing"] and (first is None or same_page(first, last["url"])):
            the_map.data["end"] = "done"
        elif first is not None and page_key(first) not in the_map.held():
            self.say("The walk back stopped at {0}, which has no link back; walking forwards from the first "
                     "page, {1}, to meet it.".format(last["url"], first))
            the_map.data["phase"] = "front"
        else:
            the_map.data["end"] = "gap"

    def step_front(self):
        the_map = self.map
        rows = the_map.front
        url = rows[-1]["next"] if rows else the_map.first_link()
        if url is None:
            the_map.data["end"] = "gap"
            return None
        if page_key(url) in the_map.held(the_map.back):
            the_map.data["end"] = "done"
            return None
        if page_key(url) in the_map.held(rows):
            the_map.data["end"] = "loop"
            the_map.data["loop"] = {"from": rows[-1]["url"], "to": url}
            return None
        row = self.visit(url, "next")
        rows.append(row)
        self.note("front", row)
        return None


def report(the_map):
    #what the map holds, for a person to judge before anything is fetched
    pages = the_map.pages()
    lines = []
    if not pages:
        return "The map is empty: the address the comic was added with has no capture of its own."
    state = {None: "is still being made", "done": "is complete", "gap": "is complete but for a gap",
             "loop": "stopped where the links lead round in a circle"}[the_map.end]
    lines.append("The map {0}: {1} page(s), from {2} to {3}.".format(state, len(pages), pages[0]["url"],
                                                                      pages[-1]["url"]))
    missing = [row for row in pages if row["missing"]]
    if missing:
        lines.append("{0} page(s) have no capture with their picture, and will be stand-ins:".format(len(missing)))
        lines.extend("  {0}{1}".format(row["url"], "" if row["stamp"] else " (never captured)")
                     for row in missing)
    gap = the_map.gap()
    if gap:
        lines.append("Between {0} and {1} an unknown number of pages are missing: nothing links across "
                     "the hole.".format(gap[0] or "the comic's start", gap[1]))
    if the_map.end == "loop":
        lines.append("The link from {0} leads to {1}, a page the map already has.".format(
            the_map.data["loop"]["from"], the_map.data["loop"]["to"]))
    years = Counter(found.group(1) for found in (DATED.search(row["url"]) for row in pages) if found)
    if years:
        lines.append("Pages by the year in their address: " + ", ".join(
            "{0}: {1}".format(year, years[year]) for year in sorted(years)))
    return "\n".join(lines)
