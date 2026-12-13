"""SaveTube downloader server for Kefi Media Hub.

Endpoints used by the page:
  GET  /api/health
  POST /api/info      {"by_id": true, "site": "storyblocks.com", "asset_id": "..."}  (Asset ID mode, returns the page "url")
  POST /api/info      {"url": "..."}  -> title, thumbnail, site, uploader, duration, heights
  GET  /api/download  ?url=&mode=audio|video&abr=320 | &height=720 | mode=asset (stock-site preview + asset ID)
"""
import os, re, json, html, time, shutil, tempfile, threading, socket, ipaddress
from urllib.parse import urlparse, urljoin
import requests
from flask import Flask, jsonify, request, send_file, after_this_request
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app, expose_headers=["Content-Disposition"])

OPTS = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 30, "concurrent_fragment_downloads": 4}
if os.environ.get("YTDLP_COOKIES"):
    OPTS["cookiefile"] = os.environ["YTDLP_COOKIES"]


class _Unlimited:
    """No cap: every request is served at once, so 'Server is busy' can never happen."""
    def acquire(self, blocking=True):
        return True

    def release(self):
        pass


# MAX_JOBS=0 (the default) means unlimited. Set e.g. MAX_JOBS=6 only to protect a small cloud server.
_n = int(os.environ.get("MAX_JOBS", "0") or 0)
LIMIT = threading.Semaphore(_n) if _n > 0 else _Unlimited()

# remove leftovers from downloads that were interrupted before
for _d in os.listdir(tempfile.gettempdir()):
    if _d.startswith("st_"):
        shutil.rmtree(os.path.join(tempfile.gettempdir(), _d), ignore_errors=True)


def clean_url(u):
    m = re.search(r"https?://[^\s<>\"']+", (u or "").strip(), re.I)
    return m.group(0).rstrip(".,;)]}") if m else None


# ---------------- stock sites (Storyblocks, Envato, ...): preview file + asset ID ----------------
# These sites sell their files. Without a licence they only expose a public preview, so this saves that
# preview (named with its asset ID) and shows the ID, so the real file can be licensed later.
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
STOCK = ("storyblocks.com", "envato.com", "videohive.net", "audiojungle.net", "motionarray.com", "artlist.io", "pond5.com",
         "shutterstock.com", "adobe.com", "epidemicsound.com", "freesound.org", "pixabay.com", "pexels.com", "mixkit.co",
         "uppbeat.io", "soundsnap.com", "envatousercontent.com")
AUD = ("mp3", "wav", "m4a", "aac", "ogg")


class StockError(Exception):
    pass


def is_stock(url):
    h = (urlparse(url).hostname or "").lower()
    return any(h == d or h.endswith("." + d) for d in STOCK)


