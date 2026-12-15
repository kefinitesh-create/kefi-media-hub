# Kefi Media Hub – offline app

Same app, four ways to install. Everything runs offline; data is stored on the device.

## 1. Easiest: install from a web link (Mac, Windows, Android, iPhone, iPad)
Upload the **www** folder to any https host (Netlify Drop, GitHub Pages, Vercel, Cloudflare Pages).
Open the link once while online, then:
- **Windows / Mac (Chrome or Edge):** install icon in the address bar → Install
- **Mac (Safari):** File → Add to Dock
- **Android (Chrome):** ⋮ → Install app
- **iPhone / iPad (Safari):** Share → Add to Home Screen

## 2. Real installers (Mac .dmg, Windows .exe, Android .apk)
1. Create a free GitHub account and a new private repository.
2. Upload all files from this folder (keep the .github folder).
3. Open the **Actions** tab → **Build apps** → **Run workflow**.
4. After ~10 minutes download from the run page:
   - desktop-macos-latest → .dmg (Apple Silicon and Intel)
   - desktop-windows-latest → .exe installer
   - android-apk → app-debug.apk (copy to phone, allow "install unknown apps")

First launch notes: the apps are unsigned. Mac: right-click the app → Open. Windows: More info → Run anyway.

## Build on your own computer instead
Needs Node.js 20+. Run `npm install`, then `npm run dist:mac` (on a Mac) or `npm run dist:win` (on Windows). Output is in **dist**.

## Kefi Buddy: add it to your desktop
The floating buddy only exists in the **Kefi Media Hub desktop app** (browsers cannot float a frameless character over other windows).

**For your team (the flow they see):**
1. On the website, tap **Kefi buddy** → **Download Kefi Media Hub app (.exe)** (Mac opens the Release page for the `.dmg`).
2. Double-click `Kefi-Buddy-Setup.exe`. It installs without admin rights and opens the Hub. Unsigned app: Windows shows "More info → Run anyway"; Mac: right-click → Open.
3. In the app, tap **Kefi buddy** → **＋ Add Kefi Buddy to my desktop**. The buddy appears and starts with the computer. The same button (or the tray icon) removes it.
4. **Double right-click** the buddy for the GTA-style task wheel (double left-click works too); single right-click opens its menu.

**One-time setup (you):**
1. In `www/cloud-config.js` set `window.KEFI_REPO='your-github-name/your-repo'` (not needed on `github.io`).
2. Publish a release: GitHub repo → **Releases → Draft a new release** → tag `v1.1.0` → **Publish**.
3. The **Build apps** action runs by itself (~10 min) and attaches `Kefi-Buddy-Setup.exe` and `Kefi-Buddy-Mac-*.dmg`. The website's download button always points at the newest release.
4. For each update: raise `version` in `package.json`, upload the changed files, publish a release with a new tag.

## Website updates reach the app
The installed app opens the live site (`https://kefinitesh-create.github.io/kefi-media-hub/`), so changes you publish to the website show in the app the next time its Hub window opens. If the computer is offline, the app uses the copy packed inside it. The floating buddy and its wheel are packed in the installer, so changing those needs a new release. To point the app at another address, edit `HUB_URL` at the top of `main.js`.

## Mac version
`Kefi-Buddy-Mac-AppleSilicon.zip` (M1 to M4) and `Kefi-Buddy-Mac-Intel.zip` are the same app packed for macOS (ad-hoc signed, not notarized). Attach both to the Release next to `Kefi-Buddy-Windows.zip`, keeping these exact names. On a Mac the website's download area offers both links.

## Notes
- Uploaded files (fonts, logos, outros) and all data stay inside each app/browser on that device. Different installs don't share data.
- On Android, Chrome's Install app (option 1) is the most reliable; the .apk can't save downloaded files from inside the app.

## Using the app
Everything happens on one page, `www/index.html`. There is no separate Media Hub.

**Clients**
- **New client** (top right, or in the empty state) asks for a name, a **description**, an icon and a colour, then creates the 8 folders in order. The description shows on the client card and at the top of its panel.
- **Change icon** (top left of each card) swaps only the client's icon image. Tap any folder tile to open the client panel; **Edit client** there changes name, description and icon, and has **Delete client**.
- With no clients, the page shows a "No clients yet" card. There are no sample clients.

**Folders (preview · edit · save · download)**
- Open a folder from the panel, or tap a tile on the card. It opens in **view mode** and is read-only.
- Tap any logo, outro, video, image, PDF, font, audio file or the guidance text for a full-screen **preview**. **Download** is in the top-right corner; use ‹ › to move between files.
- Tap **✎ Edit** to change guidance, links and files. Nothing is stored until **Save changes**; **Cancel** discards.

**Wallpaper**
- The client card is one large wallpaper area. **Add wallpaper** sets a background picture for that client. **Change** and **Remove** appear on it; tap the picture to preview or download it.

**Social links**
- The bottom of every client card has a row of social icons. Tap one to open its link in a new tab.
- Tap **Add social links** (or the **＋** after the icons) to add a name, a link and an icon image, or to remove one. Nothing is stored until **Save changes**. With no icon image, the first letter of the name is shown.

**Front-page layout**
- Scroll over the showcase to shuffle clients, or click a side card, use the dots, press ← →, or swipe sideways.
- **See more** reveals all 8 folders (Logo & Outro, Guidance, Projects and the other 5) beside a smaller wallpaper; **See less** collapses back to the large wallpaper.
- To change the colour theme, edit `--a1`, `--a2`, `--a3` at the top of the CSS in index.html.

## Online sync (shared by everyone)
1. Create a free project at supabase.com. In **SQL Editor** run `supabase-setup.sql`.
2. Copy **Project URL** and **anon public key** (Project Settings → API) into `www/cloud-config.js`.
3. Re-upload `www`. Clients, icons, wallpapers, social links, Drive links and uploaded files now save online and show for everyone using the link.
- Existing data on the first device that opens it is uploaded automatically. Offline edits sync when the connection returns.
- Anyone with the link can edit. Share it only with your team.

## Add to desktop / home screen
The **Add Kefi to your home screen** section at the bottom of the page installs the app (native prompt on Chrome/Edge/Android, step-by-step help on Safari/iPhone). It hides itself once installed.

## Sparkle remover presets (cloud)
Preset slots (typed values: Strength, Size, Shape, Nudge X, Nudge Y) and "Save settings" are stored in Supabase and shared by all users. No images are uploaded. Re-run `supabase-setup.sql` once to create the `kefi_presets` table (safe to run again).

## Who can edit (sign-in + permission)
- Everyone can **view**. Editing (clients, folders, wallpaper, icons, social links, Gemini presets) needs a signed-in email with edit permission.
- Only **kefinitesh@gmail.com** can give access and edit permission: sign in, tap the account button in the top bar, use **Give access**. Each email gets a unique username (name + a unique 2-digit number, e.g. `kefinitesh01`).
- Every edit shows its time and the **last 2 digits** of the username that edited last.

One-time Supabase setup (after uploading the new `www`):
1. SQL Editor: run the new `supabase-setup.sql` (whole file).
2. Authentication -> Providers: make sure **Email** is on.
3. Authentication -> Email Templates: in **Magic Link** and **Confirm signup**, add `{{ .Token }}` so the email shows the sign-in code.
4. Supabase's built-in email sender is heavily rate-limited; for a team add your own SMTP (Authentication -> SMTP Settings).
