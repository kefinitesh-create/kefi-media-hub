"""SaveTube downloader server for Kefi Media Hub.

Endpoints used by the page:
  GET  /api/health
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


_CACHE = {}


def _pond5_clean(url):
    """Pond5 item links: drop tracking/search parameters, keep /<type>/item/<id>."""
    p = urlparse(url)
    if (p.hostname or "").lower().removeprefix("www.").endswith("pond5.com"):
        m = re.search(r"/item/(\d+)", p.path)
        if m:
            return "https://www.pond5.com" + p.path[:m.end()]
    return url


def _pond5_previews(t):
    """Preview file addresses that Pond5 puts in the page data (keys like previewUrl / videoPreview / audioPreview)."""
    out = []
    for m in re.finditer(r'"(?:preview[A-Za-z]*|[A-Za-z]*[Pp]review(?:Url|URL)?|mp4|mp3|hls|stream[A-Za-z]*)"\s*:\s*"(https?://[^"]+)"', t):
        out.append(m.group(1))
    return out


def extract_stock(url):
    url = _pond5_clean(url)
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
    if "pond5.com" in (urlparse(url).hostname or ""):
        cand = _pond5_previews(t) + cand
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


def _stock_json(url, s=None):
    s = s or extract_stock(url)
    d = {k: s[k] for k in ("title", "thumbnail", "site", "uploader", "duration", "asset_id", "kind", "ext")}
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



# ---------------- make downloads open in QuickTime / Premiere / After Effects ----------------
# YouTube's "best" video is usually AV1 (+ Opus audio). QuickTime, Premiere Pro and After Effects
# cannot read AV1, so every video is checked and, if needed, converted to H.264 + AAC in an .mp4.
import subprocess


def _ffmpeg_exe():
    return shutil.which("ffmpeg") or "ffmpeg"


def _codecs(path):
    """(video codec, audio codec) of a file, read from ffmpeg's stream info. '' when absent."""
    try:
        p = subprocess.run([_ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, text=True, timeout=60)
    except Exception:
        return "h264", "aac"  # cannot check: leave the file alone
    v = re.search(r"Stream #\S+.*?: Video: (\w+)", p.stderr)
    a = re.search(r"Stream #\S+.*?: Audio: (\w+)", p.stderr)
    return (v.group(1).lower() if v else ""), (a.group(1).lower() if a else "")


def _editor_friendly(path):
    """Return a path to an .mp4 with H.264 video and AAC/MP3 audio (copying streams that are already fine)."""
    v, a = _codecs(path)
    v_ok, a_ok = v in ("", "h264"), a in ("", "aac", "mp3")
    if v_ok and a_ok and path.lower().endswith((".mp4", ".m4v")):
        return path
    base = os.path.splitext(path)[0]
    out = base + ".converted.mp4"
    head = [_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", path, "-map", "0:v:0?", "-map", "0:a:0?"]
    tail = ["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "256k"]
    tail += ["-movflags", "+faststart", out]
    if v_ok:
        attempts = [["-c:v", "copy"]]
    else:  # software H.264 first, Apple hardware encoder as a fallback
        attempts = [["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"],
                    ["-c:v", "h264_videotoolbox", "-b:v", "20M", "-pix_fmt", "yuv420p"]]
    for enc in attempts:
        try:
            r = subprocess.run(head + enc + tail, capture_output=True, timeout=3000)
        except Exception:
            continue
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
            final = base + ".mp4"
            if final == path:
                os.replace(out, final)
            else:
                os.remove(path)
                os.replace(out, final)
            return final
    if os.path.exists(out):
        os.remove(out)
    return path


@app.get("/api/health")
def health():
    return jsonify(ok=True)


@app.post("/api/info")
def info():
    body = request.get_json(silent=True) or {}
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
            # Prefer H.264 + AAC (plays in QuickTime and opens in Premiere / After Effects). 4K exists only as
            # VP9/AV1 on YouTube, so anything else is converted to H.264 below.
            o.update(format=f"bestvideo{sel}+bestaudio/best{sel}/best", merge_output_format="mp4",
                     format_sort=["res", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"])
        if mode != "asset":
            with yt_dlp.YoutubeDL(o) as y:
                y.download([url])
            files = [f for f in os.listdir(tmp) if not f.endswith((".part", ".ytdl"))]
            if not files:
                raise RuntimeError("no file")
            path = os.path.join(tmp, files[0])
        if path.lower().endswith((".mp4", ".mkv", ".webm", ".mov", ".m4v")):
            path = _editor_friendly(path)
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
