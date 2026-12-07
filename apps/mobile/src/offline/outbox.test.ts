import "fake-indexeddb/auto";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { deleteOfflineDatabase } from "./database";
import { OfflineStore, OutboxConflictError, OutboxValidationError } from "./outbox";
import type {
  AssignmentDTO,
  EnqueueCaptureInput,
  EnqueueEventInput,
  SnapshotDTO,
} from "./types";

const DB_NAME = "inventory-photoverify-test";
const ASSIGNMENT_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a001";
const USER_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a002";
const CAMPAIGN_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a003";
const ROOM_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a004";
const CAPTURE_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a005";
const EVENT_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a006";
const SERVER_ID = "a7e6f4a8-88b7-4a2c-9f31-1fc9b716a007";

const assignment: AssignmentDTO = {
  id: ASSIGNMENT_ID,
  campaign_id: CAMPAIGN_ID,
  room_id: ROOM_ID,
  user_id: USER_ID,
  room_label: "Корпус 1, аудитория 204",
  status: "assigned",
};

const snapshot: SnapshotDTO = {
  assignment_id: ASSIGNMENT_ID,
  snapshot_version: 1,
  room_id: ROOM_ID,
  assets: [],
  low_value_groups: [],
  challenge: null,
};

function captureInput(
  overrides: Partial<EnqueueCaptureInput> = {},
): EnqueueCaptureInput {
  return {
    assignment_id: ASSIGNMENT_ID,
    client_capture_id: CAPTURE_ID,
    file: new Blob(["photo-bytes"], { type: "image/jpeg" }),
    captured_at_client: "2026-11-29T12:30:00Z",
    ...overrides,
  };
}

function eventInput(
  overrides: Partial<EnqueueEventInput> = {},
): EnqueueEventInput {
  return {
    event_kind: "scan",
    assignment_id: ASSIGNMENT_ID,
    client_event_id: EVENT_ID,
    payload: {
      assignment_id: ASSIGNMENT_ID,
      client_event_id: EVENT_ID,
      created_at_client: "2026-11-29T12:31:00Z",
      capture_id: null,
      code: "INV-204-01",
      code_type: "barcode",
    },
    ...overrides,
  };
}