def _public(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        for a in socket.getaddrinfo(p.hostname, p.port or 443):
            ip = ipaddress.ip_address(a[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except Exception:
        return False
    return True


def _get(url, referer=None, stream=False):
    h = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"}
    if referer:
        h["Referer"] = referer
    for _ in range(6):
        if not _public(url):
            raise StockError("That address is not allowed.")
        r = requests.get(url, headers=h, timeout=25, stream=stream, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, r.headers.get("Location", ""))
            r.close()
            continue
        return r
    raise StockError("The page redirected too many times.")


def _meta(t):
    d = {}
    for m in re.finditer(r"<meta\s[^>]*>", t, re.I):
        k = re.search(r"(?:property|name)\s*=\s*[\"']([^\"']+)[\"']", m.group(0), re.I)
        v = re.search(r"content\s*=\s*[\"']([^\"']*)[\"']", m.group(0), re.I)
        if k and v:
            d.setdefault(k.group(1).lower(), html.unescape(v.group(1)))
    return d


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _asset_id(text, url, ld):
    m = re.search(r"Asset\s*ID\s*:?\s*([A-Za-z0-9][A-Za-z0-9_-]{4,40})", text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\b(SB[A-Z]-\d{5,})\b", text)
    if m:
        return m.group(1)
    for o in ld:
        for k in ("sku", "productID", "identifier"):
            if isinstance(o.get(k), (str, int)) and str(o[k]).strip():
                return str(o[k]).strip()
    path = urlparse(url).path
    m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", path, re.I)  # Envato app links
    if m:
        return m.group(0)
    m = re.search(r"-([A-Z0-9]{7})/?$", path)  # Envato Elements item code
    if m and re.search(r"\d", m.group(1)):
        return m.group(1)
    m = re.search(r"/(\d{6,})", path)  # VideoHive, AudioJungle, Pond5 ...
    return m.group(1) if m else ""


# ---------------- asset ID -> page address ----------------
# Known websites: where an asset ID lives. {id} is replaced by the ID the person typed.
SITE_PAGES = {
    "storyblocks.com":   ["https://www.storyblocks.com/audio/stock/{id}", "https://www.storyblocks.com/video/stock/{id}"],
    "videohive.net":     ["https://videohive.net/item/-/{id}"],
    "audiojungle.net":   ["https://audiojungle.net/item/-/{id}"],
    "elements.envato.com": ["https://elements.envato.com/{id}"],
    "envato.com":        ["https://elements.envato.com/{id}"],
    "pond5.com":         ["https://www.pond5.com/stock-footage/item/{id}", "https://www.pond5.com/stock-music/item/{id}"],
    "motionarray.com":   ["https://motionarray.com/stock-video/{id}/", "https://motionarray.com/royalty-free-music/{id}/"],
    "pexels.com":        ["https://www.pexels.com/video/{id}/"],
    "pixabay.com":       ["https://pixabay.com/videos/id-{id}/", "https://pixabay.com/music/id-{id}/", "https://pixabay.com/sound-effects/id-{id}/"],
    "freesound.org":     ["https://freesound.org/s/{id}/"],
    "mixkit.co":         ["https://mixkit.co/free-stock-music/{id}/", "https://mixkit.co/free-sound-effects/{id}/"],
}
# Search pages used to find an asset by its ID when the ID is not part of the page address
# (for example Storyblocks "SBA-300462931"). {id} is replaced by the ID.
SITE_SEARCH = {
    "storyblocks.com":   ["https://www.storyblocks.com/audio/search/{id}", "https://www.storyblocks.com/video/search/{id}", "https://www.storyblocks.com/all-video/search/{id}"],
    "elements.envato.com": ["https://elements.envato.com/all-items/{id}"],
    "envato.com":        ["https://elements.envato.com/all-items/{id}"],
    "videohive.net":     ["https://videohive.net/search?term={id}"],
    "audiojungle.net":   ["https://audiojungle.net/search?term={id}"],
    "pond5.com":         ["https://www.pond5.com/search?kw={id}", "https://www.pond5.com/stock-footage/item/{id}"],
    "motionarray.com":   ["https://motionarray.com/browse/?search={id}"],
    "pexels.com":        ["https://www.pexels.com/search/videos/{id}/"],
    "pixabay.com":       ["https://pixabay.com/videos/search/{id}/", "https://pixabay.com/music/search/{id}/"],
    "freesound.org":     ["https://freesound.org/search/?q={id}"],
    "mixkit.co":         ["https://mixkit.co/free-stock-music/?q={id}"],
}
# Used when the person pastes a website we do not know. They can also paste an address containing {id}.
GENERIC_PATHS = ["/item/{id}", "/asset/{id}", "/video/{id}", "/audio/{id}", "/stock-footage/{id}", "/stock-music/{id}", "/music/{id}", "/sound/{id}", "/{id}"]


def _site_host(site):
    s = (site or "").strip()
    s = re.sub(r"^https?://", "", s, flags=re.I)
    return s.split("/")[0].split("?")[0].lower().removeprefix("www.")


def asset_candidates(site, asset_id):
    aid = re.sub(r"[^A-Za-z0-9_.-]", "", (asset_id or "").strip())
    if not aid:
        raise StockError("Enter the asset ID.")
    raw = (site or "").strip()
    if not raw:
        raise StockError("Choose or paste the website the asset is on.")
    if "{id}" in raw:  # e.g. https://example.com/item/{id}
        raw = raw.replace("%7Bid%7D", aid).replace("{id}", aid)
        u = clean_url(raw if raw.lower().startswith("http") else "https://" + raw)
        if not u:
            raise StockError("That website address is not valid.")
        return [u]
    host = _site_host(raw)
    if not host or "." not in host:
        raise StockError("That website name is not valid.")
    for d, pages in SITE_PAGES.items():
        if host == d or host.endswith("." + d):
            if d == "storyblocks.com" and re.match(r"SB[A-Z]-?\d", aid, re.I):
                return []  # Storyblocks asset IDs (SBA-..., SBV-...) are not in the page address: found by search
            return [x.replace("{id}", aid) for x in pages]
    base = "https://" + host
    return [base + g.replace("{id}", aid) for g in GENERIC_PATHS]


def asset_searches(site, asset_id):
    aid = re.sub(r"[^A-Za-z0-9_.-]", "", (asset_id or "").strip())
    host = _site_host(site)
    if not host or "{id}" in (site or ""):
        return []
    for d, pages in SITE_SEARCH.items():
        if host == d or host.endswith("." + d):
            return [x.replace("{id}", aid) for x in pages]
    base = "https://" + host
    return [base + "/search?q=" + aid, base + "/search?term=" + aid, base + "/search/" + aid, base + "/?s=" + aid]


_ITEM = re.compile(r"/(stock|item|asset|stock-footage|stock-music|video|videos|audio|music|sound|sounds|s|sound-effects|free-stock-music|royalty-free-music|stock-video)/", re.I)


def search_links(search_url, aid, host):
    """Open a website's search page for this ID and return result pages that carry it."""
    try:
        r = _get(search_url, referer="https://" + host + "/")
    except Exception:
        return []
    if r.status_code >= 400:
        return []
    raw = r.content[:3_000_000].decode(r.encoding or "utf-8", "ignore")
    t = raw.replace("\\/", "/").replace("\\u002F", "/").replace("&amp;", "&")
    base = ".".join(host.split(".")[-2:])
    found, seen = [], set()
    for h in re.findall(r"(?:href=|\"url\":\s*)[\"']([^\"'#]+)", t):
        u = urljoin(r.url, html.unescape(h.strip()))
        hh = (urlparse(u).hostname or "").lower()
        if u in seen or not (hh == base or hh.endswith("." + base)) or "/search" in urlparse(u).path.lower():
            continue
        seen.add(u)
        found.append(u)
    low = aid.lower()
    exact = [u for u in found if low in u.lower()]
    items = [u for u in found if _ITEM.search(urlparse(u).path) and u not in exact]
    page_has_id = low in t.lower()
    return (exact + (items[:3] if page_has_id else []))[:6]


def resolve_asset(site, asset_id):
    """Find the asset: try its page address first, then search the website for the ID."""
    aid = re.sub(r"[^A-Za-z0-9_.-]", "", (asset_id or "").strip())
    last = ""
    tried = set()

    def attempt(u):
        nonlocal last
        if u in tried:
            return None
        tried.add(u)
        try:
            return u, extract_stock(u)
        except StockError as e:
            last = str(e)
        except Exception:
            last = "Could not open that page."
        return None

    raw = (site or "").strip()
    if re.match(r"https?://", raw, re.I) and "{id}" not in raw and urlparse(raw).path.strip("/"):
        direct = clean_url(raw)  # a full asset page address was pasted as the website: use it as it is
        hit = direct and attempt(direct)
        if hit:
            return hit
    for u in asset_candidates(site, asset_id):
        hit = attempt(u)
        if hit:
            return hit
    host = _site_host(site)
    for su in asset_searches(site, asset_id):
        for u in search_links(su, aid, host):
            hit = attempt(u)
            if hit:
                return hit
    raise StockError("Could not find asset " + aid + " on " + (host or "that website") + ". " + (last or "") +
                     " Check the ID and the website, or switch to Paste link and paste the asset page address.")


_CACHE = {}


def extract_stock(url):
    hit = _CACHE.get(url)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        r = _get(url)
    except StockError:
        raise
    except Exception:
        raise StockError("Could not open that page.")
    if r.status_code >= 400:
        raise StockError("The website refused to open this page (code %d). It may block automatic access." % r.status_code)
    raw = r.content[:4_000_000].decode(r.encoding or "utf-8", "ignore")
    t = raw.replace("\\/", "/").replace("\\u002F", "/").replace("\\u0026", "&").replace("&amp;", "&")
    meta = _meta(raw)
    ld = []
    for m in re.finditer(r"<script[^>]+ld\+json[^>]*>(.*?)</script>", raw, re.I | re.S):
        try:
            ld += [o for o in _walk(json.loads(m.group(1).strip()))]
        except Exception:
            pass
    cand = []
    for k in ("og:audio", "og:audio:url", "og:audio:secure_url", "og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream"):
        if meta.get(k):
            cand.append(meta[k])
    cand += [o["contentUrl"] for o in ld if isinstance(o.get("contentUrl"), str)]
    cand += re.findall(r"<(?:audio|video|source)[^>]+src=[\"']([^\"']+)", t, re.I)
    hits = re.findall(r"https?://[^\s\"'<>\\]+?\.(?:mp3|wav|m4a|aac|ogg|mp4|webm|mov|m3u8)(?:\?[^\s\"'<>\\]*)?", t, re.I)
    cand += sorted(hits, key=lambda x: 0 if "preview" in x.lower() else 1)
    seen, files = set(), []
    for c in cand:
        c = urljoin(r.url, html.unescape(c.strip()))
        ext = urlparse(c).path.rsplit(".", 1)[-1].lower() if "." in urlparse(c).path else ""
        if c in seen or ext not in AUD + ("mp4", "webm", "mov", "m3u8"):
            continue
        seen.add(c)
        files.append((c, ext))
    files.sort(key=lambda f: f[1] == "m3u8")
    if not files:
        raise StockError("No preview file was found on this page. Some sites only load the player with JavaScript or block automatic access. "
                         "Right-click the play button, choose 'Copy audio/video address' (if offered) and paste that direct file link instead.")
    src, ext = files[0]
    title = meta.get("og:title") or next((o["name"] for o in ld if isinstance(o.get("name"), str)), "") or (re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S) or [0, ""])[1]
    title = re.split(r"\s+[|\u2013\u2014]\s+", html.unescape(title).strip())[0].strip() or "Untitled"
    thumb = meta.get("og:image") or meta.get("twitter:image") or next((o["thumbnailUrl"] for o in ld if isinstance(o.get("thumbnailUrl"), str)), "")
    dur = 0
    for o in ld:
        m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", str(o.get("duration", "")))
        if m and any(m.groups()):
            dur = int(int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0))
            break
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", html.unescape(text))
    host = (urlparse(url).hostname or "").lower().split(".")
    out = dict(title=title, thumbnail=urljoin(r.url, thumb) if thumb else "", site=(host[-2] if len(host) > 1 else host[0]).title(),
               uploader="", duration=dur, asset_id=_asset_id(text, url, ld), kind="audio" if ext in AUD else "video", ext=ext, src=src, page=url)
    _CACHE[url] = (time.time(), out)
    return out


def _stock_json(url, s=None, typed_id=""):
    s = s or extract_stock(url)
    d = {k: s[k] for k in ("title", "thumbnail", "site", "uploader", "duration", "asset_id", "kind", "ext")}
    if typed_id:  # the person typed this ID, so always show it
        d["asset_id"] = typed_id
    return jsonify(**d, heights=[], stock=True, url=url)


def _asset_file(url, tmp):
    s = extract_stock(url)
    safe = re.sub(r'[\\/:*?"<>|\r\n]+', "", s["title"]).strip()[:80] or "asset"
    base = (s["asset_id"] + " - " if s["asset_id"] else "") + safe
    if s["ext"] == "m3u8":
        with yt_dlp.YoutubeDL({**OPTS, "outtmpl": os.path.join(tmp, base + ".%(ext)s"), "merge_output_format": "mp4",
                               "http_headers": {"Referer": url, "User-Agent": UA}}) as y:
            y.download([s["src"]])
        return os.path.join(tmp, [f for f in os.listdir(tmp)][0])
    r = _get(s["src"], referer=url, stream=True)
    if r.status_code >= 400:
        raise StockError("The preview file could not be downloaded.")
    path, n = os.path.join(tmp, base + "." + s["ext"]), 0
    with open(path, "wb") as f:
        for ch in r.iter_content(262144):
            n += len(ch)
            if n > 600_000_000:
                raise StockError("The file is too large.")
            f.write(ch)
    return path


@app.get("/api/health")
def health():
    return jsonify(ok=True, asset_id_mode=True)


@app.post("/api/info")
def info():
    body = request.get_json(silent=True) or {}
    if body.get("by_id"):  # Asset ID mode: website + asset ID instead of a link
        try:
            page, s = resolve_asset(body.get("site"), body.get("asset_id"))
            return _stock_json(page, s, re.sub(r"[^A-Za-z0-9_.-]", "", str(body.get("asset_id") or "")))
        except StockError as e:
            return jsonify(error=str(e)), 400
        except Exception:
            return jsonify(error="Could not read that asset. Check the ID and the website."), 400
    url = clean_url(body.get("url"))
    if not url:
        return jsonify(error="Enter a valid link starting with http."), 400
    err, first = "", bool(body.get("stock")) or is_stock(url)
    if first:  # stock site or "Stock asset" switched on: preview file + asset ID
        try:
            return _stock_json(url)
        except StockError as e:
            err = str(e)
        except Exception:
            err = "Could not read this stock page."
    try:
        with yt_dlp.YoutubeDL({**OPTS, "skip_download": True}) as y:
            d = y.extract_info(url, download=False)
    except Exception:
        if not first:
            try:
                return _stock_json(url)
            except Exception:
                pass
        return jsonify(error=err or "Could not read this link. It may be private or unsupported."), 400
    heights = sorted({f["height"] for f in d.get("formats", []) if f.get("height") and f.get("vcodec") != "none"}, reverse=True)
    return jsonify(title=d.get("title"), thumbnail=d.get("thumbnail"), site=d.get("extractor_key"),
                   uploader=d.get("uploader"), duration=int(d.get("duration") or 0), heights=heights)


@app.get("/api/download")
def download():
    url = clean_url(request.args.get("url"))
    mode = request.args.get("mode", "video")
    if not url or mode not in ("audio", "video", "asset"):
        return jsonify(error="Bad request."), 400
    if not LIMIT.acquire(blocking=False):
        return jsonify(error="Server is busy. Try again in a moment."), 429
    tmp = tempfile.mkdtemp(prefix="st_")
    try:
        o = {**OPTS, "outtmpl": os.path.join(tmp, "%(title).80B.%(ext)s"), "restrictfilenames": False}
        if mode == "asset":
            path = _asset_file(url, tmp)
        elif mode == "audio":
            abr = re.sub(r"\D", "", request.args.get("abr", "")) or "192"
            o.update(format="bestaudio/best", postprocessors=[
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": abr}])
        else:
            h = re.sub(r"\D", "", request.args.get("height", ""))
            sel = f"[height<={h}]" if h and h != "0" else ""
            o.update(format=f"bestvideo{sel}+bestaudio/best{sel}/best", merge_output_format="mp4")
        if mode != "asset":
            with yt_dlp.YoutubeDL(o) as y:
                y.download([url])
            files = [f for f in os.listdir(tmp) if not f.endswith((".part", ".ytdl"))]
            if not files:
                raise RuntimeError("no file")
            path = os.path.join(tmp, files[0])
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        LIMIT.release()
        return jsonify(error=str(e) if isinstance(e, StockError) else "Download failed. The link may be private or unsupported."), 400

    @after_this_request
    def cleanup(resp):
        resp.call_on_close(lambda: (shutil.rmtree(tmp, ignore_errors=True), LIMIT.release()))
        return resp

    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")), threaded=True)
