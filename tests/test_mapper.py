#the map: the walk back from the newest page, other captures tried for a page that lacks something, the walk
#forwards from the first page across a hole, and the map kept between runs
import json

import run
from mapper import Map, Mapper, report

NOW = "20160812000000"


def url(n):
    return "http://example.com/comic/{0}/".format(n)


def strip(n, last=12, prev=True, next=True, image=True):
    #a strip of a comic of last pages, each with its own picture and the links a ComicPress theme draws
    return """<html><head><title>MyComic - Strip {0}</title></head><body>
      {1}
      <a class="navi navi-first" href="/comic/1/">First</a>
      {2}{3}
    </body></html>""".format(
        n, '<div id="comic"><img src="/files/{0}.png"></div>'.format(n) if image else "",
        '<a class="navi navi-prev" href="/comic/{0}/">Prev</a>'.format(n - 1) if prev and n > 1 else "",
        '<a class="navi navi-next" href="/comic/{0}/">Next</a>'.format(n + 1) if next and n < last else "")


def whole_comic(archive, last=12, skip=()):
    for n in range(1, last + 1):
        if n not in skip:
            #captured without the slash its links have, as the Wayback stores such pages
            archive.capture(url(n).rstrip("/"), NOW, strip(n, last))


def mapped(the_map):
    return [row["url"] for row in the_map.pages()]


def make(tmp_path, machine, said, start=12, **paths):
    the_map = Map(str(tmp_path / ".wayback-map.json"), url(start), NOW)
    return the_map, Mapper(machine(), the_map, paths, say=said.append)


def test_a_comic_captured_whole_is_walked_back_to_its_first_page(archive, machine, said, tmp_path):
    whole_comic(archive)
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run() == "done"
    assert mapped(the_map) == [url(n) for n in range(1, 13)]
    assert not any(row["missing"] for row in the_map.pages())
    assert the_map.pages()[0]["images"] == ["http://example.com/files/1.png"]
    assert the_map.pages()[0]["title"] == "MyComic - Strip 1"
    #nothing forwards, and no listings: a request a page
    assert len(archive.asked) == 12


def test_the_holes_of_a_real_comic_are_crossed(archive, machine, said, tmp_path):
    whole_comic(archive, skip=(6, 7, 9))
    #page 7 was never captured: the walk back stops there, and the walk forwards from page 1 crosses it
    #page 9's nearest capture is a redirect to the home page; an older one is the page
    archive.capture(url(9), NOW, status=301, location="http://example.com/")
    archive.capture("http://example.com/", NOW, strip(12))
    archive.capture(url(9), "20150101000000", strip(9))
    #page 6's nearest capture was taken while it was the newest, with no next link; a later one has it
    archive.capture(url(6), NOW, strip(6, next=False))
    archive.capture(url(6), "20161001000000", strip(6))
    archive.busy(429, {"Retry-After": "2"}, when=lambda path: "/comic/10" in path)
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run() == "done"
    assert mapped(the_map) == [url(n) for n in range(1, 13)]
    assert [row["url"] for row in the_map.pages() if row["missing"]] == [url(7)]
    rows = {row["url"]: row for row in the_map.pages()}
    assert rows[url(9)]["stamp"] == "20150101000000"
    assert rows[url(6)]["stamp"] == "20161001000000" and rows[url(6)]["next"] == url(7)
    assert rows[url(7)]["stamp"] is None
    assert "1 page(s) have no capture with their picture" in report(the_map)


def test_a_hole_nothing_crosses_is_reported_between_its_two_sides(archive, machine, said, tmp_path):
    whole_comic(archive, skip=(3, 7))
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run() == "gap"
    assert the_map.gap() == (url(3), url(7))
    assert mapped(the_map) == [url(1), url(2), url(3)] + [url(n) for n in range(7, 13)]
    assert "Between {0} and {1} an unknown number of pages are missing".format(url(3), url(7)) in report(the_map)


