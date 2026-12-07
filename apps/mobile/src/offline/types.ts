/** Types matching the mobile-facing DTOs in contracts/openapi.yaml. */

export type UUID = string;
export type ISODateTime = string;

export type AssignmentStatus =
  | "assigned"
  | "in_progress"
  | "submitted"
  | "reviewed";

export type AssetCategory =
  | "chair"
  | "table"
  | "monitor"
  | "computer"
  | "projector"
  | "printer"
  | "other";

export interface AssignmentDTO {
  id: UUID;
  campaign_id: UUID;
  room_id: UUID;
  user_id: UUID;
  room_label: string;
  status: AssignmentStatus;
}

export interface AssetDTO {
  id: UUID;
  inventory_number: string;
  category: AssetCategory;
  name: string;
  model: string | null;
  serial_number: string | null;
  room_id: UUID;
  photo_ids: UUID[];
}

export interface GroupDTO {
  id: UUID;
  category: AssetCategory;
  name: string;
  expected_quantity: number;
  unit: string;
  room_id: UUID;
}

export interface ChallengeDTO {
  code: string;
  issued_at_server: ISODateTime;
  valid_from: ISODateTime;
  valid_until: ISODateTime;
}

export interface SnapshotDTO {
  assignment_id: UUID;
  snapshot_version: number;
  room_id: UUID;
  assets: AssetDTO[];
  low_value_groups: GroupDTO[];
  challenge: ChallengeDTO | null;
}

export interface ScanDTO {
  assignment_id: UUID;
  client_event_id: UUID;
  created_at_client: ISODateTime | null;
  capture_id: UUID | null;
  code: string;
  code_type: "qr" | "barcode" | "datamatrix" | "manual";
}

export interface CountObservationDTO {
  assignment_id: UUID;
  client_event_id: UUID;
  created_at_client: ISODateTime | null;
  group_id: UUID;
  quantity: number;
  capture_ids: UUID[];
  comment: string;
}

export interface FindingDTO {
  assignment_id: UUID;
  client_event_id: UUID;
  created_at_client: ISODateTime | null;
  capture_id: UUID | null;
  kind: "extra" | "other_room" | "unidentified";
  asset_id: UUID | null;
  comment: string;
}

export interface ConfirmationDTO {
  assignment_id: UUID;
  client_event_id: UUID;
  created_at_client: ISODateTime | null;
  target_type: "asset" | "group" | "hypothesis" | "finding";
  target_id: UUID;
  analysis_run_id: UUID | null;
  decision: "present" | "not_present" | "uncertain" | "not_checked";
  quantity: number | null;
  comment: string;
  defects: Array<
    | "scratch"
    | "crack"
    | "dent"
    | "broken_part"
    | "other"
    | "uncertain"
  >;
}

export interface SubmitDTO {
  client_event_id: UUID;
  comment: string;
}

export type EventKind =
  | "scan"
  | "count"
  | "finding"
  | "confirmation"
  | "submit";

export type EventPayload =
  | ScanDTO
  | CountObservationDTO
  | FindingDTO
  | ConfirmationDTO
  | SubmitDTO;

export const OUTBOX_STATUSES = [
  "pending",
  "uploading",
  "uploaded",
  "failed_retryable",
  "failed_permanent",
] as const;

export type OutboxStatus = (typeof OUTBOX_STATUSES)[number];

export interface OutboxFailure {
  code: string;
  message: string;
}

export interface OutboxMetadata {
  status: OutboxStatus;
  attempt_count: number;
  next_attempt_at: ISODateTime | null;
  last_error: OutboxFailure | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface CaptureOutboxRecord extends OutboxMetadata {
  kind: "capture";
  client_capture_id: UUID;
  assignment_id: UUID;
  file: Blob;
  content_type: "image/jpeg" | "image/png";
  sha256: string;
  captured_at_client: ISODateTime | null;
  latitude: number | null;
  longitude: number | null;
  accuracy_m: number | null;
  server_capture_id: UUID | null;
  photo_uniqueness?: PhotoUniqueness | null;
}

export interface EventOutboxRecord extends OutboxMetadata {
  kind: "event";
  event_kind: EventKind;
  client_event_id: UUID;
  assignment_id: UUID;
  payload: EventPayload;
  capture_client_ids: UUID[];
  server_event_id: UUID | null;
  scan_receipt?: ScanReceiptDTO;
}

export type OutboxRecord = CaptureOutboxRecord | EventOutboxRecord;

export interface CaptureReceiptDTO {
  id: UUID;
  client_capture_id: UUID;
  assignment_id: UUID;
  sha256: string;
  received_at_server: ISODateTime;
  status: "queued" | "processing" | "completed" | "failed";
  phash?: string | null;
  uniqueness?: PhotoUniqueness | null;
}

export type PhotoUniqueness = "unique" | "exact_duplicate" | "similar";

export interface EventReceiptDTO {
  id: UUID;
  client_event_id: UUID;
  assignment_id: UUID;
  created_at_server: ISODateTime;
}

export interface ScanReceiptDTO extends EventReceiptDTO {
  match_status: "matched" | "unknown" | "ambiguous";
  asset: AssetDTO | null;
}

export interface EnqueueCaptureInput {
  assignment_id: UUID;
  file: Blob;
  client_capture_id?: UUID;
  captured_at_client?: ISODateTime | null;
  latitude?: number;
  longitude?: number;
  accuracy_m?: number;
}

export interface EnqueueEventInput {
  event_kind: EventKind;
  assignment_id: UUID;
  client_event_id: UUID;
  payload: EventPayload;
  /** Local photo IDs that must be uploaded before this event can be sent. */
  capture_client_ids?: UUID[];
}

export interface StatusUpdate {
  status: OutboxStatus;
  last_error?: OutboxFailure | null;
  next_attempt_at?: ISODateTime | null;
  server_id?: UUID;
  scan_receipt?: ScanReceiptDTO;
  photo_uniqueness?: PhotoUniqueness | null;
}
