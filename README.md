# Wayback Machine plugin for ZornCoMix

A [scraper plugin](https://github.com/ZornTaov/ZornCoMix/wiki/Scraper-Plugins) that rebuilds a webcomic whose
site is gone from the Internet Archive's [Wayback Machine](https://web.archive.org/). It maps the comic page by
page, walking back from the newest page, and then fetches every picture oldest first. A strip that no capture
holds becomes a stand-in page, so the numbering keeps its place and a copy found later can replace it.

It is slow on purpose. archive.org shuts out clients that ask too fast, so a long comic takes several runs. Each
run carries on from where the last one stopped.

## Installing

On the updater's web page, open **Plugins** and install from `https://github.com/ZornTaov/Wayback-plugin`. Or
clone it into the updater's config folder under the name `wayback`:

```sh
git clone https://github.com/ZornTaov/Wayback-plugin.git config/plugins/wayback
```

The first run installs `lxml` into the plugin's own `.venv`. Nothing has to be installed in the container, and
the image does not need rebuilding. Stand-in pages, and page names without the plugin's own numbers
(`0001_2005-08-23.jpg`), need an updater from after
[PR #74](https://github.com/ZornTaov/ZornCoMix/pull/74).

## Adding a comic

1. Open the comic's **newest page** on web.archive.org, the last strip it ever posted.
2. Pick a capture from while the site was still the comic's, and copy the address the Wayback shows:
   `https://web.archive.org/web/20160807135807/http://example.com/2014/03/05/the-end/`.
3. On the updater's web page, pick **Wayback Machine** as the scraper under Add comics, and paste that address.

From a shell, run from the library's root:

```sh
python run_plugin.py --add wayback Uncompressed/MyComic "url=https://web.archive.org/web/20160807135807/http://example.com/2014/03/05/the-end/"
```

**Why the newest page:** the plugin walks backwards. Every capture of every page except the first has a link to
the page before. A "next" link is missing from any capture taken while that page was the newest, so a walk
forwards would stop part way.

**Why the moment in the address matters:** every request asks for the capture nearest that moment, and never for
"the latest". A dead comic's domain often belongs to someone else by now, and its latest captures are their site.

## What a run does

1. **Map** (`<comic>/.wayback/map.json`). The plugin walks back from the newest page to the first, one request per
   page, and fetches no pictures yet. For each page it records the capture it used and the pictures that capture
   shows. A page whose nearest capture lacks its picture or its link gets its other captures tried. When the map
   is finished, the run says what it holds: how many pages, which will be stand-ins, any gap, and the pages per
   year.
2. **Fetch.** The plugin goes through the map oldest first and fetches each picture from its own page's capture.
   Pictures are kept exactly as archive.org serves them, named as the site named them. A picture no capture holds
   becomes a `.url` shortcut to the page in the Wayback.

A run stopped at its deadline loses nothing. The map is saved after every page. The fetch works out where to
carry on from the pages the comic already holds, so the next run picks up any page the updater left out because
the run was stopped while that page might still have been half written.

Once the last page is in, the plugin tells the updater the comic is complete, and it is marked ended.

## Staying inside archive.org's limits

- **Spacing:** one request at a time, 5 seconds apart plus a little at random (the **Seconds between requests**
  setting). Every request archive.org sees counts, including the redirect to the nearest capture. A page asked
  for at any other moment than its own capture costs two requests, so a run stays at about 12 requests a minute
  or fewer.
- **Busy answers** (`429`, `503`) are waited out for as long as `Retry-After` asks. Without one, the wait starts at a
  minute and doubles each time, up to 15 minutes.
- **Giving up:** after four refusals in a row, or a request to wait longer than 15 minutes, the run stops with
  exit code 2 and says so. archive.org drops the connections of a client it has shut out, and that counts as a
  refusal too. The next run carries on.
- **Ending lines:** every run ends with a line like
  `418 request(s) to archive.org in 53.9 min, 7.8 a minute; 0 busy answer(s).`

**List the site's captures first (days)** is another way to ask. The run first lists the site's pages captured
within that many days of the moment, which takes a few requests for the whole site. It then fetches each page at
its exact capture, with no redirect. That is about half the requests per page, but CDX listings are the requests
archive.org gives up on most often. A listing that fails is dropped, and the run asks page by page instead. Leave
it blank unless page by page turns out too slow.

## When the map is not whole

- **Gap:** a page never captured has no link back to follow. The plugin crosses the hole by walking forwards from
  the first page until it meets the pages already mapped. If nothing crosses it, the report says "between X and Y
  an unknown number of pages are missing", and nothing is fetched until you tick **Fetch even with a gap**. The
  pages on either side of the gap are then joined.
- **Loop:** links that lead back to a page the map already has stop the map. That usually means a capture of
  something else, such as a redesign or a page that redirected. Start the comic from another capture, or give the
  site's own paths (below).
- **A stand-in found later:** replace the `.url` file in the comic's folder with the picture, keeping its number.

## Sites the shipped paths do not know

The picture and the links are found the way the updater finds them on a live site. The shipped paths cover the
common comic themes (ComicPress, Comic Easel, ComicControl and others) and links whose text says Previous, Back,
Next or First.

The library's own `element_paths.json`, the paths edited on the updater's web page, is used too. Its picture,
next and first paths are tried in the order it gives, any it has turned off are left out, and the shipped ones
follow. A path saved there for a site while it was alive works on its captures as well. The file has no list for
"previous" links, since the updater only walks forwards.

For one odd comic, give its own XPaths in its settings: **Picture path** (ending on the `<img>`), **Previous link
path**, **Next link path** and **First page link path**. Each replaces every other path of that kind for that comic.

## Developing

`run.py` can be run on its own, without the updater:

```sh
python run.py "https://web.archive.org/web/<moment>/<newest page>" --map map.json --map-only
```

`--map-only` makes the map and prints its report without fetching anything, which is the way to judge a comic
before adding it.

The tests run against a fake Wayback served on a local port, so they never reach archive.org:

```sh
python -m venv --system-site-packages .venv
.venv/bin/python -m pip install lxml==6.2.1
.venv/bin/python -m pytest
```