def test_a_page_whose_picture_is_lost_is_a_stand_in_and_the_walk_goes_on(archive, machine, said, tmp_path):
    whole_comic(archive, skip=(4,))
    archive.capture(url(4), NOW, strip(4, image=False))
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run() == "done"
    rows = {row["url"]: row for row in the_map.pages()}
    assert rows[url(4)]["missing"] and rows[url(4)]["stamp"] == NOW
    assert len(the_map.pages()) == 12


def test_links_that_lead_round_stop_the_map(archive, machine, said, tmp_path):
    whole_comic(archive, skip=(5,))
    archive.capture(url(5), NOW, strip(5).replace("/comic/4/", "/comic/9/"))
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run() == "loop"
    assert the_map.data["loop"] == {"from": url(5), "to": url(9)}
    assert "a page the map already has" in report(the_map)


def test_a_map_stopped_part_way_carries_on_where_it_was(archive, machine, said, tmp_path):
    whole_comic(archive, skip=(7,))
    the_map, mapper = make(tmp_path, machine, said)
    assert mapper.run(steps=8) is None
    #a new run: the map read back from its file
    again = Map.load(the_map.path, url(12), NOW)
    assert len(again.back) == 6 and again.data["phase"] == "front"
    asked = len(archive.asked)
    assert Mapper(machine(), again, say=said.append).run() == "done"
    assert mapped(again) == [url(n) for n in range(1, 13)]
    #no page asked for twice
    assert not any("/comic/12" in path or "/comic/8" in path for path in archive.asked[asked:])


def test_a_map_of_another_address_is_kept_aside(tmp_path, said):
    path = str(tmp_path / ".wayback-map.json")
    Map(path, url(12), NOW).save()
    fresh = Map.load(path, url(11), NOW, say=said.append)
    assert fresh.back == [] and fresh.url == url(11)
    assert json.load(open(path + ".old"))["url"] == url(12)


def test_the_program_maps_and_reports(archive, tmp_path, capsys):
    whole_comic(archive, last=3)
    code = run.main(["{0}/web/{1}/{2}".format(archive.base, NOW, url(3)), "--map", str(tmp_path / "map.json"),
                     "--map-only", "--wait", "0", "--archive", archive.base])
    assert code == 0
    assert "The map is complete: 3 page(s)" in capsys.readouterr().out


def test_the_program_with_a_listing_maps_without_redirects(archive, tmp_path, capsys):
    #captured a few days before the moment, so every page asked for at the moment would be a redirect
    for n in range(1, 4):
        archive.capture(url(n).rstrip("/"), "20160809000000", strip(n, 3))
    code = run.main(["{0}/web/{1}/{2}".format(archive.base, NOW, url(3)), "--map", str(tmp_path / "map.json"),
                     "--map-only", "--wait", "0", "--archive", archive.base, "--cdx"])
    assert code == 0
    out = capsys.readouterr().out
    assert "3 page(s) listed" in out and "The map is complete: 3 page(s)" in out
    #one listing, then each page once at its own capture
    assert "4 request(s) to archive.org" in out
    assert json.load(open(str(tmp_path / "map.json.cdx")))["days"] == 7


def test_a_kept_listing_is_used_again(archive, machine, tmp_path):
    whole_comic(archive, last=3)
    path = str(tmp_path / "map.json.cdx")
    first = run.listed(machine(), path, url(3), NOW, 7)
    again = run.listed(machine(), path, url(3), NOW, 7)
    assert first == again and len(first) == 3
    assert archive.listed == 1
    #another number of days is another listing
    run.listed(machine(), path, url(3), NOW, 30)
    assert archive.listed == 2


def test_the_program_wants_a_wayback_address(capsys):
    assert run.main([url(3), "--map", "x.json", "--map-only"]) == 1
    assert "is not a Wayback address" in capsys.readouterr().out
