const API_ORIGIN = "http://127.0.0.1:8000";
const SOCKET_ORIGIN = "ws://127.0.0.1:8000";
const PAGE_WAIT_MS = 2500;
let enabled = false;
let apiKey = "";
let working = false;
let socket = null;
let reconnectTimer = null;
let reconnectDelay = 1000;
let processed = 0;
let lastMessage = "Agente desactivado";

function setMessage(message) {
  lastMessage = message;
  chrome.runtime.sendMessage({ type: "stateChanged" }, () => void chrome.runtime.lastError);
}

function storageGet(keys) {
  return new Promise((resolve) => chrome.storage.local.get(keys, resolve));
}

function storageSet(items) {
  return new Promise((resolve) => chrome.storage.local.set(items, resolve));
}

async function apiRequest(path, method = "GET", data = null) {
  const headers = {};
  if (apiKey) headers["X-API-Key"] = apiKey;
  if (data !== null) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API_ORIGIN}${path}`, {
    method,
    headers,
    body: data === null ? undefined : JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
  return result;
}

function createTab(url) {
  return new Promise((resolve, reject) => {
    chrome.tabs.create({ url, active: false }, (tab) => {
      if (chrome.runtime.lastError) reject(new Error(chrome.runtime.lastError.message));
      else resolve(tab);
    });
  });
}

function waitForTab(tabId, timeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    let done = false;
    const timeout = setTimeout(() => finish(new Error("La pestaña tardó demasiado en cargar")), timeoutMs);
    function finish(error) {
      if (done) return;
      done = true;
      clearTimeout(timeout);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      chrome.tabs.onRemoved.removeListener(onRemoved);
      if (error) reject(error);
      else resolve();
    }
    function onUpdated(updatedId, changeInfo) {
      if (updatedId === tabId && changeInfo.status === "complete") finish();
    }
    function onRemoved(removedId) {
      if (removedId === tabId) finish(new Error("La pestaña fue cerrada"));
    }
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.onRemoved.addListener(onRemoved);
    chrome.tabs.get(tabId, (tab) => {
      if (chrome.runtime.lastError) finish(new Error(chrome.runtime.lastError.message));
      else if (tab.status === "complete") finish();
    });
  });
}

function captureTab(tabId) {
  return new Promise((resolve, reject) => {
    chrome.tabs.executeScript(tabId, {
      code: "({url:location.href,html:document.documentElement.outerHTML})"
    }, (results) => {
      if (chrome.runtime.lastError) reject(new Error(chrome.runtime.lastError.message));
      else if (!results || !results[0] || !results[0].html) reject(new Error("No se pudo leer el DOM"));
      else resolve(results[0]);
    });
  });
}

async function captureJob(url) {
  const tab = await createTab(url);
  try {
    await waitForTab(tab.id);
    await new Promise((resolve) => setTimeout(resolve, PAGE_WAIT_MS));
    const documentData = await captureTab(tab.id);
    const requested = new URL(url);
    const actual = new URL(documentData.url);
    if (actual.hostname !== requested.hostname) {
      throw new Error(`La página redirigió a otro dominio: ${actual.hostname}`);
    }
    if (new TextEncoder().encode(documentData.html).length > 8 * 1024 * 1024) {
      throw new Error("El HTML supera los 8 MiB");
    }
    return documentData.html;
  } finally {
    chrome.tabs.remove(tab.id, () => void chrome.runtime.lastError);
  }
}

function socketSend(message) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify(message));
  }
}

async function processJob(job) {
  if (working) return;
  working = true;
  setMessage(`Leyendo: ${job.url}`);
  try {
    let result;
    try {
      result = { url: job.url, leaseToken: job.leaseToken, html: await captureJob(job.url) };
    } catch (error) {
      result = { url: job.url, leaseToken: job.leaseToken, error: String(error.message || error) };
    }
    const saved = await apiRequest("/extension/result", "POST", result);
    processed += 1;
    setMessage(`${saved.status}: ${job.url}`);
  } catch (error) {
    setMessage(`Error al guardar: ${error.message}`);
  } finally {
    working = false;
    socketSend({ type: "ready" });
  }
}

function scheduleReconnect() {
  if (!enabled || reconnectTimer) return;
  const delay = reconnectDelay;
  reconnectDelay = Math.min(reconnectDelay * 2, 30000);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectSocket();
  }, delay);
}

function disconnectSocket() {
  clearTimeout(reconnectTimer);
  reconnectTimer = null;
  if (socket) {
    const previous = socket;
    socket = null;
    previous.close();
  }
}

function connectSocket() {
  if (!enabled || socket) return;
  const suffix = apiKey ? `?key=${encodeURIComponent(apiKey)}` : "";
  const connection = new WebSocket(`${SOCKET_ORIGIN}/ws/extension${suffix}`);
  socket = connection;
  setMessage("Conectando a Python por WebSocket...");
  connection.onopen = () => {
    if (socket !== connection) return;
    reconnectDelay = 1000;
    setMessage("Conectado. Esperando trabajos por evento.");
    if (!working) socketSend({ type: "ready" });
  };
  connection.onmessage = (event) => {
    if (socket !== connection) return;
    try {
      const message = JSON.parse(event.data);
      if (message.type === "job") {
        processJob(message.job);
      } else if (message.type === "idle" && !working) {
        setMessage(`En espera · ${processed} noticia(s) procesada(s)`);
      }
    } catch (error) {
      setMessage(`Mensaje inválido: ${error.message}`);
    }
  };
  connection.onerror = () => setMessage("Error WebSocket; esperando reconexión.");
  connection.onclose = () => {
    if (socket !== connection) return;
    socket = null;
    if (enabled) {
      setMessage("Desconectado; reconectando si hay un fallo de conexión.");
      scheduleReconnect();
    }
  };
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (message.type === "getState") {
    reply({
      enabled,
      working,
      processed,
      lastMessage,
      connected: Boolean(socket && socket.readyState === WebSocket.OPEN),
      apiKeyConfigured: Boolean(apiKey)
    });
    return;
  }
  if (message.type === "setEnabled") {
    (async () => {
      enabled = Boolean(message.enabled);
      apiKey = String(message.apiKey || "");
      await storageSet({ enabled, apiKey });
      disconnectSocket();
      setMessage(enabled ? "Conectando con la cola..." : "Agente desactivado");
      if (enabled) connectSocket();
      reply({ enabled });
    })().catch((error) => reply({ error: error.message }));
    return true;
  }
  if (message.type === "extractActive") {
    (async () => {
      const tabs = await new Promise((resolve) => chrome.tabs.query({ active: true, currentWindow: true }, resolve));
      if (!tabs[0] || !/^https?:/.test(tabs[0].url || "")) throw new Error("Abre una noticia antes de extraer");
      const captured = await captureTab(tabs[0].id);
      return apiRequest("/extract/html", "POST", captured);
    })().then((result) => reply({ result })).catch((error) => reply({ error: error.message }));
    return true;
  }
});

storageGet(["enabled", "apiKey"]).then((saved) => {
  enabled = Boolean(saved.enabled);
  apiKey = String(saved.apiKey || "");
  if (enabled) connectSocket();
});
