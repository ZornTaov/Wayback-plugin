#a made-up comic for the tests: its pages' addresses, a page as a ComicPress theme draws one, and the whole
#comic captured into the fake Wayback
NOW = "20160812000000"


def url(n):
    return "http://example.com/comic/{0}/".format(n)


def picture(n):
    return "http://example.com/files/{0}.png".format(n)


def strip(n, last=12, prev=True, next=True, image=True, src=None):
    #a strip of a comic of last pages, each with its own picture and the links a ComicPress theme draws
    return """<html><head><title>MyComic - Strip {0}</title></head><body>
      {1}
      <a class="navi navi-first" href="/comic/1/">First</a>
      {2}{3}
    </body></html>""".format(
        n, '<div id="comic"><img src="{0}"></div>'.format(src or "/files/{0}.png".format(n)) if image else "",
        '<a class="navi navi-prev" href="/comic/{0}/">Prev</a>'.format(n - 1) if prev and n > 1 else "",
        '<a class="navi navi-next" href="/comic/{0}/">Next</a>'.format(n + 1) if next and n < last else "")


def whole_comic(archive, last=12, skip=(), pictures=False):
    for n in range(1, last + 1):
        if n not in skip:
            #captured without the slash its links have, as the Wayback stores such pages
            archive.capture(url(n).rstrip("/"), NOW, strip(n, last))
            if pictures:
                archive.capture(picture(n), NOW, png(n), kind="image/png")


def png(n):
    #a picture's bytes, different for every page
    return b"\x89PNG\r\n\x1a\n" + "page {0}".format(n).encode()
