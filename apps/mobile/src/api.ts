import type { AssetDTO } from "./offline";

export const API_BASE = "/api/v1";
const SESSION_KEY = "inventory-session";

export interface Session {
  id: string;
  username: string;
  role: "admin" | "inspector" | "reviewer";
  token: string;
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export function readSession(): Session | null {
  const saved = localStorage.getItem(SESSION_KEY);
  if (!saved) return null;
  try { return JSON.parse(saved) as Session; }
  catch { return null; }
}

export function saveSession(session: Session | null) {
  if (session) localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  else localStorage.removeItem(SESSION_KEY);
}

async function request(path: string, token?: string, body?: unknown): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(API_BASE + path, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    throw new ApiError(0, "Локальный сервер недоступен. Проверьте подключение к Wi-Fi.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, data?.error?.message ?? "Локальный сервер не ответил на запрос.");
  }
  return response;
}

export async function api<T>(path: string, token?: string, body?: unknown): Promise<T> {
  return (await request(path, token, body)).json();
}

export async function loadPhoto(id: string, token: string): Promise<Blob> {
  return (await request(`/photos/${encodeURIComponent(id)}`, token)).blob();
}

export async function login(username: string, password: string): Promise<Session> {
  const { access_token } = await api<{ access_token: string }>("/auth/login", undefined, {
    username, password,
  });
  const user = await api<Omit<Session, "token">>("/me", access_token);
  return { ...user, token: access_token };
}

export function matchInSnapshot(assets: AssetDTO[], code: string) {
  return assets.filter((asset) =>
    code === asset.inventory_number || code === asset.serial_number,
  );
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : "Не удалось выполнить операцию.";
}
