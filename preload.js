const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('kefiBuddy', {
  open: () => ipcRenderer.send('buddy:open'),
  menu: () => ipcRenderer.send('buddy:menu'),
  move: (dx, dy) => ipcRenderer.send('buddy:move', dx, dy),
  done: () => ipcRenderer.send('buddy:done'),
  wheel: (o, n) => ipcRenderer.send('buddy:wheel', o, n),
  goto: (id) => ipcRenderer.send('buddy:goto', id),
  get: () => ipcRenderer.invoke('buddy:get'),
  set: (p) => ipcRenderer.send('buddy:set', p),
  toggle: () => ipcRenderer.invoke('buddy:toggle'),
  onSettings: (cb) => ipcRenderer.on('buddy:settings', (_e, s) => cb(s))
});
