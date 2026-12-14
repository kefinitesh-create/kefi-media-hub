const { app, BrowserWindow, shell, Menu, Tray, screen, ipcMain, nativeImage } = require('electron');
const path = require('path');
const fs = require('fs');

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) app.quit();

/* The Hub window opens the live website, so website updates show in the app without a new installer.
   If the site cannot be reached (offline, or an error page), the copy packed inside the app is used. */
const HUB_URL = 'https://kefinitesh-create.github.io/kefi-media-hub/';
const localHub = () => path.join(__dirname, 'www', 'index.html');
const winSize = () => Math.round((cfg.size || 100) + 24); // buddy window = character + a little room
let hub = null, buddy = null, tray = null, cfg = {}, wheelPrev = null;

/* ---------- tiny settings file (buddy position, start-with-computer) ---------- */
const cfgFile = () => path.join(app.getPath('userData'), 'buddy.json');
const loadCfg = () => { try { cfg = JSON.parse(fs.readFileSync(cfgFile(), 'utf8')); } catch (e) { cfg = {}; } };
let saveT = null;
const saveCfg = () => { clearTimeout(saveT); saveT = setTimeout(() => { try { fs.writeFileSync(cfgFile(), JSON.stringify(cfg)); } catch (e) {} }, 300); };
const applyLogin = () => {
  if (!app.isPackaged) return; // only for the installed app
  try { app.setLoginItemSettings({ openAtLogin: !!cfg.login, args: ['--hidden'] }); } catch (e) {}
};

/* ---------- main Kefi Media Hub window ---------- */
function gotoSection(id) {
  if (!hub || hub.isDestroyed()) return;
  const ok = ['work', 'sparkle', 'savetube', 'wc'];
  let js = '';
  if (id === 'home') js = 'scrollTo({top:0,behavior:"smooth"})';
  else if (ok.includes(id)) js = 'var e=document.getElementById(' + JSON.stringify(id) + ');if(e)e.scrollIntoView({behavior:"smooth"})';
  if (js) hub.webContents.executeJavaScript('(function(){' + js + '})()').catch(() => {});
}
function openHub(target) {
  const t = typeof target === 'string' ? target : '';
  if (hub && !hub.isDestroyed()) { if (hub.isMinimized()) hub.restore(); hub.show(); hub.focus(); gotoSection(t); return; }
  hub = new BrowserWindow({
    width: 1100, height: 800, minWidth: 380, minHeight: 560,
    backgroundColor: '#000000', title: 'Kefi Media Hub',
    icon: path.join(__dirname, 'build', 'icon.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true }
  });
  hub.webContents.on('did-fail-load', (e, code, desc, url, isMain) => {
    if (isMain && code !== -3 && hub && !hub.isDestroyed() && String(url).startsWith(HUB_URL)) hub.loadFile(localHub());
  });
  hub.webContents.on('did-navigate', (e, url, status) => {
    if (status >= 400 && hub && !hub.isDestroyed() && String(url).startsWith(HUB_URL)) hub.loadFile(localHub());
  });
  hub.loadURL(HUB_URL);
  hub.webContents.once('did-finish-load', () => setTimeout(() => gotoSection(t), 700));
  // external links open in the normal browser
  hub.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; });
  hub.webContents.on('will-navigate', (e, url) => { if (!url.startsWith('file://') && !url.startsWith(HUB_URL)) { e.preventDefault(); shell.openExternal(url); } });
  hub.on('closed', () => { hub = null; }); // closing the Hub keeps the buddy running
}

