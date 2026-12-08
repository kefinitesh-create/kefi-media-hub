"""SaveTube downloader server for Kefi Media Hub.

Endpoints used by the page:
  GET  /api/health
  POST /api/info      {"url": "..."}  -> title, thumbnail, site, uploader, duration, heights
  GET  /api/download  ?url=&mode=audio|video&abr=320 | &height=720
"""
import os, re, shutil, tempfile, threading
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
    u = (u or "").strip()
    return u if re.match(r"^https?://", u, re.I) else None


@app.get("/api/health")
def health():
    return jsonify(ok=True)


@app.post("/api/info")
def info():
    url = clean_url((request.get_json(silent=True) or {}).get("url"))
    if not url:
        return jsonify(error="Enter a valid link starting with http."), 400
    try:
        with yt_dlp.YoutubeDL({**OPTS, "skip_download": True}) as y:
            d = y.extract_info(url, download=False)
    except Exception as e:
        return jsonify(error="Could not read this link. It may be private or unsupported."), 400
    heights = sorted({f["height"] for f in d.get("formats", []) if f.get("height") and f.get("vcodec") != "none"}, reverse=True)
    return jsonify(title=d.get("title"), thumbnail=d.get("thumbnail"), site=d.get("extractor_key"),
                   uploader=d.get("uploader"), duration=int(d.get("duration") or 0), heights=heights)


@app.get("/api/download")
def download():
    url = clean_url(request.args.get("url"))
    mode = request.args.get("mode", "video")
    if not url or mode not in ("audio", "video"):
        return jsonify(error="Bad request."), 400
    if not LIMIT.acquire(blocking=False):
        return jsonify(error="Server is busy. Try again in a moment."), 429
    tmp = tempfile.mkdtemp(prefix="st_")
    try:
        o = {**OPTS, "outtmpl": os.path.join(tmp, "%(title).80B.%(ext)s"), "restrictfilenames": False}
        if mode == "audio":
            abr = re.sub(r"\D", "", request.args.get("abr", "")) or "192"
            o.update(format="bestaudio/best", postprocessors=[
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": abr}])
        else:
            h = re.sub(r"\D", "", request.args.get("height", ""))
            sel = f"[height<={h}]" if h and h != "0" else ""
            o.update(format=f"bestvideo{sel}+bestaudio/best{sel}/best", merge_output_format="mp4")
        with yt_dlp.YoutubeDL(o) as y:
            y.download([url])
        files = [f for f in os.listdir(tmp) if not f.endswith((".part", ".ytdl"))]
        if not files:
            raise RuntimeError("no file")
        path = os.path.join(tmp, files[0])
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        LIMIT.release()
        return jsonify(error="Download failed. The link may be private or unsupported."), 400

    @after_this_request
    def cleanup(resp):
        resp.call_on_close(lambda: (shutil.rmtree(tmp, ignore_errors=True), LIMIT.release()))
        return resp

    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")), threaded=True)
