#the fetch layer: addresses, the guards on every capture, backing off, and the comic found on a page
import json

import pytest
import requests

import wayback
from wayback import Capture, Wayback, page_key, read_page, split_capture, variants

STRIP = "http://example.com/2014/03/04/03042014/"


def strip_page(image="/files//comics/2014-03-04.jpg", prev="/2014/02/25/02252014/", extra=""):
    #a strip as a ComicPress site draws one
    return """<html><head><link rel="prev" href="/2014/03/01/some-news/"></head><body>
      <div id="comic-wrap"><div class="comicpane"><img src="{0}" alt="The strip"></div></div>
      <div class="nav"><a class="navi navi-first" href="/2005/08/23/08232005/">First</a>
      <a class="navi navi-prev" href="{1}">Prev</a></div>{2}
      <div class="post"><a rel="prev" href="/2014/03/01/some-news/">« Some news</a></div>
    </body></html>""".format(image, prev, extra)


# addresses

def test_a_wayback_address_splits_into_its_moment_and_the_page():
    assert split_capture("https://web.archive.org/web/20160812010203id_/http://example.com/a/?p=4") == \
        ("20160812010203", "http://example.com/a/?p=4")
    assert split_capture("https://web.archive.org/web/2016/http://example.com/") == ("2016", "http://example.com/")
    #a slash something folded along the way
    assert split_capture("https://web.archive.org/web/20160812im_/http:/example.com/x.jpg")[1] == \
        "http://example.com/x.jpg"
    assert split_capture("http://example.com/web/") is None


def test_one_page_under_the_ways_its_captures_write_it():
    assert page_key("http://example.com/2014/03/04/03042014/") == page_key("https://www.example.com:80/2014/03/04/03042014")
    assert page_key("http://example.com/files//comics/a.jpg") == page_key("http://example.com/files/comics/a.jpg")
    assert page_key("http://example.com/a/#comments") == page_key("http://example.com/a")
    assert page_key("http://example.com/?p=4") != page_key("http://example.com/?p=5")
    assert page_key("http://example.com/a/") != page_key("http://example.org/a/")


def test_the_variants_of_an_address_start_with_itself():
    found = variants("http://example.com/a/")
    assert found[0] == "http://example.com/a/"
    assert set(found) == {"http://example.com/a/", "http://example.com/a", "http://www.example.com/a/",
                          "http://www.example.com/a"}


# captures

def test_a_page_comes_from_the_capture_nearest_the_moment(archive, machine):
    archive.capture("http://example.com:80/2014/03/04/03042014", "20120101000000", "old")
    archive.capture("http://example.com/2014/03/04/03042014", "20160812120000", "near")
    got = machine("20160807135807").page(STRIP)
    assert got.body == b"near" and got.stamp == "20160812120000" and got.url == STRIP


def test_a_capture_that_redirected_elsewhere_is_no_capture_of_the_page(archive, machine, said):
    archive.capture(STRIP, "20160812000000", status=301, location="http://example.com/")
    archive.capture("http://example.com/", "20160812000000", "the home page")
    assert machine().page(STRIP) is None
    assert any("no capture of this page" in line for line in said)


def test_a_page_never_captured_is_none(archive, machine):
    assert machine().page(STRIP) is None


def test_a_picture_comes_back_byte_for_byte(archive, machine):
    body = bytes(range(256)) * 4
    archive.capture("http://example.com/files/comics/2014-03-04.jpg", "20160917000000", body, kind="image/jpeg")
    assert machine().image("http://example.com/files//comics/2014-03-04.jpg") == (body, "20160917000000", "image/jpeg")


def test_a_picture_address_that_serves_a_web_page_is_no_picture(archive, machine):
    archive.capture("http://example.com/a.jpg", "20160812000000", "<html>parked</html>")
    assert machine().image("http://example.com/a.jpg") is None


def test_the_good_captures_of_an_address_nearest_first(archive, machine):
    archive.capture("http://example.com:80/a", "20100101000000", "x")
    archive.capture("http://example.com/a", "20160101000000", "x")
    archive.capture("http://example.com/a", "20160801000000", status=301, location="http://example.com/a/")
    archive.capture("http://example.com/a/", "20221212000000", "x")
    found = machine("20160812").captures("http://example.com/a")
    assert [stamp for stamp, _ in found] == ["20160101000000", "20221212000000", "20100101000000"]


