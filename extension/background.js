const DEFAULT_API_BASE = "http://localhost:4000";

chrome.action.onClicked.addListener((tab) => {
  if (!tab.id) return;
  chrome.tabs.sendMessage(tab.id, { type: "outposthr:toggle" }, () => {
    void chrome.runtime.lastError;
  });
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message)
    .then((payload) => sendResponse({ ok: true, ...payload }))
    .catch((error) => {
      sendResponse({
        ok: false,
        message: error instanceof Error ? error.message : "OutpostHR request failed.",
      });
    });
  return true;
});

async function handleMessage(message) {
  if (!message || typeof message !== "object") {
    throw new Error("Unsupported OutpostHR extension message.");
  }

  if (message.type === "outposthr:get-api-base") {
    return { apiBase: await getApiBase() };
  }

  if (message.type === "outposthr:set-api-base") {
    const apiBase = normalizeApiBase(message.apiBase);
    await storageSet({ apiBase });
    return { apiBase };
  }

  if (message.type === "outposthr:api-json") {
    return { data: await apiJson(message.path, message.options || {}) };
  }

  if (message.type === "outposthr:api-binary") {
    return { data: await apiBinary(message.path, message.options || {}) };
  }

  if (message.type === "outposthr:download") {
    const file = await apiBinary(message.path, message.options || {});
    await downloadFile({
      url: file.dataUrl,
      filename: safeFilename(message.filename || file.filename || "resume.pdf"),
      saveAs: true,
    });
    return { filename: file.filename };
  }

  throw new Error("Unsupported OutpostHR extension message.");
}

async function getApiBase() {
  const result = await storageGet({ apiBase: DEFAULT_API_BASE });
  return normalizeApiBase(result.apiBase);
}

function storageGet(defaults) {
  return new Promise((resolve, reject) => {
    chrome.storage.sync.get(defaults, (result) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(result || defaults);
    });
  });
}

function storageSet(value) {
  return new Promise((resolve, reject) => {
    chrome.storage.sync.set(value, () => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve();
    });
  });
}

function downloadFile(options) {
  return new Promise((resolve, reject) => {
    chrome.downloads.download(options, (downloadId) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      resolve(downloadId);
    });
  });
}

function normalizeApiBase(value) {
  const apiBase = String(value || DEFAULT_API_BASE).trim().replace(/\/+$/, "");
  if (!/^https?:\/\//i.test(apiBase)) return DEFAULT_API_BASE;
  return apiBase;
}

async function apiJson(path, options) {
  const response = await fetch(await apiUrl(path), {
    ...options,
    credentials: "include",
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(errorMessage(payload, response.status));
  }
  return payload;
}

async function apiBinary(path, options) {
  const response = await fetch(await apiUrl(path), {
    ...options,
    credentials: "include",
    headers: {
      Accept: "application/pdf,image/png,application/octet-stream,*/*",
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(errorMessage(payload, response.status));
  }
  const contentType = response.headers.get("content-type") || "application/octet-stream";
  const filename = filenameFromContentDisposition(response.headers.get("content-disposition"));
  const buffer = await response.arrayBuffer();
  return {
    contentType,
    filename,
    dataUrl: `data:${contentType};base64,${arrayBufferToBase64(buffer)}`,
  };
}

async function apiUrl(path) {
  const apiBase = await getApiBase();
  return `${apiBase}${path}`;
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let index = 0; index < bytes.length; index += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize));
  }
  return btoa(binary);
}

function errorMessage(payload, status) {
  const detail = payload.detail || payload.error;
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  if (typeof payload.message === "string" && payload.message) return payload.message;
  return `OutpostHR API returned HTTP ${status}.`;
}

function filenameFromContentDisposition(value) {
  if (!value) return "";
  const encoded = value.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      return encoded;
    }
  }
  return value.match(/filename="([^"]+)"/i)?.[1] || value.match(/filename=([^;]+)/i)?.[1] || "";
}

function safeFilename(value) {
  const filename = String(value || "resume.pdf")
    .replace(/[\\/:*?"<>|]+/g, "-")
    .replace(/^\.+/, "")
    .trim();
  return filename || "resume.pdf";
}
