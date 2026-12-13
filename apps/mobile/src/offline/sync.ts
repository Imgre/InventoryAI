import { OutboxValidationError, OfflineStore } from "./outbox";
import type {
  CaptureOutboxRecord,
  CaptureReceiptDTO,
  EventOutboxRecord,
  OutboxFailure,
  OutboxRecord,
  FindingDTO,
  ScanDTO,
  ScanReceiptDTO,
  StatusUpdate,
} from "./types";

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const CAPTURE_STATUSES = new Set([
  "queued",
  "processing",
  "completed",
  "failed",
]);

export const DEFAULT_RETRY_BASE_MS = 2_000;
export const DEFAULT_RETRY_MAX_MS = 5 * 60_000;
export const DEFAULT_REQUEST_TIMEOUT_MS = 120_000;
export const DEFAULT_STALE_UPLOAD_MS = 180_000;

export type SyncState =
  | "idle"
  | "completed"
  | "partial"
  | "offline"
  | "auth_required";

export interface SyncRunResult {
  state: SyncState;
  uploadedCaptures: number;
  uploadedScans: number;
  retryingCaptures: number;
  permanentFailures: number;
  waitingEvents: number;
}

export interface OfflineQueueStatus {
  pending: number;
  uploading: number;
  uploaded: number;
  failedRetryable: number;
  failedPermanent: number;
  waitingEvents: number;
  total: number;
}

export interface OfflineSyncOptions {
  /** Full API prefix, for example https://inventory.local/api/v1. */
  apiBaseUrl: string;
  getAccessToken: () => string | null | Promise<string | null>;
  fetcher?: typeof fetch;
  now?: () => Date;
  random?: () => number;
  retryBaseMs?: number;
  retryMaxMs?: number;
  requestTimeoutMs?: number;
  staleUploadMs?: number;
  onResult?: (result: SyncRunResult) => void;
}

interface ApiErrorBody {
  error?: {
    code?: unknown;
    message?: unknown;
  };
}

class SyncRequestError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly retryable: boolean,
    readonly authRequired = false,
    readonly status?: number,
  ) {
    super(message);
    this.name = "SyncRequestError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function apiUrl(baseUrl: string, path: string): string {
  return `${baseUrl.replace(/\/+$/, "")}${path}`;
}