describe("OfflineStore", () => {
  let store: OfflineStore;

  beforeEach(async () => {
    await deleteOfflineDatabase(DB_NAME);
    store = await OfflineStore.open(DB_NAME);
  });

  afterEach(async () => {
    store.close();
    await deleteOfflineDatabase(DB_NAME);
  });

  it("keeps assignments and the original snapshot available offline", async () => {
    await expect(store.hasSnapshot(ASSIGNMENT_ID)).resolves.toBe(false);
    await store.cacheAssignments([assignment]);
    await store.cacheSnapshot(snapshot);

    await expect(store.hasSnapshot(ASSIGNMENT_ID)).resolves.toBe(true);
    await expect(store.getAssignment(ASSIGNMENT_ID)).resolves.toEqual(assignment);
    await expect(store.listAssignments()).resolves.toEqual([assignment]);
    await expect(store.getSnapshot(ASSIGNMENT_ID)).resolves.toEqual(snapshot);
  });

  it("can read one room or pending statuses through the outbox indexes", async () => {
    const capture = await store.enqueueCapture(captureInput());
    const otherEvent = await store.enqueueEvent(eventInput({
      assignment_id: ROOM_ID,
      payload: { ...eventInput().payload, assignment_id: ROOM_ID },
    }));
    await store.transitionCapture(CAPTURE_ID, { status: "uploading" });
    await store.transitionCapture(CAPTURE_ID, { status: "uploaded", server_id: SERVER_ID });

    await expect(store.listOutbox({ assignmentId: ASSIGNMENT_ID })).resolves.toMatchObject([
      { client_capture_id: capture.client_capture_id, status: "uploaded" },
    ]);
    await expect(store.listOutbox({ assignmentId: USER_ID })).resolves.toEqual([]);
    await expect(store.listOutbox({ statuses: ["pending", "uploading"] })).resolves.toEqual([otherEvent]);
  });

  it("does not replace an already cached assignment snapshot", async () => {
    await store.cacheSnapshot(snapshot);

    await expect(
      store.cacheSnapshot({ ...snapshot, snapshot_version: 2 }),
    ).rejects.toBeInstanceOf(OutboxConflictError);
    await expect(store.getSnapshot(ASSIGNMENT_ID)).resolves.toEqual(snapshot);
  });

  it("stores the photo Blob and its SHA-256 across a database reopen", async () => {
    const queued = await store.enqueueCapture(captureInput());
    expect(queued.status).toBe("pending");
    expect(queued.sha256).toBe(
      "dac6f451810bc38390a3b6e278d686b332a77cf21b2ea95145ad73722b77035d",
    );
    expect(await queued.file.text()).toBe("photo-bytes");

    store.close();
    store = await OfflineStore.open(DB_NAME);
    const restored = await store.getCapture(CAPTURE_ID);

    expect(restored).not.toBeNull();
    expect(await restored!.file.text()).toBe("photo-bytes");
    expect(restored!.sha256).toBe(queued.sha256);
  });

  it("treats a repeated capture ID with the same contents as one queue item", async () => {
    const first = await store.enqueueCapture(captureInput());
    const second = await store.enqueueCapture(captureInput());

    expect(second.client_capture_id).toBe(first.client_capture_id);
    expect((await store.listOutbox()).filter((item) => item.kind === "capture"))
      .toHaveLength(1);
  });

  it("rejects a repeated capture ID with different contents", async () => {
    await store.enqueueCapture(captureInput());

    await expect(
      store.enqueueCapture(
        captureInput({ file: new Blob(["different"], { type: "image/jpeg" }) }),
      ),
    ).rejects.toBeInstanceOf(OutboxConflictError);
  });

  it("serializes concurrent inserts with the same capture ID", async () => {
    const [first, second] = await Promise.all([
      store.enqueueCapture(captureInput()),
      store.enqueueCapture(captureInput()),
    ]);

    expect(first.sha256).toBe(second.sha256);
    expect((await store.listOutbox()).filter((item) => item.kind === "capture"))
      .toHaveLength(1);
  });

  it("stores an event once and keeps its stable client ID", async () => {
    const first = await store.enqueueEvent(eventInput());
    const second = await store.enqueueEvent(eventInput());

    expect(second.client_event_id).toBe(first.client_event_id);
    expect((await store.listOutbox()).filter((item) => item.kind === "event"))
      .toHaveLength(1);
  });

  it("rejects a repeated event ID with a different body", async () => {
    await store.enqueueEvent(eventInput());

    await expect(
      store.enqueueEvent(
        eventInput({
          payload: {
            assignment_id: ASSIGNMENT_ID,
            client_event_id: EVENT_ID,
            created_at_client: "2026-11-29T12:31:00Z",
            capture_id: null,
            code: "ANOTHER-CODE",
            code_type: "barcode",
          },
        }),
      ),
    ).rejects.toBeInstanceOf(OutboxConflictError);
  });

  it("requires referenced photos to belong to the same assignment", async () => {
    await expect(
      store.enqueueEvent(
        eventInput({ capture_client_ids: [CAPTURE_ID] }),
      ),
    ).rejects.toBeInstanceOf(OutboxValidationError);

    await store.enqueueCapture(captureInput());
    await expect(
      store.enqueueEvent(
        eventInput({ capture_client_ids: [CAPTURE_ID] }),
      ),
    ).resolves.toMatchObject({ capture_client_ids: [CAPTURE_ID] });
  });

  it("applies only the declared queue status transitions", async () => {
    await store.enqueueCapture(captureInput());

    const uploading = await store.transitionCapture(CAPTURE_ID, {
      status: "uploading",
    });
    expect(uploading.status).toBe("uploading");
    expect(uploading.attempt_count).toBe(1);

    const retryable = await store.transitionCapture(CAPTURE_ID, {
      status: "failed_retryable",
      last_error: { code: "NETWORK", message: "Нет соединения." },
      next_attempt_at: "2026-11-29T12:35:00Z",
    });
    expect(retryable.status).toBe("failed_retryable");

    await expect(
      store.transitionCapture(CAPTURE_ID, { status: "uploaded" }),
    ).rejects.toBeInstanceOf(OutboxValidationError);

    const retry = await store.transitionCapture(CAPTURE_ID, {
      status: "uploading",
    });
    expect(retry.attempt_count).toBe(2);

    const uploaded = await store.transitionCapture(CAPTURE_ID, {
      status: "uploaded",
      server_id: SERVER_ID,
    });
    expect(uploaded.status).toBe("uploaded");
    expect(uploaded.server_capture_id).toBe(SERVER_ID);
  });

  it("requires an error for failed statuses and a server ID for uploaded", async () => {
    await store.enqueueEvent(eventInput());

    await expect(
      store.transitionEvent(EVENT_ID, { status: "failed_retryable" }),
    ).rejects.toBeInstanceOf(OutboxValidationError);
    await expect(
      store.transitionEvent(EVENT_ID, { status: "uploaded" }),
    ).rejects.toBeInstanceOf(OutboxValidationError);
  });

  it("rejects partial location metadata and unsupported photo types", async () => {
    await expect(
      store.enqueueCapture(captureInput({ latitude: 52.1 })),
    ).rejects.toBeInstanceOf(OutboxValidationError);
    await expect(
      store.enqueueCapture(
        captureInput({ file: new Blob(["not-photo"], { type: "text/plain" }) }),
      ),
    ).rejects.toBeInstanceOf(OutboxValidationError);
  });
});