# backing off

def test_a_busy_answer_is_waited_out_as_long_as_it_asks(archive, machine, clock):
    archive.capture(STRIP, "20160812000000", "here")
    archive.busy(429, {"Retry-After": "2"})
    assert machine().page(STRIP).body == b"here"
    assert clock.slept == [2.0]


def test_a_busy_answer_that_says_nothing_backs_off_further_each_time(archive, machine, clock):
    archive.capture(STRIP, "20160812000000", "here")
    archive.busy(503)
    archive.busy(504)
    assert machine().page(STRIP).body == b"here"
    assert clock.slept == [60, 120]


def test_four_refusals_in_a_row_give_up_for_now(archive, machine):
    for _ in range(4):
        archive.busy(503)
    with pytest.raises(wayback.Blocked):
        machine().page(STRIP)


def test_an_answer_asking_for_more_than_a_quarter_hour_gives_up_at_once(archive, machine, clock):
    archive.busy(429, {"Retry-After": "3600"})
    with pytest.raises(wayback.Blocked, match="60 minutes"):
        machine().page(STRIP)
    assert clock.slept == []


def test_a_good_answer_between_busy_ones_starts_the_count_again(archive, machine):
    archive.capture(STRIP, "20160812000000", "here")
    got = machine()
    for _ in range(3):
        archive.busy(503)
    assert got.page(STRIP) is not None
    for _ in range(3):
        archive.busy(503)
    assert got.page(STRIP) is not None


class Refusing(requests.Session):
    #a client archive.org has shut out: the connection dropped every time
    def get(self, *args, **kwargs):
        raise requests.ConnectionError("Connection reset by peer")


def test_dropped_connections_count_as_refusals(machine, clock):
    with pytest.raises(wayback.Blocked, match="ConnectionError"):
        machine(session=Refusing()).page(STRIP)
    assert clock.slept == [60, 120, 240]


def test_requests_wait_their_turn(archive, machine, clock):
    archive.capture(STRIP, "20160812000000", "here")
    got = machine(wait=5)
    got.page(STRIP)
    got.page(STRIP)
    assert len(clock.slept) == 1 and 5 <= clock.slept[0] <= 6


def test_a_redirect_counts_as_a_request_of_its_own(archive, machine, clock):
    #asked for at the comic's moment, the page is a redirect away: two requests, so twice the wait
    archive.capture(STRIP, "20160801000000", "here")
    got = machine(wait=5)
    got.page(STRIP)
    got.page(STRIP)
    assert len(clock.slept) == 1 and 10 <= clock.slept[0] <= 11
    assert got.sent == 4 and "4 request(s) to archive.org" in got.pace()


# listing a site's captures

def test_a_listing_gives_each_page_its_capture_nearest_the_moment(archive, machine, monkeypatch):
    monkeypatch.setattr(wayback, "LISTED_ROWS", 2)
    for n in range(1, 6):
        archive.capture("http://example.com/comic/{0}".format(n), "20160810000000", "x")
    archive.capture("http://example.com/comic/3", "20160812010000", "nearer")
    archive.capture("http://example.com/files/1.png", "20160812000000", b"png", kind="image/png")
    archive.capture("http://example.com/comic/6", "20150101000000", "a year out")
    found = machine().listing("http://www.example.com/comic/5/", days=7)
    assert set(found) == {page_key("http://example.com/comic/{0}".format(n)) for n in range(1, 6)}
    assert found[page_key("http://example.com/comic/3")] == ("20160812010000", "http://example.com/comic/3")
    #six rows two at a time
    assert archive.listed == 3


def test_a_listed_page_is_asked_for_at_its_own_capture_with_no_redirect(archive, machine):
    archive.capture("http://example.com:80/2014/03/04/03042014", "20160801000000", "here")
    got = machine()
    got.exact = got.listing(STRIP, days=30)
    asked = len(archive.asked)
    assert got.page(STRIP).body == b"here"
    assert archive.asked[asked:] == ["/web/20160801000000id_/http://example.com:80/2014/03/04/03042014"]


