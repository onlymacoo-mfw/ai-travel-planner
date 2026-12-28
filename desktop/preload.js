const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("desktop", {
  isDesktop: true,
  platform: process.platform,
  appVersion: process.env.ATP_APP_VERSION || "1.0.0",
  openExternal: (url) => ipcRenderer.invoke("atp:open-external", String(url || "")),
});
