#the fetch: the map's pictures oldest first into staging, a stand-in where no capture holds one, and a run
#stopped part way carried on with no gap and no page twice - checked by taking staging in the way the
#updater does, newest file dropped when a run was cut short
import json
import os
import re

import pytest

import fetcher
import plugin
import run
from comic import NOW, png, picture, strip, url, whole_comic
from fetcher import Fetcher, files_of
from mapper import Map, Mapper


def mapped(archive, machine, tmp_path, start=12):
    the_map = Map(str(tmp_path / "map.json"), url(start), NOW)
    Mapper(machine(), the_map, say=lambda line: None).run()
    return the_map


def folders(tmp_path):
    comic = tmp_path / "MyComic"
    staging = comic / ".plugin-staging"
    staging.mkdir(parents=True)
    return str(staging), str(comic)


def take_in(staging, comic, cut_short=False):
    #what the updater does with staging: its files in order, the newest left out when the run was cut
    #short, each numbered on from the comic's last with the program's own number put aside
    files = sorted((name for name in os.listdir(staging) if not name.endswith(".writing")),
                   key=lambda name: [int(bit) if bit.isdigit() else bit for bit in re.split(r"(\d+)", name)])
    if cut_short and files:
        files.pop()
    held = [int(name[:4]) for name in os.listdir(comic) if re.match(r"^\d{4}_", name)]
    number = max(held) + 1 if held else 1
    for name in files:
        os.replace(os.path.join(staging, name), os.path.join(comic, "{0:04d}_{1}".format(
            number, re.sub(r"^\d{1,6}_", "", name))))
        number += 1
    for name in os.listdir(staging):
        os.remove(os.path.join(staging, name))


def pages_of(comic):
    return sorted(name for name in os.listdir(comic) if os.path.isfile(os.path.join(comic, name)))


def test_every_page_in_order_with_stand_ins_where_no_capture_holds_one(archive, machine, tmp_path):
    whole_comic(archive, skip=(7,))
    archive.capture(url(7).rstrip("/"), NOW, strip(7, image=False))
    for n in range(1, 13):
        if n != 4:
            archive.capture(picture(n), NOW, png(n), kind="image/png")
    the_map = mapped(archive, machine, tmp_path)
    staging, comic = folders(tmp_path)
    assert Fetcher(machine(), the_map, staging, comic, say=lambda line: None).run() == 12
    names = sorted(os.listdir(staging))
    assert names == ["{0:05d}_{1}".format(n, "{0}.url".format(n) if n in (4, 7) else "{0}.png".format(n))
                     for n in range(1, 13)]
    with open(os.path.join(staging, "00001_1.png"), "rb") as f:
        assert f.read() == png(1)
    with open(os.path.join(staging, "00004_4.url"), "rb") as f:
        note = f.read().decode()
    assert note.startswith("[InternetShortcut]\r\nURL=https://web.archive.org/web/{0}/{1}\r\n".format(NOW, url(4)))
    assert "Page={0}".format(url(4)) in note and "Title=MyComic - Strip 4" in note


def test_a_picture_comes_from_another_capture_when_its_own_is_no_picture(archive, machine, tmp_path):
    whole_comic(archive, last=3, pictures=True)
    archive.held.pop("example.com/files/2.png")
    archive.capture(picture(2), NOW, "<html>parked</html>")
    archive.capture(picture(2), "20100101000000", png(2), kind="image/png")
    the_map = mapped(archive, machine, tmp_path, start=3)
    staging, comic = folders(tmp_path)
    Fetcher(machine(), the_map, staging, comic, say=lambda line: None).run()
    with open(os.path.join(staging, "00002_2.png"), "rb") as f:
        assert f.read() == png(2)


def test_a_run_starts_at_the_first_page_the_comic_lacks(archive, machine, tmp_path):
    whole_comic(archive, pictures=True)
    the_map = mapped(archive, machine, tmp_path)
    staging, comic = folders(tmp_path)
    for n in range(1, 6):
        with open(os.path.join(comic, "{0:04d}_{0}.png".format(n)), "wb") as f:
            f.write(png(n))
    asked = len(archive.asked)
    assert Fetcher(machine(), the_map, staging, comic, say=lambda line: None).run() == 7
    assert sorted(os.listdir(staging))[0] == "00006_6.png"
    assert not any("/files/5.png" in path for path in archive.asked[asked:])


def test_a_run_stopped_part_way_carries_on_with_no_gap_and_nothing_twice(archive, machine, tmp_path, monkeypatch):
    whole_comic(archive, pictures=True)
    the_map = mapped(archive, machine, tmp_path)
    staging, comic = folders(tmp_path)
    stopping = machine()
    real, calls = stopping.image, []

    def image(*args, **kwargs):
        calls.append(args)
        if len(calls) == 6:
            raise KeyboardInterrupt
        return real(*args, **kwargs)
    stopping.image = image
    with pytest.raises(KeyboardInterrupt):
        Fetcher(stopping, the_map, staging, comic, say=lambda line: None).run()
    #five whole pages in staging; the updater, told the run was cut short, leaves out the newest
    take_in(staging, comic, cut_short=True)
    assert pages_of(comic) == ["{0:04d}_{0}.png".format(n) for n in range(1, 5)]
    Fetcher(machine(), the_map, staging, comic, say=lambda line: None).run()
    take_in(staging, comic)
    assert pages_of(comic) == ["{0:04d}_{0}.png".format(n) for n in range(1, 13)]
    for n in range(1, 13):
        with open(os.path.join(comic, "{0:04d}_{0}.png".format(n)), "rb") as f:
            assert f.read() == png(n)