def test_a_listing_that_times_out_is_given_up_at_once(archive, machine, said, clock):
    archive.busy(504, when=lambda path: path.startswith("/cdx/"))
    assert machine().listing(STRIP, days=7) is None
    assert any("asking page by page" in line for line in said)
    assert clock.slept == []


# the comic on a page

def captured(body, url=STRIP):
    return Capture(url, "20160812000000", body.encode())


def test_a_comicpress_strip_gives_its_picture_and_its_links_back():
    page = read_page(captured(strip_page()))
    assert page.images == ["http://example.com/files//comics/2014-03-04.jpg"]
    #the theme's own prev link, not the blog's rel="prev" to the news post before
    assert page.prev == "http://example.com/2014/02/25/02252014/"
    assert page.first == "http://example.com/2005/08/23/08232005/"


def test_the_first_page_has_no_link_back():
    page = read_page(captured(strip_page(prev="").replace('<a class="navi navi-prev" href="">Prev</a>', "")
                              .replace('<a rel="prev" href="/2014/03/01/some-news/">« Some news</a>', "")))
    assert page.prev is None


def test_a_page_with_no_comic_on_it_is_no_page():
    assert read_page(captured("<html><body><h1>This domain is for sale</h1></body></html>")) is None
    assert read_page(captured("")) is None


def test_a_link_back_that_leaves_the_site_or_stays_put_is_passed_over():
    body = """<html><body><div id="comic"><img src="a.png"></div>
      <a href="http://friend.example.org/">Previous friends</a>
      <a href="{0}">Prev</a>
      <a href="/2014/02/25/02252014/">« Back</a></body></html>""".format(STRIP)
    assert read_page(captured(body)).prev == "http://example.com/2014/02/25/02252014/"


BACK_ONLY = '<html><body><div id="comic"><img src="a.png"></div><a href="/old/">« Back</a></body></html>'


def test_a_page_is_read_in_the_character_set_its_answer_gives(archive, machine):
    archive.capture(STRIP, "20160812000000", BACK_ONLY.encode("windows-1252"), kind="text/html; charset=windows-1252")
    assert read_page(machine().page(STRIP)).prev == "http://example.com/old/"


def test_a_page_that_says_nothing_and_is_not_utf8_is_read_as_windows_latin():
    page = Capture(STRIP, "20160812000000", BACK_ONLY.encode("windows-1252"))
    assert read_page(page).prev == "http://example.com/old/"


def test_a_link_still_in_its_wayback_wrapping_is_unwrapped():
    body = strip_page(prev="https://web.archive.org/web/20160101000000/http://example.com/2014/02/25/02252014/")
    assert read_page(captured(body)).prev == "http://example.com/2014/02/25/02252014/"


def test_the_library_s_paths_lead_and_the_shipped_ones_follow(tmp_path):
    path = tmp_path / "element_paths.json"
    path.write_text(json.dumps({
        "image": [{"xpath": '//img[@class="strip"]'}, {"xpath": wayback.IMAGE[0], "enabled": False}],
        "next": [{"xpath": '//a[@id="onward"]', "note": "a site of my own"}],
        "gate": [{"xpath": '//button'}]}), encoding="utf-8")
    found = wayback.library_paths(str(path))
    assert found["image"] == ['//img[@class="strip"]'] + wayback.IMAGE[1:]
    assert found["next"] == ['//a[@id="onward"]'] + wayback.NEXT
    assert found["first"] == wayback.FIRST
    #a previous link is the plugin's own, never the library's
    assert "prev" not in found


def test_a_broken_library_file_leaves_the_shipped_paths(tmp_path, capsys):
    path = tmp_path / "element_paths.json"
    path.write_text("{not json", encoding="utf-8")
    assert wayback.library_paths(str(path)) == wayback.SHIPPED
    assert "WARNING: ignoring" in capsys.readouterr().err
    assert wayback.library_paths(str(tmp_path / "none.json")) == wayback.SHIPPED


def test_paths_given_for_an_odd_site_replace_the_shipped_ones():
    body = """<html><body><img class="strip" src="/s/1.gif"><img src="/ad.gif">
      <a class="go-back" href="/old/">earlier</a></body></html>"""
    page = read_page(captured(body), image=['//img[@class="strip"]'], prev=['//a[@class="go-back"]'])
    assert page.images == ["http://example.com/s/1.gif"] and page.prev == "http://example.com/old/"
