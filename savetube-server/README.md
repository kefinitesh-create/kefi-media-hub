# SaveTube server

The web page cannot download videos by itself. It needs this small server.

## Host it free (Render)
1. Put this `savetube-server` folder in a GitHub repository.
2. On render.com: New > Web Service > pick the repo > Runtime **Docker** > Create.
3. When it is live, copy the address (e.g. https://kefi-savetube.onrender.com).
4. Open Kefi Media Hub > SaveTube > **Downloader server settings**, paste the address, **Save & test**.
   To make it permanent for everyone, put it in `www/cloud-config.js` as `window.KEFI_SAVETUBE_API='https://...'`.

## Run on your own computer
Needs Python 3.10+ and ffmpeg: `pip install -r requirements.txt` then `python app.py` (address: http://localhost:8000, works only on that computer).

Downloads are unlimited: there is no job cap, so "Server is busy" never appears. (Optional: set env MAX_JOBS=6 to cap a very small server.)

Keep yt-dlp updated (`pip install -U yt-dlp`) because sites change often.


## Asset ID mode
`POST /api/info` with `{"by_id":true,"site":"storyblocks.com","asset_id":"..."}` finds the asset page on that website and returns its details plus the resolved page `url`, which the page then passes to `/api/download?mode=asset`. Known sites are listed in `SITE_PAGES` in `app.py`; for any other site, paste an address containing `{id}` (for example `example.com/item/{id}`).
