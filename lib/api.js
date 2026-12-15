const RAW_API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "";
const API_BASE = RAW_API_BASE.replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, status = 0, code = "request_failed") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function extractErrorMessage(payload, status) {
  if (payload && typeof payload === "object") {
    if (payload.error && typeof payload.error.message === "string") {
      return payload.error.message;
    }
    if (typeof payload.message === "string") {
      return payload.message;
    }
    if (typeof payload.detail === "string") {
      return payload.detail;
    }
    if (Array.isArray(payload.detail) && payload.detail.length > 0) {
      return payload.detail
        .map((item) => item?.msg)
        .filter(Boolean)
        .join("；");
    }
  }
  return status ? `请求失败（HTTP ${status}）` : "网络请求失败";
}

export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body,
    timeoutMs = 15000,
    signal,
    headers: customHeaders,
    ...rest
  } = options;
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  const abortFromCaller = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", abortFromCaller, { once: true });
  }
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...rest,
      method,
      credentials: "include",
      signal: controller.signal,
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(customHeaders ?? {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      throw new ApiError(
        extractErrorMessage(payload, response.status),
        response.status,
        payload?.error?.code ?? payload?.code ?? "request_failed",
      );
    }
    return response;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error?.name === "AbortError") {
      throw new ApiError("请求超时或已取消，请稍后重试", 0, "timeout");
    }
    throw new ApiError("网络连接失败，请检查服务状态", 0, "network_error");
  } finally {
    window.clearTimeout(timeoutId);
    if (signal) signal.removeEventListener("abort", abortFromCaller);
  }
}

export async function apiJson(path, options = {}) {
  const response = await apiRequest(path, options);
  if (response.status === 204) return null;
  return response.json();
}

function filenameFromDisposition(header, fallback) {
  if (!header) return fallback;
  const match = header.match(/filename="?([^";]+)"?/i);
  return match ? match[1] : fallback;
}

export async function apiDownload(path, fallbackName) {
  const response = await apiRequest(path, { timeoutMs: 30000 });
  const blob = await response.blob();
  const filename = filenameFromDisposition(
    response.headers.get("content-disposition"),
    fallbackName,
  );
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