def rows(*srcs):
    return [{"url": url(n), "stamp": NOW, "images": [src] if src else [], "prev": None, "next": None,
             "first": None, "title": None, "missing": not src} for n, src in enumerate(srcs, 1)]


def test_a_name_the_site_used_twice_is_told_apart_by_its_page(tmp_path):
    the_map = Map(str(tmp_path / "map.json"), url(3), NOW)
    the_map.data["back"] = list(reversed(rows("http://example.com/2005/comic.jpg", "http://example.com/a.png",
                                              "http://example.com/2006/comic.jpg")))
    assert [entry["name"] for entry in files_of(the_map)] == ["comic-1.jpg", "a.png", "comic-3.jpg"]


def test_a_picture_whose_address_has_no_ending_is_named_by_what_was_served():
    entry = {"name": "view"}
    assert fetcher.named(entry, b"GIF89a...", "image/gif") == "view.gif"
    assert fetcher.named(entry, b"\xff\xd8\xff\xe0...", "") == "view.jpg"
    assert fetcher.named({"name": "a.png"}, b"anything", "image/jpeg") == "a.png"


def wayback_address(archive, n):
    return "{0}/web/{1}/{2}".format(archive.base, NOW, url(n))


def test_the_program_maps_then_fetches_and_the_comic_is_then_complete(archive, tmp_path):
    whole_comic(archive, last=3, pictures=True)
    staging, comic = folders(tmp_path)
    command = plugin.build_command({"url": wayback_address(archive, 3), "plugin": {"wait": 0, "cdx": 0}},
                                   {}, staging)
    assert command[2:] == [wayback_address(archive, 3), "--output", staging]
    assert run.main(command[2:] + ["--wait", "0", "--archive", archive.base]) == 0
    assert sorted(os.listdir(staging)) == ["00001_1.png", "00002_2.png", "00003_3.png"]
    with open(os.path.join(comic, ".wayback", "map.json"), encoding="utf-8") as f:
        assert json.load(f)["fetched"] is True
    assert plugin.ended({}, {}, {"pages": []}) is True


def test_the_plugin_hands_its_settings_to_the_program(tmp_path):
    command = plugin.build_command({"url": "https://web.archive.org/web/2016/http://example.com/", "plugin": {
        "wait": 8, "cdx": 7, "accept_gaps": True, "prev_xpath": ' //a[@id="back"] ', "image_xpath": ""}},
        {}, str(tmp_path / ".plugin-staging"))
    assert command[3:] == ["--output", str(tmp_path / ".plugin-staging"), "--wait", "8", "--cdx", "7",
                           "--accept-gaps", "--prev-xpath", '//a[@id="back"]']


def test_the_library_s_element_paths_reach_the_program(archive, tmp_path, monkeypatch):
    #a site whose strip no shipped path knows, which the library's file has a path for
    path = tmp_path / "element_paths.json"
    path.write_text(json.dumps({"image": [{"xpath": '//img[@class="strip"]'}]}), encoding="utf-8")
    monkeypatch.setattr(plugin, "library_elements", lambda: str(path))
    for n in range(1, 3):
        archive.capture(url(n).rstrip("/"), NOW, strip(n, 2).replace('<div id="comic"><img', '<div><img class="strip"'))
        archive.capture(picture(n), NOW, png(n), kind="image/png")
    staging, comic = folders(tmp_path)
    command = plugin.build_command({"url": wayback_address(archive, 2), "plugin": {}}, {}, staging)
    assert command[-2:] == ["--elements", str(path)]
    assert run.main(command[2:] + ["--wait", "0", "--archive", archive.base]) == 0
    assert sorted(os.listdir(staging)) == ["00001_1.png", "00002_2.png"]


def test_a_map_with_a_hole_is_fetched_only_once_accepted(archive, tmp_path, capsys):
    whole_comic(archive, skip=(3, 7), pictures=True)
    staging, comic = folders(tmp_path)
    args = [wayback_address(archive, 12), "--output", staging, "--wait", "0", "--archive", archive.base]
    assert run.main(args) == 2
    assert "Nothing is fetched until the map is settled" in capsys.readouterr().out
    assert os.listdir(staging) == []
    assert run.main(args + ["--accept-gaps"]) == 0
    #pages 3 and 7 were never captured: their stand-ins keep their places either side of the hole
    assert [re.sub(r"^\d+_", "", name) for name in sorted(os.listdir(staging))] == \
        ["1.png", "2.png", "3.url", "7.url"] + ["{0}.png".format(n) for n in range(8, 13)]