/* ---------- floating Kefi buddy (always on top of other apps) ---------- */
function buildMenu() {
  return Menu.buildFromTemplate([
    { label: 'Open Kefi Media Hub', click: openHub },
    { label: (buddy && buddy.isVisible()) ? 'Remove Kefi buddy from desktop' : 'Add Kefi buddy to desktop', click: toggleBuddy },
    { label: 'Start with my computer', type: 'checkbox', checked: !!cfg.login,
      click: (i) => { cfg.login = i.checked; saveCfg(); applyLogin(); } },
    { type: 'separator' },
    { label: 'Quit Kefi', click: () => app.quit() }
  ]);
}
function toggleBuddy() {
  if (!buddy) return;
  if (buddy.isVisible()) buddy.hide(); else buddy.showInactive();
  cfg.buddyOn = buddy.isVisible(); saveCfg();
  if (tray) tray.setContextMenu(buildMenu());
}
function createBuddy() {
  const wa = screen.getPrimaryDisplay().workArea, BW = winSize(), BH = BW;
  let x = cfg.x, y = cfg.y;
  const ok = typeof x === 'number' && typeof y === 'number' && screen.getAllDisplays().some(d =>
    x >= d.bounds.x && x < d.bounds.x + d.bounds.width - 40 && y >= d.bounds.y && y < d.bounds.y + d.bounds.height - 40);
  if (!ok) { x = wa.x + wa.width - BW - 24; y = wa.y + wa.height - BH - 24; }
  buddy = new BrowserWindow({
    width: BW, height: BH, x, y,
    transparent: true, frame: false, resizable: false, hasShadow: false,
    skipTaskbar: true, alwaysOnTop: true, focusable: false, show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true }
  });
  buddy.setAlwaysOnTop(true, 'screen-saver');
  buddy.setVisibleOnAllWorkspaces(true);
  buddy.loadFile(path.join(__dirname, 'www', 'buddy.html'));
  buddy.once('ready-to-show', () => { if (cfg.buddyOn) buddy.showInactive(); }); // only after the user adds it
}
ipcMain.on('buddy:open', openHub);
ipcMain.on('buddy:menu', () => { if (buddy) buildMenu().popup({ window: buddy }); });
ipcMain.on('buddy:move', (e, dx, dy) => {
  if (!buddy) return;
  const b = buddy.getBounds();
  buddy.setBounds({ x: b.x + Math.round(dx), y: b.y + Math.round(dy), width: b.width, height: b.height });
});
function resizeBuddy() {
  if (!buddy || wheelPrev) return;
  const n = winSize(), b = buddy.getBounds(), wa = screen.getDisplayMatching(b).workArea;
  let x = b.x + Math.round((b.width - n) / 2), y = b.y + b.height - n; // grow/shrink from the bottom centre
  x = Math.min(Math.max(x, wa.x), wa.x + wa.width - n); y = Math.min(Math.max(y, wa.y), wa.y + wa.height - n);
  buddy.setResizable(true); buddy.setBounds({ x, y, width: n, height: n }); buddy.setResizable(false);
  cfg.x = x; cfg.y = y;
}
ipcMain.handle('buddy:get', () => ({ size: cfg.size || 100, rm: cfg.rm !== false, raw: cfg.raw || '', on: !!(buddy && buddy.isVisible()) }));
ipcMain.handle('buddy:toggle', () => { toggleBuddy(); return !!(buddy && buddy.isVisible()); });
ipcMain.on('buddy:set', (e, p) => {
  if (!p || typeof p !== 'object') return;
  const out = {};
  if (typeof p.size === 'number') { cfg.size = Math.max(60, Math.min(300, Math.round(p.size))); out.size = cfg.size; }
  if ('rm' in p) { cfg.rm = !!p.rm; out.rm = cfg.rm; }
  if ('raw' in p) { cfg.raw = (typeof p.raw === 'string' && p.raw.startsWith('data:image/') && p.raw.length < 3e6) ? p.raw : ''; out.raw = cfg.raw; }
  saveCfg(); resizeBuddy();
  if (buddy) buddy.webContents.send('buddy:settings', out);
});
ipcMain.on('buddy:goto', (e, id) => openHub(typeof id === 'string' ? id : ''));
ipcMain.on('buddy:wheel', (e, open, n) => {
  if (!buddy) return;
  buddy.setResizable(true);
  if (open) {
    if (!wheelPrev) wheelPrev = buddy.getBounds();
    const p = wheelPrev, wa = screen.getDisplayMatching(p).workArea;
    n = Math.max(200, Math.min(700, Math.round(+n || 0)));
    let x = Math.round(p.x + p.width / 2 - n / 2), y = Math.round(p.y + p.height / 2 - n / 2);
    x = Math.min(Math.max(x, wa.x), wa.x + wa.width - n); y = Math.min(Math.max(y, wa.y), wa.y + wa.height - n);
    buddy.setBounds({ x, y, width: n, height: n });
  } else if (wheelPrev) {
    buddy.setBounds(wheelPrev); wheelPrev = null;
    resizeBuddy();
  }
  buddy.setResizable(false);
});
ipcMain.on('buddy:done', () => { if (!buddy) return; const b = buddy.getBounds(); cfg.x = b.x; cfg.y = b.y; saveCfg(); });

function createTray() {
  try {
    const img = nativeImage.createFromPath(path.join(__dirname, 'build', 'icon.png')).resize({ width: 18, height: 18 });
    tray = new Tray(img);
    tray.setToolTip('Kefi Media Hub');
    tray.setContextMenu(buildMenu());
    tray.on('click', openHub);
  } catch (e) {}
}

/* ---------- app lifecycle ---------- */
app.whenReady().then(() => {
  if (!gotLock) return;
  if (process.platform !== 'darwin') Menu.setApplicationMenu(null);
  loadCfg();
  if (cfg.buddyOn === undefined) cfg.buddyOn = (typeof cfg.x === 'number'); // people who already had the buddy keep it; new installs start without it
  if (cfg.login === undefined) { cfg.login = true; saveCfg(); } // start with the computer by default
  applyLogin();
  createBuddy();
  createTray();
  const atLogin = process.argv.includes('--hidden') || (app.getLoginItemSettings().wasOpenedAtLogin);
  if (!atLogin) openHub(); // started by the computer -> only the buddy appears
  app.on('activate', openHub);
});
app.on('second-instance', openHub);
app.on('window-all-closed', () => { /* keep running: the buddy and tray stay */ });
