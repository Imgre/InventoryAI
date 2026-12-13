import { Capacitor } from "@capacitor/core";
import type { AssetDTO } from "./offline";

const API_PREFIX = "/api/v1";
const SESSION_KEY = "inventory-session";
const SERVER_KEY = "inventory-server";
export const isAndroidApp = Capacitor.getPlatform() === "android";

export function savedServer() {
  return isAndroidApp ? localStorage.getItem(SERVER_KEY) ?? "" : "";
}

export function getApiBase() {
  return savedServer() + API_PREFIX;
}

function parseServer(address: string) {
  const input = address.trim();
  let url: URL;
  try {
    url = new URL(input.includes("://") ? input : `http://${input}`);
  } catch {
    throw new Error("Укажите адрес локального сервера из PowerShell.");
  }
  const localIPv4 = /^(?:10\.\d+|192\.168|172\.(?:1[6-9]|2[0-9]|3[01]))\.\d+\.\d+$/;
  if (
    url.protocol !== "http:" || !localIPv4.test(url.hostname) ||
    url.username || url.password || url.pathname !== "/" || url.search || url.hash
  ) {
    throw new Error("Нужен локальный HTTP-адрес ноутбука, например http://192.168.1.10:18080.");
  }
  if (!url.port) url.port = "18080";
  return url.origin;
}

export interface Session {
  id: string;
  username: string;
  role: "admin" | "registry_reader" | "registry_editor" | "inspector" | "reviewer";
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

async function request(
  path: string, token?: string, body?: unknown, base = getApiBase(),
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(base + path, {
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

export async function login(username: string, password: string, address = ""): Promise<Session> {
  const server = isAndroidApp ? parseServer(address) : "";
  const base = server + API_PREFIX;
  const response = await request("/auth/login", undefined, { username, password }, base);
  const { access_token } = await response.json() as { access_token: string };
  const profile = await request("/me", access_token, undefined, base);
  const user = await profile.json() as Omit<Session, "token">;
  if (isAndroidApp) localStorage.setItem(SERVER_KEY, server);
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
