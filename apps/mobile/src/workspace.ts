import { createContext, useContext, useEffect, useState } from "react";
import type { Session } from "./api";
import type { OfflineStore, OutboxRecord, ScanDTO } from "./offline";

export const CODE_TYPE_LABELS: Record<ScanDTO["code_type"], string> = {
  qr: "QR-код", barcode: "Штрихкод", datamatrix: "Data Matrix", manual: "Ручной ввод",
};

export interface Workspace {
  session: Session;
  store: Promise<OfflineStore>;
  sync: () => void;
  signOut: () => void;
}

export const WorkspaceContext = createContext<Workspace | null>(null);
export const OUTBOX_CHANGED = "inventory-outbox-changed";

export function useWorkspace() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("Workspace is unavailable.");
  return workspace;
}

export function useRoomOutbox(id: string) {
  const { store } = useWorkspace();
  const [records, setRecords] = useState<OutboxRecord[]>([]);
  useEffect(() => {
    let active = true;
    const refresh = () => {
      void store.then((db) => db.listOutbox()).then((items) => {
        if (active) setRecords(items.filter((item) => item.assignment_id === id).reverse());
      }).catch(() => undefined);
    };
    window.addEventListener(OUTBOX_CHANGED, refresh);
    refresh();
    return () => {
      active = false;
      window.removeEventListener(OUTBOX_CHANGED, refresh);
    };
  }, [store, id]);
  return records;
}

export function uploadStatus(record: OutboxRecord): string {
  if (record.status === "uploaded") {
    if (record.kind === "capture" && record.photo_uniqueness === "exact_duplicate") {
      return "Сохранено на сервере · точный повтор по SHA-256";
    }
    if (record.kind === "capture" && record.photo_uniqueness === "similar") {
      return "Сохранено на сервере · похожее фото по pHash";
    }
    return "Сохранено на сервере";
  }
  if (record.status === "failed_permanent") {
    return record.last_error?.message ?? "Сервер отклонил запись";
  }
  if (record.status === "uploading") return "Отправляется";
  return "В очереди на телефоне";
}
