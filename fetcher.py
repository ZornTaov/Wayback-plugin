#the fetch: the map's pages, oldest first, each picture from the capture its page was found in, written into
#staging for the updater to take in. a picture no capture holds becomes a stand-in, a shortcut to the page
#in the Wayback, so the comic's numbering keeps its place and a copy found later can replace it.
#
#where a run starts is never remembered, only found: each picture has a name of its own (its address's,
#made unique across the comic), and the first one the comic's folder does not hold is where this run
#begins. a run stopped at its deadline has its newest page thrown away by the updater, in case it was half
#written - remembered as done, that page would be lost for good; found missing, it is fetched again
import os
import re

import wayback
from wayback import variants

#other captures of one picture tried, past the one its page points at, before it is a stand-in
ALTERNATES = 6
SIGNATURES = ((b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"BM", "bmp"))
KINDS = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/gif": "gif", "image/webp": "webp",
         "image/bmp": "bmp", "image/svg+xml": "svg", "image/avif": "avif"}
PICTURE = re.compile(r"\.(png|jpe?g|gif|webp|bmp|svg|avif)$", re.I)
#the updater's own prefix on a page it has taken in, which it numbers from the comic's last
NUMBERED = re.compile(r"^\d{3,}_")


def safe_name(name):
    #a name every filesystem the library might sit on takes, as the updater makes them
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").rstrip(" .")


def last_part(url):
    path = (url or "").split("#")[0].split("?")[0].rstrip("/")
    return safe_name(path[path.rfind("/") + 1:])


def stem_of(name):
    #a page's name with no number in front and no ending: the picture and its stand-in are one page
    return os.path.splitext(NUMBERED.sub("", name))[0].lower()


def files_of(the_map):
    #every file the comic is made of, in reading order: each picture of each page, or one stand-in for a page
    #with none. named by the picture's address, as the updater names a scraped page; a name used twice in the
    #comic - a site that called every strip comic.jpg - is told apart by the page's place in it
    entries = []
    for place, row in enumerate(the_map.pages(), 1):
        if row["images"]:
            for part, src in enumerate(row["images"], 1):
                entries.append({"place": place, "part": part, "parts": len(row["images"]), "src": src,
                                "name": last_part(src) or "page", "row": row})
        else:
            entries.append({"place": place, "part": 1, "parts": 1, "src": None,
                            "name": (last_part(row["url"]) or "page") + ".url", "row": row})
    seen = {}
    for entry in entries:
        seen[stem_of(entry["name"])] = seen.get(stem_of(entry["name"]), 0) + 1
    for entry in entries:
        if seen[stem_of(entry["name"])] > 1:
            stem, ending = os.path.splitext(entry["name"])
            entry["name"] = "{0}-{1}{2}{3}".format(stem, entry["place"], "-{0}".format(entry["part"])
                                                    if entry["parts"] > 1 else "", ending)
        entry["stem"] = stem_of(entry["name"])
    return entries


def named(entry, body, kind):
    #the picture's name, with the ending its bytes say when its address gave none - a site serving every
    #strip from /strip.php?id=12 - since the updater knows a page by its ending. the bytes are never changed
    if PICTURE.search(entry["name"]):
        return entry["name"]
    ending = KINDS.get(kind) or next((what for head, what in SIGNATURES if body.startswith(head)), None)
    if ending is None and body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        ending = "webp"
    return "{0}.{1}".format(entry["name"], ending or "jpg")


def stand_in(entry, stamp):
    #the shortcut format every desktop opens, at the page as the Wayback holds it, and the updater's own
    #section saying which page of the comic it stands for and what that was called
    row = entry["row"]
    lines = ["[InternetShortcut]", "URL={0}/web/{1}/{2}".format(wayback.ARCHIVE, row["stamp"] or stamp, row["url"]),
             "", "[ZornCoMix]", "Page={0}".format(row["url"])]
    if row.get("title"):
        lines.append("Title={0}".format(" ".join(row["title"].split())))
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


class Fetcher:
    def __init__(self, machine, the_map, staging, comic, say=print):
        self.machine = machine
        self.map = the_map
        self.staging = staging
        self.comic = comic
        self.say = say

    def held(self):
        #the pages the comic's folder holds, by name, numbers and endings put aside
        try:
            names = os.listdir(self.comic)
        except FileNotFoundError:
            return set()
        return {stem_of(name) for name in names if os.path.isfile(os.path.join(self.comic, name))}

    def todo(self):
        #what this run fetches: from the first file the comic does not hold to the end. one held after that
        #is passed over, and said: a file taken in now would be numbered after it, out of order
        entries = files_of(self.map)
        held = self.held()
        start = next((at for at, entry in enumerate(entries) if entry["stem"] not in held), None)
        if start is None:
            return entries, []
        later = [entry for entry in entries[start + 1:] if entry["stem"] in held]
        if later:
            self.say("WARNING: the comic holds {0} but not {1} before it, so {1} is taken in after it, out of "
                     "order. Move it into place once it is in (pagefix pin).".format(
                         later[0]["name"], entries[start]["name"]))
        return entries, [entry for entry in entries[start:] if entry["stem"] not in held]

    def picture(self, entry):
        #(bytes, kind) of the picture from its page's capture, or the nearest other capture of it that is a
        #picture, or None
        stamp = entry["row"]["stamp"]
        got = self.machine.image(entry["src"], stamp)
        if got:
            return got[0], got[2]
        others = []
        for address in variants(entry["src"]):
            for found in self.machine.captures(address, near=stamp):
                if all(found[0] != one[0] for one in others):
                    others.append(found)
        moment = wayback.stamp_time(stamp or self.machine.stamp)
        others.sort(key=lambda one: abs((wayback.stamp_time(one[0]) - moment).total_seconds()))
        for found_stamp, original in others[:ALTERNATES]:
            got = self.machine.image(original, found_stamp)
            if got:
                return got[0], got[2]
        return None

    def write(self, order, name, body):
        #written aside and moved into place, so the updater never takes in half a file. order keeps staging
        #in reading order; the updater puts its own number in its place
        final = os.path.join(self.staging, "{0:05d}_{1}".format(order, name))
        writing = final + ".writing"
        with open(writing, "wb") as f:
            f.write(body)
        os.replace(writing, final)

    def run(self):
        #fetches everything the comic lacks; the number of files written
        entries, todo = self.todo()
        if not todo:
            self.say("The comic holds every page of the map: nothing to fetch.")
            return 0
        self.say("Fetching {0} of the comic's {1} file(s), from {2} ...".format(len(todo), len(entries),
                                                                                todo[0]["row"]["url"]))
        order = {id(entry): at for at, entry in enumerate(entries, 1)}
        os.makedirs(self.staging, exist_ok=True)
        for entry in todo:
            got = self.picture(entry) if entry["src"] else None
            if got:
                name = named(entry, *got)
                self.write(order[id(entry)], name, got[0])
                self.say("  {0}".format(name))
                continue
            name = os.path.splitext(entry["name"])[0] + ".url"
            self.write(order[id(entry)], name, stand_in(entry, self.machine.stamp))
            self.say("  {0}: {1}, so a stand-in".format(name, "no capture holds its picture" if entry["src"]
                                                         else "its page shows no picture"))
        return len(todo)
