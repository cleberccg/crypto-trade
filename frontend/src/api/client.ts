const API_BASE_URL = import.meta.env.VITE_RESEARCH_MODE === "1" ? (import.meta.env.VITE_RESEARCH_API_URL ?? "http://127.0.0.1:8010/api/v2") : (import.meta.env.VITE_API_BASE_URL ?? "/api/v1");
export const simulatedDataEnabled = import.meta.env.VITE_SIMULATED_DATA === "1";
const mockSections = ["/jobs", "/timeline", "/notifications", "/scheduler", "/research", "/scanner", "/dashboard/status", "/execution", "/execution-metrics", "/next-phase"];
const apiPath = (path: string) => simulatedDataEnabled && mockSections.some(prefix => path === prefix || path.startsWith(`${prefix}/`) || path.startsWith(`${prefix}?`)) ? `/mock${path}` : path;
const TOKEN_STORAGE_KEY = "dashboard_auth_token";
const ROLE_STORAGE_KEY = "dashboard_auth_role";
export const AUTH_REQUIRED_EVENT = "dashboard:auth-required";

// Invalidate legacy persistent sessions during migration.
localStorage.removeItem(TOKEN_STORAGE_KEY);
localStorage.removeItem(ROLE_STORAGE_KEY);
let token: string | null = sessionStorage.getItem(TOKEN_STORAGE_KEY);
let role: string | null = sessionStorage.getItem(ROLE_STORAGE_KEY);

export const setToken = (newToken: string | null) => {
  token = newToken;
  if (newToken) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, newToken);
  } else {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
};

export const setRole = (newRole: string | null) => {
  role = newRole;
  if (newRole) {
    sessionStorage.setItem(ROLE_STORAGE_KEY, newRole);
  } else {
    sessionStorage.removeItem(ROLE_STORAGE_KEY);
  }
};

export const getRole = (): string | null => role;

export const isAuthenticated = (): boolean => Boolean(token);

export const clearAuth = (): void => {
  setToken(null);
  setRole(null);
};

function handleUnauthorized(): void {
  clearAuth();
  window.dispatchEvent(new Event(AUTH_REQUIRED_EVENT));
}

export const getApiBaseUrl = (): string => API_BASE_URL;

export const getAuthHeaders = (): Record<string, string> => {
  return token ? { Authorization: `Bearer ${token}` } : {};
};

export async function apiGet<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${apiPath(path)}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined
  });
  if (response.status === 401) {
    handleUnauthorized();
  }
  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${apiPath(path)}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify(body)
  });
  if (response.status === 401) {
    handleUnauthorized();
  }
  if (!response.ok) {
    const errorBody = await response.json().catch(() => null);
    throw new Error(typeof errorBody?.detail === "string" ? errorBody.detail : `Request failed: ${response.status}`);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${apiPath(path)}`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify(body)
  });
  if (response.status === 401) {
    handleUnauthorized();
  }
  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export async function logout(): Promise<void> {
  try {
    if (token) await apiPost<void>("/auth/logout", {});
  } finally {
    clearAuth();
  }
}

export async function openAuthenticatedSocket(path: string): Promise<WebSocket> {
  const { ticket } = await apiPost<{ ticket: string }>("/auth/ws-ticket", { path });
  const url = new URL(`${API_BASE_URL}${path}`, window.location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(url.toString(), ["cryptotrade.v1", `ticket.${ticket}`]);
  socket.addEventListener("close", event => {
    if (event.code === 1008) handleUnauthorized();
  });
  return socket;
}
