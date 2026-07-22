const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:4000").replace(/\/$/, "");

function apiUrl(path) {
  return `${API_URL}${path}`;
}

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request(path, options = {}) {
  const { timeoutMs = 0, ...fetchOptions } = options;
  const timeoutController = timeoutMs > 0 ? new AbortController() : null;
  const timeout = timeoutController
    ? setTimeout(() => timeoutController.abort(), timeoutMs)
    : null;
  const hasFormBody = typeof FormData !== "undefined" && fetchOptions.body instanceof FormData;

  try {
    const response = await fetch(apiUrl(path), {
      ...fetchOptions,
      credentials: "include",
      cache: "no-store",
      signal: timeoutController?.signal || fetchOptions.signal,
      headers: {
        Accept: "application/json",
        ...(fetchOptions.body && !hasFormBody ? { "Content-Type": "application/json" } : {}),
        ...fetchOptions.headers,
      },
    });

    if (response.status === 204) return null;

    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = payload.detail || payload.error;
      const message =
        (typeof detail === "object" && detail?.message) ||
        (typeof detail === "string" && detail) ||
        payload.message ||
        "The API request failed.";
      throw new ApiError(message, response.status, detail?.code || payload.code);
    }
    return payload;
  } catch (error) {
    if (timeoutController?.signal.aborted) {
      throw new ApiError(
        "The request timed out. Check that the OutpostHR backend is running and try again.",
        0,
        "request_timeout",
      );
    }
    throw error;
  } finally {
    if (timeout) clearTimeout(timeout);
  }
}

async function requestBlob(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    ...options,
    credentials: "include",
    headers: {
      Accept: "application/pdf,application/octet-stream,*/*",
      ...options.headers,
    },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload.detail || payload.error;
    const message =
      (typeof detail === "object" && detail?.message) ||
      (typeof detail === "string" && detail) ||
      payload.message ||
      "The resume request failed.";
    throw new ApiError(message, response.status, detail?.code || payload.code);
  }
  return {
    blob: await response.blob(),
    contentType: response.headers.get("content-type") || "application/octet-stream",
    filename: filenameFromContentDisposition(response.headers.get("content-disposition")),
  };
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

function body(value) {
  return JSON.stringify(value);
}

export const outpostHrApi = {
  workspace: () => request("/api/v1/outposthr/workspace"),
  jobs: () => request("/api/v1/outposthr/jobs"),
  candidates: (jobId) => request(`/api/v1/outposthr/jobs/${encodeURIComponent(jobId)}/candidates`),
  scoreJob: (jobId) =>
    request(`/api/v1/outposthr/jobs/${encodeURIComponent(jobId)}/score`, {
      method: "POST",
      timeoutMs: 180000,
    }),
  resume: (applicationId) =>
    requestBlob(`/api/v1/outposthr/applications/${encodeURIComponent(applicationId)}/resume`),
  resumePages: (applicationId) =>
    request(`/api/v1/outposthr/applications/${encodeURIComponent(applicationId)}/resume/pages`),
  resumePage: (applicationId, pageNumber) =>
    requestBlob(
      `/api/v1/outposthr/applications/${encodeURIComponent(applicationId)}/resume/pages/${encodeURIComponent(pageNumber)}`,
      { headers: { Accept: "image/png,*/*" } },
    ),
  resumeDownload: (applicationId) =>
    requestBlob(`/api/v1/outposthr/applications/${encodeURIComponent(applicationId)}/resume/download`),
  draftWriteback: (draft) =>
    request("/api/v1/outposthr/writebacks/drafts", {
      method: "POST",
      body: body(draft),
    }),
};
