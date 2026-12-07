import {
  OFFLINE_STORES,
  openOfflineDatabase,
  requestResult,
  runTransaction,
} from "./database";
import type {
  AssignmentDTO,
  CaptureOutboxRecord,
  EnqueueCaptureInput,
  EnqueueEventInput,
  EventOutboxRecord,
  OutboxFailure,
  OutboxRecord,
  OutboxStatus,
  SnapshotDTO,
  StatusUpdate,
} from "./types";

const MAX_CAPTURE_BYTES = 20 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/png"]);
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ISO_DATE_TIME_PATTERN =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

const ALLOWED_TRANSITIONS: Record<OutboxStatus, OutboxStatus[]> = {
  pending: ["uploading", "failed_permanent"],
  uploading: ["uploaded", "failed_retryable", "failed_permanent"],
  uploaded: [],
  failed_retryable: ["uploading", "failed_permanent"],
  failed_permanent: [],
};

export class OutboxConflictError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OutboxConflictError";
  }
}

export class OutboxValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OutboxValidationError";
  }
}

interface CachedAssignment extends AssignmentDTO {
  cached_at: string;
}

interface CachedSnapshot extends SnapshotDTO {
  cached_at: string;
}

function now(): string {
  return new Date().toISOString();
}

function assertUuid(value: string, field: string): void {
  if (!UUID_PATTERN.test(value)) {
    throw new OutboxValidationError(`${field}: ожидается UUID.`);
  }
}

function assertIsoDateTime(value: string, field: string): void {
  if (!ISO_DATE_TIME_PATTERN.test(value) || Number.isNaN(Date.parse(value))) {
    throw new OutboxValidationError(
      `${field}: ожидается дата и время ISO 8601 с часовым поясом.`,
    );
  }
}

function canonicalize(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value) ?? "undefined";
  }
  if (Array.isArray(value)) {
    return `[${value.map(canonicalize).join(",")}]`;
  }
  const entries = Object.entries(value as Record<string, unknown>)
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([key, item]) => `${JSON.stringify(key)}:${canonicalize(item)}`);
  return `{${entries.join(",")}}`;
}

