const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL
).replace(/\/$/, "");

const AUTH_STORAGE_KEY = "smartdrop.auth.v1";
export const SESSION_EXPIRED_EVENT = "smartdrop:session-expired";

interface StoredTokens {
  access: string;
  refresh?: string;
}

let refreshInFlight: Promise<StoredTokens | null> | null = null;

type ApiMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

interface ApiRequestOptions {
  accessToken: string;
  method?: ApiMethod;
  body?: unknown;
  useStoredSession?: boolean;
  refreshSession?: boolean;
}

export class ApiRequestError extends Error {
  status: number;
  statusText: string;
  details: unknown;

  constructor(status: number, statusText: string, details: unknown) {
    super(formatApiError(status, statusText, details));
    this.name = "ApiRequestError";
    this.status = status;
    this.statusText = statusText;
    this.details = details;
  }
}

function readStoredTokens(): StoredTokens | null {
  try {
    const stored = JSON.parse(
      localStorage.getItem(AUTH_STORAGE_KEY) || "null",
    ) as { tokens?: StoredTokens } | null;
    return typeof stored?.tokens?.access === "string" ? stored.tokens : null;
  } catch {
    return null;
  }
}

function persistRefreshedTokens(tokens: StoredTokens) {
  const current = JSON.parse(
    localStorage.getItem(AUTH_STORAGE_KEY) || "{}",
  ) as Record<string, unknown>;
  localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify({ ...current, tokens }));
}

function expireStoredSession() {
  localStorage.removeItem(AUTH_STORAGE_KEY);
  window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
}

async function refreshStoredTokens(): Promise<StoredTokens | null> {
  const stored = readStoredTokens();
  if (!stored?.refresh) return null;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    const response = await fetch(`${API_BASE_URL}/api/token/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh: stored.refresh }),
    });

    if (response.status === 400 || response.status === 401) return null;
    if (!response.ok) {
      throw new Error(`Session refresh failed (${response.status}).`);
    }

    const payload = (await response.json()) as Partial<StoredTokens>;
    if (typeof payload.access !== "string" || !payload.access) {
      throw new Error("Session refresh returned no access token.");
    }

    const tokens: StoredTokens = {
      access: payload.access,
      refresh:
        typeof payload.refresh === "string" && payload.refresh
          ? payload.refresh
          : stored.refresh,
    };
    persistRefreshedTokens(tokens);
    return tokens;
  })().finally(() => {
    refreshInFlight = null;
  });

  return refreshInFlight;
}

function formatApiError(status: number, statusText: string, details: unknown): string {
  const fallback = `API request failed (${status} ${statusText}).`;
  if (typeof details === "string" && details.trim()) return details;
  if (!details || typeof details !== "object" || Array.isArray(details)) return fallback;

  const payload = details as Record<string, unknown>;
  const preferred = payload.detail ?? payload.message ?? payload.non_field_errors;
  if (typeof preferred === "string" && preferred.trim()) return preferred;
  if (Array.isArray(preferred)) {
    const messages = preferred.filter((item): item is string => typeof item === "string");
    if (messages.length) return messages.join(" ");
  }

  const messages = Object.entries(payload).flatMap(([field, value]) => {
    const values = Array.isArray(value) ? value : [value];
    return values
      .filter((item): item is string => typeof item === "string")
      .map((item) => `${field}: ${item}`);
  });
  return messages.length ? messages.join(" ") : fallback;
}

async function parseResponse(response: Response): Promise<unknown> {
  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get("Content-Type") ?? "";

  if (contentType.includes("application/json")) {
    return response.json();
  }

  return response.text();
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions,
): Promise<T> {
  const requestBody = options.body instanceof FormData
    ? options.body
    : options.body
      ? JSON.stringify(options.body)
      : undefined;
  const isMultipart = requestBody instanceof FormData;
  const send = (accessToken: string) =>
    fetch(`${API_BASE_URL}${path}`, {
      method: options.method ?? "GET",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        ...(isMultipart ? {} : { "Content-Type": "application/json" }),
      },
      body: requestBody,
    });

  const accessToken = options.useStoredSession === false
    ? options.accessToken
    : readStoredTokens()?.access ?? options.accessToken;
  let response = await send(accessToken);

  if (response.status === 401 && options.refreshSession !== false) {
    const refreshed = await refreshStoredTokens();
    if (!refreshed) {
      expireStoredSession();
    } else {
      response = await send(refreshed.access);
      if (response.status === 401) expireStoredSession();
    }
  }

  const parsedResponse = await parseResponse(response);

  if (!response.ok) {
    throw new ApiRequestError(
      response.status,
      response.statusText,
      parsedResponse,
    );
  }

  return parsedResponse as T;
}

export function apiGet<T>(path: string, accessToken: string): Promise<T> {
  return apiRequest<T>(path, {
    accessToken,
    method: "GET",
  });
}

export function apiPatch<T>(
  path: string,
  accessToken: string,
  body: unknown,
): Promise<T> {
  return apiRequest<T>(path, {
    accessToken,
    method: "PATCH",
    body,
  });
}

export function apiPost<T>(
  path: string,
  accessToken: string,
  body: unknown,
): Promise<T> {
  return apiRequest<T>(path, {
    accessToken,
    method: "POST",
    body,
  });
}
