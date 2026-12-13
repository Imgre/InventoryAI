import "fake-indexeddb/auto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { deleteOfflineDatabase } from "./database";
import { OfflineStore } from "./outbox";
import { OfflineSyncEngine, readOfflineQueueStatus } from "./sync";
import type { EnqueueCaptureInput, EnqueueEventInput } from "./types";

const DB_NAME = "inventory-photoverify-sync-test";
const ASSIGNMENT_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a001";
const CAPTURE_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a005";
const EVENT_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a006";
const SERVER_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a007";
const API_BASE_URL = "https://inventory.example/api/v1";
const ACCESS_TOKEN = "test-access-token";
const FIXED_NOW = new Date("2026-11-30T12:00:00.000Z");

function captureInput(
  overrides: Partial<EnqueueCaptureInput> = {},
): EnqueueCaptureInput {
  return {
    assignment_id: ASSIGNMENT_ID,
    client_capture_id: CAPTURE_ID,
    file: new Blob(["photo-bytes"], { type: "image/jpeg" }),
    captured_at_client: "2026-11-30T11:58:00Z",
    latitude: 52.1,
    longitude: 5.1,
    accuracy_m: 12,
    ...overrides,
  };
}

function eventInput(): EnqueueEventInput {
  return {
    event_kind: "scan",
    assignment_id: ASSIGNMENT_ID,
    client_event_id: EVENT_ID,
    payload: {
      assignment_id: ASSIGNMENT_ID,
      client_event_id: EVENT_ID,
      created_at_client: "2026-11-30T11:59:00Z",
      capture_id: null,
      code: "INV-204-01",
      code_type: "barcode",
    },
    capture_client_ids: [CAPTURE_ID],
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function receipt(overrides: Record<string, unknown> = {}) {
  return {
    id: SERVER_ID,
    client_capture_id: CAPTURE_ID,
    assignment_id: ASSIGNMENT_ID,
    sha256: "dac6f451810bc38390a3b6e278d686b332a77cf21b2ea95145ad73722b77035d",
    received_at_server: "2026-11-30T12:00:01Z",
    status: "queued",
    ...overrides,
  };
}

function createEngine(
  store: OfflineStore,
  fetcher: typeof fetch,
  overrides: Partial<ConstructorParameters<typeof OfflineSyncEngine>[1]> = {},
) {
  return new OfflineSyncEngine(store, {
    apiBaseUrl: API_BASE_URL,
    getAccessToken: () => ACCESS_TOKEN,
    fetcher,
    now: () => new Date(FIXED_NOW),
    random: () => 0.5,
    retryBaseMs: 1_000,
    retryMaxMs: 10_000,
    requestTimeoutMs: 10_000,
    staleUploadMs: 20_000,
    ...overrides,
  });
}

describe("OfflineSyncEngine", () => {
  let store: OfflineStore;

  beforeEach(async () => {
    await deleteOfflineDatabase(DB_NAME);
    store = await OfflineStore.open(DB_NAME);
  });

  afterEach(async () => {
    store.close();
    await deleteOfflineDatabase(DB_NAME);
    vi.restoreAllMocks();
  });

  it("recognizes an empty or fully uploaded queue without probing the server", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const engine = createEngine(store, fetcher);
    expect((await engine.syncOnce()).state).toBe("idle");

    await store.enqueueCapture(captureInput());
    await store.transitionCapture(CAPTURE_ID, { status: "uploading" });
    await store.transitionCapture(CAPTURE_ID, { status: "uploaded", server_id: SERVER_ID });

    expect((await engine.syncOnce()).state).toBe("completed");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("uploads a photo as multipart and saves the server receipt", async () => {
    await store.enqueueCapture(captureInput());
    const calls: Array<{ url: string; init: RequestInit }> = [];
    const fetcher: typeof fetch = async (input, init = {}) => {
      const url = String(input);
      calls.push({ url, init });
      if (url.endsWith("/health")) return jsonResponse({ status: "ok" });
      return jsonResponse(receipt(), 201);
    };

    const result = await createEngine(store, fetcher).syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);
    const upload = calls.find((call) => call.url.endsWith("/captures"));
    const form = upload?.init.body as FormData;

    expect(result).toMatchObject({
      state: "completed",
      uploadedCaptures: 1,
      retryingCaptures: 0,
      permanentFailures: 0,
    });
    expect(calls.map((call) => call.url)).toEqual([
      `${API_BASE_URL}/health`,
      `${API_BASE_URL}/captures`,
    ]);
    expect(upload?.init.method).toBe("POST");
    expect((upload?.init.headers as Record<string, string>).Authorization)
      .toBe(`Bearer ${ACCESS_TOKEN}`);
    expect((upload?.init.headers as Record<string, string>)?.["Content-Type"])
      .toBeUndefined();
    expect(form.get("assignment_id")).toBe(ASSIGNMENT_ID);
    expect(form.get("client_capture_id")).toBe(CAPTURE_ID);
    expect(form.get("sha256")).toBe(saved?.sha256);
    expect(form.get("captured_at_client")).toBe("2026-11-30T11:58:00Z");
    expect(form.get("latitude")).toBe("52.1");
    expect(form.get("longitude")).toBe("5.1");
    expect(form.get("accuracy_m")).toBe("12");
    expect(form.get("file")).toBeInstanceOf(File);
    expect(saved).toMatchObject({ status: "uploaded", server_capture_id: SERVER_ID });
  });

  it.each([true, false])("validates finding receipts before removing from queue (%s)", async (valid) => {
    const payload = {
      assignment_id: ASSIGNMENT_ID, client_event_id: EVENT_ID, created_at_client: null,
      capture_id: null, asset_id: null, kind: "extra" as const, comment: "Chair",
    };
    await store.enqueueEvent({ event_kind: "finding", assignment_id: ASSIGNMENT_ID, client_event_id: EVENT_ID, payload });
    const fetcher = vi.fn<typeof fetch>(async (url, init) => {
      if (String(url).endsWith("/health")) return jsonResponse({ status: "ok" });
      expect(String(url)).toBe(API_BASE_URL + "/findings");
      expect(JSON.parse(String(init?.body))).toEqual(payload);
      return jsonResponse({ id: SERVER_ID, client_event_id: valid ? EVENT_ID : CAPTURE_ID,
        assignment_id: ASSIGNMENT_ID, created_at_server: FIXED_NOW.toISOString() });
    });
    await createEngine(store, fetcher).syncOnce();
    expect((await store.getEvent(EVENT_ID))?.status).toBe(valid ? "uploaded" : "failed_retryable");
  });

  it("saves a scan receipt and maps the uploaded photo ID into the scan", async () => {
    await store.enqueueCapture(captureInput());
    await store.enqueueEvent(eventInput());
    const fetcher = vi.fn<typeof fetch>(async (input, init) => {
      if (String(input).endsWith("/health")) return jsonResponse({ status: "ok" });
      if (String(input).endsWith("/captures")) return jsonResponse(receipt(), 201);
      expect(String(input)).toBe(`${API_BASE_URL}/observations/scans`);
      expect(JSON.parse(String(init?.body))).toMatchObject({
        client_event_id: EVENT_ID, capture_id: SERVER_ID, code_type: "barcode",
      });
      return jsonResponse({
        id: SERVER_ID, client_event_id: EVENT_ID, assignment_id: ASSIGNMENT_ID,
        created_at_server: FIXED_NOW.toISOString(), match_status: "unknown", asset: null,
      }, 201);
    });

    const result = await createEngine(store, fetcher).syncOnce();
    const event = await store.getEvent(EVENT_ID);

    expect(result).toMatchObject({ state: "completed", uploadedCaptures: 1, uploadedScans: 1, waitingEvents: 0 });
    expect(event).toMatchObject({
      status: "uploaded", server_event_id: SERVER_ID, capture_client_ids: [CAPTURE_ID],
      scan_receipt: { match_status: "unknown", asset: null },
    });
  });

  it("keeps an independent scan pending during a lost connection and replays its ID", async () => {
    await store.enqueueEvent({ ...eventInput(), capture_client_ids: [] });
    const offline = createEngine(store, async () => { throw new Error("offline"); });
    expect((await offline.syncOnce()).state).toBe("offline");
    expect((await store.getEvent(EVENT_ID))?.status).toBe("pending");

    const online = createEngine(store, async (input, init) => {
      if (String(input).endsWith("/health")) return jsonResponse({ status: "ok" });
      expect(JSON.parse(String(init?.body)).client_event_id).toBe(EVENT_ID);
      return jsonResponse({
        id: SERVER_ID, client_event_id: EVENT_ID, assignment_id: ASSIGNMENT_ID,
        created_at_server: FIXED_NOW.toISOString(), match_status: "matched",
        asset: { id: SERVER_ID, name: "Monitor", inventory_number: "INV-204-01" },
      }, 200);
    });
    expect((await online.syncOnce()).uploadedScans).toBe(1);
    expect((await store.getEvent(EVENT_ID))?.scan_receipt?.asset?.name).toBe("Monitor");
  });

  it("stores a 409 as a permanent failure and does not retry it", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher = vi.fn<typeof fetch>(async (input) =>
      String(input).endsWith("/health")
        ? jsonResponse({ status: "ok" })
        : jsonResponse({ error: { code: "CONFLICT", message: "ID уже использован." } }, 409),
    );

    const engine = createEngine(store, fetcher);
    const result = await engine.syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);
    const secondResult = await engine.syncOnce();

    expect(result).toMatchObject({ state: "partial", permanentFailures: 1 });
    expect(saved).toMatchObject({
      status: "failed_permanent",
      last_error: { code: "CONFLICT", message: "ID уже использован." },
    });
    expect(secondResult.permanentFailures).toBe(0);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("schedules a retry after a temporary server error", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher: typeof fetch = async (input) =>
      String(input).endsWith("/health")
        ? jsonResponse({ status: "ok" })
        : jsonResponse({ error: { code: "SERVER_ERROR", message: "Повторите позже." } }, 503);

    const result = await createEngine(store, fetcher).syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(result).toMatchObject({ state: "offline", retryingCaptures: 1 });
    expect(saved).toMatchObject({
      status: "failed_retryable",
      attempt_count: 1,
      next_attempt_at: "2026-11-30T12:00:01.000Z",
      last_error: { code: "SERVER_ERROR", message: "Повторите позже." },
    });
  });

  it("retries the same capture ID after the scheduled delay", async () => {
    await store.enqueueCapture(captureInput());
    const uploadedClientIds: string[] = [];
    let uploadAttempt = 0;
    const fetcher: typeof fetch = async (input, init = {}) => {
      if (String(input).endsWith("/health")) {
        return jsonResponse({ status: "ok" });
      }
      uploadAttempt += 1;
      const form = init.body as FormData;
      uploadedClientIds.push(String(form.get("client_capture_id")));
      if (uploadAttempt === 1) {
        return jsonResponse(
          { error: { code: "SERVER_ERROR", message: "Повторите позже." } },
          503,
        );
      }
      return jsonResponse(receipt(), 200);
    };

    const firstEngine = createEngine(store, fetcher);
    const first = await firstEngine.syncOnce();
    const secondEngine = createEngine(store, fetcher, {
      now: () => new Date(FIXED_NOW.getTime() + 1_000),
    });
    const second = await secondEngine.syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(first.state).toBe("offline");
    expect(first.retryingCaptures).toBe(1);
    expect(second.uploadedCaptures).toBe(1);
    expect(uploadedClientIds).toEqual([CAPTURE_ID, CAPTURE_ID]);
    expect(saved).toMatchObject({
      status: "uploaded",
      server_capture_id: SERVER_ID,
      attempt_count: 2,
    });
  });

  it("retries automatically while the app stays active", async () => {
    await store.enqueueCapture(captureInput());
    vi.stubGlobal("window", new EventTarget());
    vi.stubGlobal("document", {
      visibilityState: "visible",
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    });

    let uploadAttempt = 0;
    const fetcher: typeof fetch = async (input) => {
      if (String(input).endsWith("/health")) {
        return jsonResponse({ status: "ok" });
      }
      uploadAttempt += 1;
      return uploadAttempt === 1
        ? jsonResponse(
            { error: { code: "SERVER_ERROR", message: "Повторите позже." } },
            503,
          )
        : jsonResponse(receipt(), 200);
    };
    const engine = createEngine(store, fetcher, {
      now: () => new Date(),
      retryBaseMs: 15,
      retryMaxMs: 100,
      requestTimeoutMs: 1_000,
      staleUploadMs: 2_000,
    });

    try {
      engine.start();
      await new Promise((resolve) => setTimeout(resolve, 150));
    } finally {
      engine.stop();
      vi.unstubAllGlobals();
    }

    expect(uploadAttempt).toBe(2);
    await expect(store.getCapture(CAPTURE_ID)).resolves.toMatchObject({
      status: "uploaded",
      server_capture_id: SERVER_ID,
      attempt_count: 2,
    });
  });

  it("sends a linked scan queued during an active photo upload", async () => {
    await store.enqueueCapture(captureInput());
    vi.stubGlobal("window", new EventTarget());
    const fetcher: typeof fetch = async (input, init) => {
      const url = String(input);
      if (url.endsWith("/health")) return jsonResponse({ status: "ok" });
      if (url.endsWith("/captures")) {
        await store.enqueueEvent(eventInput());
        return jsonResponse(receipt(), 201);
      }
      expect(JSON.parse(String(init?.body))).toMatchObject({ capture_id: SERVER_ID });
      return jsonResponse({
        id: SERVER_ID, client_event_id: EVENT_ID, assignment_id: ASSIGNMENT_ID,
        created_at_server: FIXED_NOW.toISOString(), match_status: "unknown", asset: null,
      }, 201);
    };
    const engine = createEngine(store, fetcher, { retryBaseMs: 10 });
    try {
      engine.start();
      await vi.waitFor(async () => {
        await expect(store.getEvent(EVENT_ID)).resolves.toMatchObject({ status: "uploaded" });
      });
    } finally {
      engine.stop();
      await engine.drain();
      vi.unstubAllGlobals();
    }
  });

  it("pauses when the health endpoint reports an expired session", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher = vi.fn<typeof fetch>(async () =>
      jsonResponse({ error: { code: "UNAUTHORIZED", message: "Войдите снова." } }, 401),
    );

    const result = await createEngine(store, fetcher).syncOnce();

    expect(result.state).toBe("auth_required");
    expect(fetcher).toHaveBeenCalledTimes(1);
    await expect(store.getCapture(CAPTURE_ID)).resolves.toMatchObject({
      status: "pending",
      attempt_count: 0,
    });
  });

  it("does not change queue records when the health check cannot reach the server", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher: typeof fetch = async () => {
      throw new TypeError("Failed to fetch");
    };

    const result = await createEngine(store, fetcher).syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(result.state).toBe("offline");
    expect(saved).toMatchObject({ status: "pending", attempt_count: 0 });
  });

  it("pauses without changing queue records when the session is missing", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher = vi.fn<typeof fetch>();
    const result = await createEngine(store, fetcher, {
      getAccessToken: () => null,
    }).syncOnce();

    expect(result.state).toBe("auth_required");
    expect(fetcher).not.toHaveBeenCalled();
    await expect(store.getCapture(CAPTURE_ID)).resolves.toMatchObject({
      status: "pending",
      attempt_count: 0,
    });
  });

  it("keeps a capture retryable when the upload token has expired", async () => {
    await store.enqueueCapture(captureInput());
    let callNumber = 0;
    const fetcher: typeof fetch = async (input) => {
      callNumber += 1;
      return String(input).endsWith("/health")
        ? jsonResponse({ status: "ok" })
        : jsonResponse({ error: { code: "UNAUTHORIZED", message: "Войдите снова." } }, 401);
    };

    const result = await createEngine(store, fetcher).syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(callNumber).toBe(2);
    expect(result.state).toBe("auth_required");
    expect(saved).toMatchObject({
      status: "failed_retryable",
      last_error: { code: "AUTH_REQUIRED" },
      next_attempt_at: null,
    });
  });

  it("rejects a receipt that belongs to another capture", async () => {
    await store.enqueueCapture(captureInput());
    const fetcher: typeof fetch = async (input) =>
      String(input).endsWith("/health")
        ? jsonResponse({ status: "ok" })
        : jsonResponse(receipt({ client_capture_id: EVENT_ID }), 201);

    const result = await createEngine(store, fetcher).syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(result.permanentFailures).toBe(1);
    expect(saved).toMatchObject({
      status: "failed_permanent",
      last_error: { code: "INVALID_RECEIPT" },
    });
  });

  it("recovers an upload left in progress by a closed app", async () => {
    await store.enqueueCapture(captureInput());
    const interrupted = await store.transitionCapture(CAPTURE_ID, { status: "uploading" });
    const fetcher: typeof fetch = async (input) =>
      String(input).endsWith("/health")
        ? jsonResponse({ status: "ok" })
        : jsonResponse(receipt(), 200);
    const engine = createEngine(store, fetcher, {
      now: () => new Date(Date.parse(interrupted.updated_at) + 5 * 60_000),
    });

    const result = await engine.syncOnce();
    const saved = await store.getCapture(CAPTURE_ID);

    expect(result.uploadedCaptures).toBe(1);
    expect(saved).toMatchObject({ status: "uploaded", server_capture_id: SERVER_ID });
    expect(saved?.attempt_count).toBe(2);
  });

  it("shares one active synchronization run across concurrent calls", async () => {
    await store.enqueueCapture(captureInput());
    let resolveUpload: ((response: Response) => void) | undefined;
    const fetcher: typeof fetch = (input: RequestInfo | URL) => {
      if (String(input).endsWith("/health")) {
        return Promise.resolve(jsonResponse({ status: "ok" }));
      }
      return new Promise((resolve) => {
        resolveUpload = resolve;
      });
    };

    const engine = createEngine(store, fetcher);
    const first = engine.syncOnce();
    const second = engine.syncOnce();
    await vi.waitFor(() => expect(resolveUpload).toBeTypeOf("function"));
    resolveUpload?.(jsonResponse(receipt(), 201));
    const [firstResult, secondResult] = await Promise.all([first, second]);

    expect(firstResult).toEqual(secondResult);
    expect(firstResult.uploadedCaptures).toBe(1);
  });

  it("summarizes queue states for the status view", async () => {
    await store.enqueueCapture(captureInput());
    await store.enqueueEvent(eventInput());
    await store.transitionEvent(EVENT_ID, { status: "uploading" });
    await store.transitionEvent(EVENT_ID, {
      status: "failed_retryable",
      last_error: { code: "NETWORK", message: "Нет связи." },
    });

    await expect(readOfflineQueueStatus(store)).resolves.toMatchObject({
      pending: 1,
      failedRetryable: 1,
      waitingEvents: 1,
      total: 2,
    });
  });
});
