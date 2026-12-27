const { contextBridge, ipcRenderer, webUtils } = require('electron')
contextBridge.exposeInMainWorld('converter', {
  ports: () => ipcRenderer.invoke('ports'),
  version: () => ipcRenderer.invoke('version'),
  choose: (id, memory) => ipcRenderer.invoke('choose', id, memory),
  save: id => ipcRenderer.invoke('save', id),
  drop: (id, file, memory) => ipcRenderer.send('drop', id, file ? webUtils.getPathForFile(file) : '', memory),
  stop: () => ipcRenderer.invoke('stop-conversion'),
  reveal: () => ipcRenderer.send('reveal'),
  onStatus: callback => ipcRenderer.on('status', (_, update) => callback(update)),
  update: {
    check: () => ipcRenderer.invoke('update-check'),
    install: () => ipcRenderer.invoke('update-install'),
    onProgress: callback => ipcRenderer.on('update-progress', (_, update) => callback(update))
  }
})