async function sha256(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

function initialMetadata(timestamp: string): Pick<
  CaptureOutboxRecord,
  | "status"
  | "attempt_count"
  | "next_attempt_at"
  | "last_error"
  | "created_at"
  | "updated_at"
> {
  return {
    status: "pending",
    attempt_count: 0,
    next_attempt_at: null,
    last_error: null,
    created_at: timestamp,
    updated_at: timestamp,
  };
}

function sameCapture(
  existing: CaptureOutboxRecord,
  candidate: CaptureOutboxRecord,
): boolean {
  return (
    existing.assignment_id === candidate.assignment_id &&
    existing.sha256 === candidate.sha256 &&
    existing.content_type === candidate.content_type &&
    existing.captured_at_client === candidate.captured_at_client &&
    existing.latitude === candidate.latitude &&
    existing.longitude === candidate.longitude &&
    existing.accuracy_m === candidate.accuracy_m
  );
}

function checkEventPayload(input: EnqueueEventInput): void {
  const payload = input.payload;
  if (payload.client_event_id !== input.client_event_id) {
    throw new OutboxValidationError(
      "client_event_id в записи и теле события должен совпадать.",
    );
  }

  if ("assignment_id" in payload && payload.assignment_id !== input.assignment_id) {
    throw new OutboxValidationError(
      "assignment_id в записи и теле события должен совпадать.",
    );
  }

  const kindMatches =
    (input.event_kind === "scan" && "code_type" in payload) ||
    (input.event_kind === "count" && "group_id" in payload) ||
    (input.event_kind === "finding" && "kind" in payload) ||
    (input.event_kind === "confirmation" && "target_type" in payload) ||
    (input.event_kind === "submit" && !("assignment_id" in payload));

  if (!kindMatches) {
    throw new OutboxValidationError(
      "Тип события не соответствует его содержимому.",
    );
  }
}

export class OfflineStore {
  private constructor(private readonly database: IDBDatabase) {}

  static async open(name?: string): Promise<OfflineStore> {
    return new OfflineStore(await openOfflineDatabase(name));
  }

  close(): void {
    this.database.close();
  }

  async cacheAssignments(assignments: AssignmentDTO[]): Promise<void> {
    const cachedAt = now();
    await runTransaction(
      this.database,
      [OFFLINE_STORES.assignments],
      "readwrite",
      async (transaction) => {
        const store = transaction.objectStore(OFFLINE_STORES.assignments);
        for (const assignment of assignments) {
          assertUuid(assignment.id, "assignment.id");
          await requestResult(
            store.put({ ...assignment, cached_at: cachedAt } satisfies CachedAssignment),
          );
        }
      },
    );
  }

  async listAssignments(): Promise<AssignmentDTO[]> {
    return runTransaction(
      this.database,
      [OFFLINE_STORES.assignments],
      "readonly",
      async (transaction) => {
        const rows = await requestResult(
          transaction.objectStore(OFFLINE_STORES.assignments).getAll(),
        ) as CachedAssignment[];
        return rows.map(({ cached_at: _cachedAt, ...assignment }) => assignment);
      },
    );
  }

  async getAssignment(assignmentId: string): Promise<AssignmentDTO | null> {
    assertUuid(assignmentId, "assignment_id");
    return runTransaction(
      this.database,
      [OFFLINE_STORES.assignments],
      "readonly",
      async (transaction) => {
        const row = await requestResult(
          transaction.objectStore(OFFLINE_STORES.assignments).get(assignmentId),
        ) as CachedAssignment | undefined;
        if (!row) return null;
        const { cached_at: _cachedAt, ...assignment } = row;
        return assignment;
      },
    );
  }

  async cacheSnapshot(snapshot: SnapshotDTO): Promise<void> {
    assertUuid(snapshot.assignment_id, "snapshot.assignment_id");
    const candidate: CachedSnapshot = { ...snapshot, cached_at: now() };

    await runTransaction(
      this.database,
      [OFFLINE_STORES.snapshots],
      "readwrite",
      async (transaction) => {
        const store = transaction.objectStore(OFFLINE_STORES.snapshots);
        const existing = (await requestResult(
          store.get(snapshot.assignment_id),
        )) as CachedSnapshot | undefined;

        if (existing) {
          const { cached_at: _oldCachedAt, ...oldSnapshot } = existing;
          const { cached_at: _newCachedAt, ...newSnapshot } = candidate;
          if (canonicalize(oldSnapshot) !== canonicalize(newSnapshot)) {
            throw new OutboxConflictError(
              "Снимок назначения уже сохранён и не может быть заменён.",
            );
          }
          return;
        }

        await requestResult(store.add(candidate));
      },
    );
  }

  async getSnapshot(assignmentId: string): Promise<SnapshotDTO | null> {
    assertUuid(assignmentId, "assignment_id");
    return runTransaction(
      this.database,
      [OFFLINE_STORES.snapshots],
      "readonly",
      async (transaction) => {
        const row = (await requestResult(
          transaction.objectStore(OFFLINE_STORES.snapshots).get(assignmentId),
        )) as CachedSnapshot | undefined;
        if (!row) return null;
        const { cached_at: _cachedAt, ...snapshot } = row;
        return snapshot;
      },
    );
  }

  async hasSnapshot(assignmentId: string): Promise<boolean> {
    assertUuid(assignmentId, "assignment_id");
    return runTransaction(this.database, [OFFLINE_STORES.snapshots], "readonly", async (transaction) => {
      const key = await requestResult(transaction.objectStore(OFFLINE_STORES.snapshots).getKey(assignmentId));
      return key !== undefined;
    });
  }

  async enqueueCapture(input: EnqueueCaptureInput): Promise<CaptureOutboxRecord> {
    assertUuid(input.assignment_id, "assignment_id");
    const clientCaptureId = input.client_capture_id ?? crypto.randomUUID();
    assertUuid(clientCaptureId, "client_capture_id");

    if (!(input.file instanceof Blob)) {
      throw new OutboxValidationError("Фотография должна быть объектом Blob.");
    }
    if (!ALLOWED_IMAGE_TYPES.has(input.file.type)) {
      throw new OutboxValidationError("Поддерживаются только JPEG и PNG.");
    }
    if (input.file.size === 0 || input.file.size > MAX_CAPTURE_BYTES) {
      throw new OutboxValidationError(
        "Размер фотографии должен быть от 1 байта до 20 МиБ.",
      );
    }

    const capturedAt = input.captured_at_client ?? null;
    if (capturedAt !== null) assertIsoDateTime(capturedAt, "captured_at_client");

    const coordinateValues = [
      input.latitude,
      input.longitude,
      input.accuracy_m,
    ];
    const coordinateCount = coordinateValues.filter(
      (value) => value !== undefined,
    ).length;
    if (coordinateCount !== 0 && coordinateCount !== 3) {
      throw new OutboxValidationError(
        "latitude, longitude и accuracy_m нужно сохранить вместе.",
      );
    }

    const latitude = input.latitude ?? null;
    const longitude = input.longitude ?? null;
    const accuracy = input.accuracy_m ?? null;
    if (
      latitude !== null &&
      (!Number.isFinite(latitude) || latitude < -90 || latitude > 90)
    ) {
      throw new OutboxValidationError("latitude должен быть от -90 до 90.");
    }
    if (
      longitude !== null &&
      (!Number.isFinite(longitude) || longitude < -180 || longitude > 180)
    ) {
      throw new OutboxValidationError("longitude должен быть от -180 до 180.");
    }
    if (accuracy !== null && (!Number.isFinite(accuracy) || accuracy < 0)) {
      throw new OutboxValidationError("accuracy_m не может быть отрицательным.");
    }

    const timestamp = now();
    const candidate: CaptureOutboxRecord = {
      kind: "capture",
      client_capture_id: clientCaptureId,
      assignment_id: input.assignment_id,
      file: input.file,
      content_type: input.file.type as "image/jpeg" | "image/png",
      sha256: await sha256(input.file),
      captured_at_client: capturedAt,
      latitude,
      longitude,
      accuracy_m: accuracy,
      server_capture_id: null,
      ...initialMetadata(timestamp),
    };

    return runTransaction(
      this.database,
      [OFFLINE_STORES.captures],
      "readwrite",
      async (transaction) => {
        const store = transaction.objectStore(OFFLINE_STORES.captures);
        const existing = (await requestResult(
          store.get(clientCaptureId),
        )) as CaptureOutboxRecord | undefined;

        if (existing) {
          if (!sameCapture(existing, candidate)) {
            throw new OutboxConflictError(
              "Этот client_capture_id уже связан с другой фотографией или метаданными.",
            );
          }
          return existing;
        }

        await requestResult(store.add(candidate));
        return candidate;
      },
    );
  }

  async enqueueEvent(input: EnqueueEventInput): Promise<EventOutboxRecord> {
    assertUuid(input.assignment_id, "assignment_id");
    assertUuid(input.client_event_id, "client_event_id");
    checkEventPayload(input);

    const captureClientIds = [...new Set(input.capture_client_ids ?? [])];
    for (const captureId of captureClientIds) {
      assertUuid(captureId, "capture_client_ids[]");
    }

    const timestamp = now();
    const candidate: EventOutboxRecord = {
      kind: "event",
      event_kind: input.event_kind,
      client_event_id: input.client_event_id,
      assignment_id: input.assignment_id,
      payload: input.payload,
      capture_client_ids: captureClientIds,
      server_event_id: null,
      ...initialMetadata(timestamp),
    };

    return runTransaction(
      this.database,
      [OFFLINE_STORES.captures, OFFLINE_STORES.events],
      "readwrite",
      async (transaction) => {
        const captures = transaction.objectStore(OFFLINE_STORES.captures);
        for (const captureId of captureClientIds) {
          const capture = (await requestResult(
            captures.get(captureId),
          )) as CaptureOutboxRecord | undefined;
          if (!capture || capture.assignment_id !== input.assignment_id) {
            throw new OutboxValidationError(
              "Фотография события не найдена в очереди этого назначения.",
            );
          }
        }

        const events = transaction.objectStore(OFFLINE_STORES.events);
        const existing = (await requestResult(
          events.get(input.client_event_id),
        )) as EventOutboxRecord | undefined;

        if (existing) {
          const existingData = {
            event_kind: existing.event_kind,
            assignment_id: existing.assignment_id,
            payload: existing.payload,
            capture_client_ids: existing.capture_client_ids,
          };
          const candidateData = {
            event_kind: candidate.event_kind,
            assignment_id: candidate.assignment_id,
            payload: candidate.payload,
            capture_client_ids: candidate.capture_client_ids,
          };
          if (canonicalize(existingData) !== canonicalize(candidateData)) {
            throw new OutboxConflictError(
              "Этот client_event_id уже связан с другим событием.",
            );
          }
          return existing;
        }

        await requestResult(events.add(candidate));
        return candidate;
      },
    );
  }

  async getCapture(clientCaptureId: string): Promise<CaptureOutboxRecord | null> {
    assertUuid(clientCaptureId, "client_capture_id");
    return runTransaction(
      this.database,
      [OFFLINE_STORES.captures],
      "readonly",
      async (transaction) => {
        return (
          (await requestResult(
            transaction.objectStore(OFFLINE_STORES.captures).get(clientCaptureId),
          )) as CaptureOutboxRecord | undefined
        ) ?? null;
      },
    );
  }

  async getEvent(clientEventId: string): Promise<EventOutboxRecord | null> {
    assertUuid(clientEventId, "client_event_id");
    return runTransaction(
      this.database,
      [OFFLINE_STORES.events],
      "readonly",
      async (transaction) => {
        return (
          (await requestResult(
            transaction.objectStore(OFFLINE_STORES.events).get(clientEventId),
          )) as EventOutboxRecord | undefined
        ) ?? null;
      },
    );
  }

  async listOutbox(filter?: { assignmentId: string } | { statuses: readonly OutboxStatus[] }): Promise<OutboxRecord[]> {
    return runTransaction(
      this.database,
      [OFFLINE_STORES.captures, OFFLINE_STORES.events],
      "readonly",
      async (transaction) => {
        const reads = [OFFLINE_STORES.captures, OFFLINE_STORES.events].flatMap((name) => {
          const store = transaction.objectStore(name);
          if (!filter) return [store.getAll()];
          if ("assignmentId" in filter) return [store.index("by_assignment_id").getAll(filter.assignmentId)];
          const index = store.index("by_status");
          return filter.statuses.map((status) => index.getAll(status));
        });
        const rows = await Promise.all(reads.map(requestResult<OutboxRecord[]>));
        return rows.flat().sort((left, right) => {
          if (left.created_at !== right.created_at) return left.created_at < right.created_at ? -1 : 1;
          if (left.kind !== right.kind) return left.kind === "capture" ? -1 : 1;
          const leftId = left.kind === "capture" ? left.client_capture_id : left.client_event_id;
          const rightId = right.kind === "capture" ? right.client_capture_id : right.client_event_id;
          return indexedDB.cmp(leftId, rightId);
        });
      },
    );
  }

  async hasUploadedRecords(): Promise<boolean> {
    const stores = [OFFLINE_STORES.captures, OFFLINE_STORES.events];
    return runTransaction(this.database, stores, "readonly", async (transaction) => {
      const keys = await Promise.all(stores.map((name) =>
        requestResult(transaction.objectStore(name).index("by_status").getKey("uploaded")),
      ));
      return keys.some((key) => key !== undefined);
    });
  }

  async transitionCapture(
    clientCaptureId: string,
    update: StatusUpdate,
  ): Promise<CaptureOutboxRecord> {
    assertUuid(clientCaptureId, "client_capture_id");
    return this.transition(
      OFFLINE_STORES.captures,
      clientCaptureId,
      update,
      "server_capture_id",
    ) as Promise<CaptureOutboxRecord>;
  }

  async transitionEvent(
    clientEventId: string,
    update: StatusUpdate,
  ): Promise<EventOutboxRecord> {
    assertUuid(clientEventId, "client_event_id");
    return this.transition(
      OFFLINE_STORES.events,
      clientEventId,
      update,
      "server_event_id",
    ) as Promise<EventOutboxRecord>;
  }

  private async transition(
    storeName: typeof OFFLINE_STORES.captures | typeof OFFLINE_STORES.events,
    id: string,
    update: StatusUpdate,
    serverIdField: "server_capture_id" | "server_event_id",
  ): Promise<OutboxRecord> {
    return runTransaction(
      this.database,
      [storeName],
      "readwrite",
      async (transaction) => {
        const store = transaction.objectStore(storeName);
        const record = (await requestResult(store.get(id))) as
          | OutboxRecord
          | undefined;
        if (!record) {
          throw new OutboxValidationError("Запись очереди не найдена.");
        }
        if (!ALLOWED_TRANSITIONS[record.status].includes(update.status)) {
          throw new OutboxValidationError(
            `Недопустимый переход статуса: ${record.status} → ${update.status}.`,
          );
        }

        if (
          (update.status === "failed_retryable" ||
            update.status === "failed_permanent") &&
          !update.last_error
        ) {
          throw new OutboxValidationError(
            "Для ошибки нужно сохранить код и описание.",
          );
        }
        if (update.status === "uploaded" && !update.server_id) {
          throw new OutboxValidationError(
            "Для статуса uploaded нужен ID, полученный от сервера.",
          );
        }
        if (update.server_id && update.status !== "uploaded") {
          throw new OutboxValidationError(
            "ID сервера можно сохранить только после успешной отправки.",
          );
        }
        if (update.server_id) assertUuid(update.server_id, "server_id");
        if (update.next_attempt_at && update.status !== "failed_retryable") {
          throw new OutboxValidationError(
            "Время следующей попытки задаётся только для повторяемой ошибки.",
          );
        }
        if (update.next_attempt_at) {
          assertIsoDateTime(update.next_attempt_at, "next_attempt_at");
        }

        const updated: OutboxRecord = {
          ...record,
          status: update.status,
          attempt_count:
            update.status === "uploading"
              ? record.attempt_count + 1
              : record.attempt_count,
          next_attempt_at:
            update.status === "failed_retryable"
              ? (update.next_attempt_at ?? null)
              : null,
          last_error:
            update.status === "failed_retryable" ||
            update.status === "failed_permanent"
              ? (update.last_error as OutboxFailure)
              : null,
          updated_at: now(),
          ...(update.server_id ? { [serverIdField]: update.server_id } : {}),
          ...(update.scan_receipt ? { scan_receipt: update.scan_receipt } : {}),
          ...(update.photo_uniqueness ? { photo_uniqueness: update.photo_uniqueness } : {}),
        } as OutboxRecord;

        await requestResult(store.put(updated));
        return updated;
      },
    );
  }
}