function parseErrorBody(value: unknown): { code: string; message: string } {
  if (!isRecord(value)) {
    return { code: "HTTP_ERROR", message: "Сервер отклонил запрос." };
  }

  const body = value as ApiErrorBody;
  const code =
    typeof body.error?.code === "string" && body.error.code.trim()
      ? body.error.code
      : "HTTP_ERROR";
  const message =
    typeof body.error?.message === "string" && body.error.message.trim()
      ? body.error.message
      : "Сервер отклонил запрос.";
  return { code, message };
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function retryableHttpStatus(status: number): boolean {
  return status === 408 || status === 425 || status === 429 || status >= 500;
}

function httpError(status: number, body: unknown): SyncRequestError {
  const parsed = parseErrorBody(body);
  if (status === 401) {
    return new SyncRequestError(
      "AUTH_REQUIRED",
      parsed.message || "Требуется повторный вход.",
      true,
      true,
      status,
    );
  }
  if (status === 409) {
    return new SyncRequestError(
      "CONFLICT",
      parsed.message || "Запись конфликтует с данными на сервере.",
      false,
      false,
      status,
    );
  }
  return new SyncRequestError(
    parsed.code === "HTTP_ERROR" ? `HTTP_${status}` : parsed.code,
    parsed.message,
    retryableHttpStatus(status),
    false,
    status,
  );
}

function validateReceipt(
  value: unknown,
  capture: CaptureOutboxRecord,
): CaptureReceiptDTO {
  if (!isRecord(value)) {
    throw new SyncRequestError(
      "INVALID_RECEIPT",
      "Сервер вернул некорректную квитанцию о фотографии.",
      false,
    );
  }

  const receipt = value as Partial<CaptureReceiptDTO>;
  const valid =
    typeof receipt.id === "string" && UUID_PATTERN.test(receipt.id) &&
    receipt.client_capture_id === capture.client_capture_id &&
    receipt.assignment_id === capture.assignment_id &&
    receipt.sha256 === capture.sha256 &&
    typeof receipt.received_at_server === "string" &&
    !Number.isNaN(Date.parse(receipt.received_at_server)) &&
    typeof receipt.status === "string" && CAPTURE_STATUSES.has(receipt.status);

  if (!valid) {
    throw new SyncRequestError(
      "INVALID_RECEIPT",
      "Квитанция сервера не соответствует отправленной фотографии.",
      false,
    );
  }
  return receipt as CaptureReceiptDTO;
}

function makeFormData(capture: CaptureOutboxRecord): FormData {
  const form = new FormData();
  form.append("assignment_id", capture.assignment_id);
  form.append("client_capture_id", capture.client_capture_id);
  form.append("sha256", capture.sha256);
  if (capture.captured_at_client !== null) {
    form.append("captured_at_client", capture.captured_at_client);
  }
  if (
    capture.latitude !== null &&
    capture.longitude !== null &&
    capture.accuracy_m !== null
  ) {
    form.append("latitude", String(capture.latitude));
    form.append("longitude", String(capture.longitude));
    form.append("accuracy_m", String(capture.accuracy_m));
  }
  const extension = capture.content_type === "image/png" ? "png" : "jpg";
  form.append("file", capture.file, `${capture.client_capture_id}.${extension}`);
  return form;
}

function toFailure(error: unknown): OutboxFailure {
  if (error instanceof SyncRequestError) {
    return { code: error.code, message: error.message.slice(0, 500) };
  }
  if (error instanceof DOMException && error.name === "AbortError") {
    return {
      code: "TIMEOUT",
      message: "Время ожидания загрузки фотографии истекло.",
    };
  }
  return {
    code: "NETWORK",
    message:
      error instanceof Error && error.message
        ? error.message.slice(0, 500)
        : "Не удалось связаться с сервером.",
  };
}

function isAuthError(error: unknown): boolean {
  return error instanceof SyncRequestError && error.authRequired;
}

function isPermanentError(error: unknown): boolean {
  return error instanceof SyncRequestError && !error.retryable;
}

function isServerUnavailable(error: unknown): boolean {
  return (
    error instanceof SyncRequestError &&
    error.status !== undefined &&
    retryableHttpStatus(error.status)
  );
}

function isRetryDue(record: OutboxRecord, now: Date): boolean {
  return (
    record.status === "pending" ||
    (record.status === "failed_retryable" &&
      (record.next_attempt_at === null ||
        Date.parse(record.next_attempt_at) <= now.getTime()))
  );
}

function supported(record: OutboxRecord): boolean {
  return record.kind === "capture" || record.event_kind === "scan" || record.event_kind === "finding";
}

const UNFINISHED_OUTBOX = { statuses: ["pending", "uploading", "failed_retryable", "failed_permanent"] } as const;

export async function readOfflineQueueStatus(
  store: OfflineStore,
): Promise<OfflineQueueStatus> {
  const records = await store.listOutbox();
  const status: OfflineQueueStatus = {
    pending: 0,
    uploading: 0,
    uploaded: 0,
    failedRetryable: 0,
    failedPermanent: 0,
    waitingEvents: 0,
    total: records.length,
  };

  for (const record of records) {
    if (record.kind === "event") {
      if (record.status !== "uploaded") status.waitingEvents += 1;
    }
    switch (record.status) {
      case "pending":
        status.pending += 1;
        break;
      case "uploading":
        status.uploading += 1;
        break;
      case "uploaded":
        status.uploaded += 1;
        break;
      case "failed_retryable":
        status.failedRetryable += 1;
        break;
      case "failed_permanent":
        status.failedPermanent += 1;
        break;
    }
  }
  return status;
}

export class OfflineSyncEngine {
  private readonly fetcher: typeof fetch;
  private readonly now: () => Date;
  private readonly random: () => number;
  private readonly retryBaseMs: number;
  private readonly retryMaxMs: number;
  private readonly requestTimeoutMs: number;
  private readonly staleUploadMs: number;
  private activeRun: Promise<SyncRunResult> | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private listening = false;

  private readonly handleOnline = (): void => {
    if (typeof document !== "undefined" && document.visibilityState !== "visible") {
      return;
    }
    void this.syncOnce();
  };

  private readonly handleVisibility = (): void => {
    if (typeof document === "undefined") return;
    if (document.visibilityState === "visible") {
      void this.syncOnce();
    } else {
      this.clearRetryTimer();
    }
  };

  constructor(
    private readonly store: OfflineStore,
    private readonly options: OfflineSyncOptions,
  ) {
    const baseUrl = options.apiBaseUrl.trim();
    if (!baseUrl) throw new Error("apiBaseUrl не может быть пустым.");
    this.options = { ...options, apiBaseUrl: baseUrl };
    this.fetcher = options.fetcher ?? globalThis.fetch.bind(globalThis);
    this.now = options.now ?? (() => new Date());
    this.random = options.random ?? Math.random;
    this.retryBaseMs = options.retryBaseMs ?? DEFAULT_RETRY_BASE_MS;
    this.retryMaxMs = options.retryMaxMs ?? DEFAULT_RETRY_MAX_MS;
    this.requestTimeoutMs = options.requestTimeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;
    this.staleUploadMs = options.staleUploadMs ?? DEFAULT_STALE_UPLOAD_MS;

    if (this.retryBaseMs < 1 || this.retryMaxMs < this.retryBaseMs) {
      throw new Error("Некорректные интервалы повторных попыток.");
    }
    if (this.requestTimeoutMs < 1 || this.staleUploadMs <= this.requestTimeoutMs) {
      throw new Error("Срок восстановления должен быть больше тайм-аута загрузки.");
    }
  }

  syncOnce(): Promise<SyncRunResult> {
    if (this.activeRun) return this.activeRun;
    this.clearRetryTimer();
    let state: SyncState | undefined;
    this.activeRun = this.run().then((result) => {
      state = result.state;
      this.options.onResult?.(result);
      return result;
    }).finally(() => {
      this.activeRun = null;
      if (state !== "auth_required") this.scheduleRetry(state === "offline");
    });
    return this.activeRun;
  }

  start(): void {
    if (this.listening || typeof window === "undefined") return;
    window.addEventListener("online", this.handleOnline);
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", this.handleVisibility);
    }
    this.listening = true;
    void this.syncOnce();
  }

  stop(): void {
    this.clearRetryTimer();
    if (!this.listening || typeof window === "undefined") return;
    window.removeEventListener("online", this.handleOnline);
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", this.handleVisibility);
    }
    this.listening = false;
  }

  async drain(): Promise<void> {
    await this.activeRun;
  }

  private clearRetryTimer(): void {
    if (this.retryTimer !== null) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
  }

  private scheduleRetry(offline: boolean): void {
    if (!this.listening) return;
    if (typeof document !== "undefined" && document.visibilityState !== "visible") {
      this.clearRetryTimer();
      return;
    }

    void this.store.listOutbox(UNFINISHED_OUTBOX).then((records) => {
      if (!this.listening) return;
      const now = this.now().getTime();
      const attempts = records.filter(supported).flatMap((record) => {
        if (record.status === "uploading") {
          return [Date.parse(record.updated_at) + this.staleUploadMs];
        }
        if (record.status === "failed_retryable" && record.next_attempt_at !== null) {
          return [Date.parse(record.next_attempt_at)];
        }
        return [];
      });
      if (offline) {
        // A hotspot may stay connected while the local server is unavailable.
        const due = attempts.some((time) => time <= now);
        if (due || attempts.length === 0) attempts.push(now + this.retryBaseMs);
      } else {
        const waitingCaptures = new Set(records.flatMap((record) =>
          record.kind === "capture" && record.status !== "failed_permanent" ? [record.client_capture_id] : [],
        ));
        if (records.some((record) =>
          supported(record) && record.status === "pending" &&
          (record.kind === "capture" || record.capture_client_ids.length !== 1 ||
            !waitingCaptures.has(record.capture_client_ids[0]))
        )) attempts.push(now + this.retryBaseMs);
      }
      const nextAttempt = attempts
        .map((time) => offline && time <= now ? now + this.retryBaseMs : time)
        .filter(Number.isFinite)
        .sort((left, right) => left - right)[0];

      if (nextAttempt === undefined) return;
      this.clearRetryTimer();
      const delay = Math.max(1, Math.min(2_147_483_647, nextAttempt - now));
      this.retryTimer = setTimeout(() => {
        this.retryTimer = null;
        void this.syncOnce();
      }, delay);
    }).catch(() => undefined);
  }

  private async request(
    url: string,
    init: RequestInit,
  ): Promise<Response> {
    const controller = new AbortController();
    const timeout = setTimeout(
      () => controller.abort(),
      this.requestTimeoutMs,
    );
    try {
      return await this.fetcher(url, { ...init, signal: controller.signal });
    } finally {
      clearTimeout(timeout);
    }
  }

  private async probeServer(token: string): Promise<void> {
    let response: Response;
    try {
      response = await this.request(apiUrl(this.options.apiBaseUrl, "/health"), {
        method: "GET",
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch (error) {
      throw new SyncRequestError(
        error instanceof DOMException && error.name === "AbortError"
          ? "TIMEOUT"
          : "NETWORK",
        "Сервер недоступен. Записи останутся в очереди.",
        true,
      );
    }

    if (response.status === 401) {
      throw new SyncRequestError(
        "AUTH_REQUIRED",
        "Срок действия сеанса истёк. Войдите снова для продолжения синхронизации.",
        true,
        true,
      );
    }
    if (!response.ok) {
      const body = await readJson(response);
      throw httpError(response.status, body);
    }

    const body = await readJson(response);
    if (!isRecord(body) || body.status !== "ok") {
      throw new SyncRequestError(
        "INVALID_HEALTH_RESPONSE",
        "Сервер вернул некорректный ответ проверки связи.",
        true,
      );
    }
  }

  private async uploadCapture(
    capture: CaptureOutboxRecord,
    token: string,
  ): Promise<CaptureReceiptDTO> {
    let response: Response;
    try {
      response = await this.request(
        apiUrl(this.options.apiBaseUrl, "/captures"),
        {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
          body: makeFormData(capture),
        },
      );
    } catch (error) {
      if (error instanceof SyncRequestError) throw error;
      throw new SyncRequestError(
        error instanceof DOMException && error.name === "AbortError"
          ? "TIMEOUT"
          : "NETWORK",
        error instanceof DOMException && error.name === "AbortError"
          ? "Время ожидания загрузки фотографии истекло."
          : "Соединение прервано во время загрузки фотографии.",
        true,
      );
    }

    if (!response.ok) {
      throw httpError(response.status, await readJson(response));
    }

    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new SyncRequestError(
        "INVALID_RECEIPT",
        "Не удалось прочитать квитанцию сервера. Повторная отправка безопасна.",
        true,
      );
    }
    return validateReceipt(body, capture);
  }

  private async uploadEvent(
    event: EventOutboxRecord, captureId: string | null, token: string,
  ): Promise<ScanReceiptDTO | Pick<ScanReceiptDTO, "id">> {
    const finding = event.event_kind === "finding";
    const scan = event.payload as ScanDTO | FindingDTO;
    const response = await this.request(
      apiUrl(this.options.apiBaseUrl, finding ? "/findings" : "/observations/scans"),
      {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ ...scan, capture_id: captureId ?? scan.capture_id }),
      },
    );
    const data = await readJson(response);
    if (!response.ok) throw httpError(response.status, data);
    const receipt = data as Partial<ScanReceiptDTO> | null;
    if (
      typeof receipt?.id !== "string" || !UUID_PATTERN.test(receipt.id) ||
      receipt.client_event_id !== event.client_event_id ||
      receipt.assignment_id !== event.assignment_id ||
      !receipt.created_at_server || !Number.isFinite(Date.parse(receipt.created_at_server)) ||
      (!finding && (receipt.match_status === "matched"
        ? !receipt.asset?.id || !receipt.asset.name || !receipt.asset.inventory_number
        : !["unknown", "ambiguous"].includes(receipt.match_status ?? "") || receipt.asset !== null))
    ) {
      throw new SyncRequestError("INVALID_RECEIPT", "Сервер вернул некорректную квитанцию события.", true);
    }
    return finding ? { id: receipt.id } : receipt as ScanReceiptDTO;
  }

  private transition(record: OutboxRecord, update: StatusUpdate) {
    return record.kind === "capture"
      ? this.store.transitionCapture(record.client_capture_id, update)
      : this.store.transitionEvent(record.client_event_id, update);
  }

  private retryTime(attemptCount: number): string {
    const exponent = Math.max(0, Math.min(attemptCount - 1, 20));
    const baseDelay = Math.min(
      this.retryMaxMs,
      this.retryBaseMs * 2 ** exponent,
    );
    const jitter = 0.8 + Math.max(0, Math.min(1, this.random())) * 0.4;
    return new Date(this.now().getTime() + Math.round(baseDelay * jitter)).toISOString();
  }

  private async recoverInterruptedUploads(records: OutboxRecord[]): Promise<boolean> {
    const staleBefore = this.now().getTime() - this.staleUploadMs;
    let foundInterrupted = false;
    for (const record of records) {
      if (
        !supported(record) ||
        record.status !== "uploading" ||
        Date.parse(record.updated_at) > staleBefore
      ) {
        continue;
      }
      foundInterrupted = true;
      try {
        await this.transition(record, {
          status: "failed_retryable",
          last_error: {
            code: "INTERRUPTED",
            message: "Отправка прервалась до получения ответа сервера.",
          },
          next_attempt_at: this.now().toISOString(),
        });
      } catch (error) {
        if (!(error instanceof OutboxValidationError)) throw error;
      }
    }
    return foundInterrupted;
  }

  private async run(): Promise<SyncRunResult> {
    const emptyResult = (state: SyncState, waitingEvents = 0): SyncRunResult => ({
      state,
      uploadedCaptures: 0,
      uploadedScans: 0,
      retryingCaptures: 0,
      permanentFailures: 0,
      waitingEvents,
    });

    let records = await this.store.listOutbox(UNFINISHED_OUTBOX);
    if (await this.recoverInterruptedUploads(records)) {
      records = await this.store.listOutbox(UNFINISHED_OUTBOX);
    }

    let waitingEvents = records.filter(
      (record) => record.kind === "event" && record.status !== "failed_permanent",
    ).length;
    const priority = (record: OutboxRecord) =>
      record.kind === "capture" ? 1 : record.capture_client_ids.length === 0 ? 0 : 2;
    const now = this.now();
    const ready = records
      .filter((record) => supported(record) && isRetryDue(record, now))
      .sort((left, right) => priority(left) - priority(right));

    if (ready.length === 0) {
      if (records.length > 0) return emptyResult("partial", waitingEvents);
      return emptyResult(await this.store.hasUploadedRecords() ? "completed" : "idle");
    }

    let token: string | null;
    try {
      token = await this.options.getAccessToken();
    } catch {
      return emptyResult("auth_required", waitingEvents);
    }
    if (!token?.trim()) return emptyResult("auth_required", waitingEvents);

    try {
      await this.probeServer(token);
    } catch (error) {
      if (isAuthError(error)) return emptyResult("auth_required", waitingEvents);
      return emptyResult("offline", waitingEvents);
    }

    let uploadedCaptures = 0;
    let uploadedScans = 0;
    let retryingCaptures = 0;
    let permanentFailures = 0;
    let authRequired = false;
    let connectionLost = false;

    for (const candidate of ready) {
      let captureId: string | null = null;
      if (candidate.kind === "event" && candidate.capture_client_ids.length > 0) {
        const local = await this.store.getCapture(candidate.capture_client_ids[0]);
        if (candidate.capture_client_ids.length > 1 || !local || local.status === "failed_permanent") {
          await this.transition(candidate, {
            status: "failed_permanent",
            last_error: { code: "CAPTURE_UNAVAILABLE", message: "Связанная фотография недоступна." },
          });
          permanentFailures += 1;
          waitingEvents -= 1;
          continue;
        }
        if (local.status !== "uploaded") continue;
        captureId = local.server_capture_id;
      }
      let claimed: OutboxRecord;
      try {
        claimed = await this.transition(candidate, {
          status: "uploading",
        });
      } catch (error) {
        if (error instanceof OutboxValidationError) continue;
        throw error;
      }

      try {
        if (claimed.kind === "capture") {
          const receipt = await this.uploadCapture(claimed, token);
          await this.store.transitionCapture(claimed.client_capture_id, {
            status: "uploaded", server_id: receipt.id, photo_uniqueness: receipt.uniqueness,
          });
          uploadedCaptures += 1;
        } else {
          const receipt = await this.uploadEvent(claimed, captureId, token);
          await this.transition(claimed, {
            status: "uploaded", server_id: receipt.id,
            ...("match_status" in receipt ? { scan_receipt: receipt } : {}),
          });
          if (claimed.event_kind === "scan") uploadedScans += 1;
          waitingEvents -= 1;
        }
      } catch (error) {
        const failure = toFailure(error);
        if (isPermanentError(error)) {
          await this.transition(claimed, {
            status: "failed_permanent",
            last_error: failure,
          });
          if (claimed.kind === "event") waitingEvents -= 1;
          permanentFailures += 1;
          continue;
        }

        await this.transition(claimed, {
          status: "failed_retryable",
          last_error: failure,
          next_attempt_at: isAuthError(error)
            ? null
            : this.retryTime(claimed.attempt_count),
        });
        if (claimed.kind === "capture") retryingCaptures += 1;

        if (isAuthError(error)) {
          authRequired = true;
          break;
        }
        if (isServerUnavailable(error) || failure.code === "NETWORK" || failure.code === "TIMEOUT") {
          connectionLost = true;
          break;
        }
      }
    }

    const state: SyncState = authRequired
      ? "auth_required"
      : connectionLost
        ? "offline"
        : retryingCaptures > 0 || permanentFailures > 0 || waitingEvents > 0
          ? "partial"
          : "completed";

    return {
      state,
      uploadedCaptures,
      uploadedScans,
      retryingCaptures,
      permanentFailures,
      waitingEvents,
    };
  }
}
