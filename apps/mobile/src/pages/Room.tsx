import { useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { ArrowLeft, Box, Camera, QrCode, Upload } from "lucide-react";
import { api, isAndroidApp, matchInSnapshot, message } from "../api";
import PhotoCamera from "../components/PhotoCamera";
import type { AssignmentDTO, FindingDTO, ScanDTO, ScanReceiptDTO, SnapshotDTO } from "../offline";
import { uploadStatus, useRoomOutbox, useWorkspace } from "../workspace";

type HistoryEvent = {
  event_type: string;
  payload: { finding?: FindingDTO; asset?: ScanReceiptDTO["asset"]; match_status?: string };
};

const PAGE_SIZE = 50;

export default function Room() {
  const { id = "" } = useParams();
  return <RoomContent key={id} id={id} />;
}

function RoomContent({ id }: { id: string }) {
  const { session, store, sync } = useWorkspace();
  const [assignment, setAssignment] = useState<AssignmentDTO | null>(null);
  const [snapshot, setSnapshot] = useState<SnapshotDTO | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [assetLimit, setAssetLimit] = useState(PAGE_SIZE);
  const [recordLimit, setRecordLimit] = useState(PAGE_SIZE);
  const records = useRoomOutbox(id);
  const [history, setHistory] = useState<HistoryEvent[]>([]);
  const [localOnly, setLocalOnly] = useState(false);
  const { state } = useLocation();
  const [extra, setExtra] = useState<string>(state?.extraCode ?? "");

  useEffect(() => {
    let active = true;
    const load = () => {
      void api<{ events: HistoryEvent[] }>(`/assignments/${id}/history`, session.token)
        .then(data => {
          if (active) { setHistory(data.events); setLocalOnly(false); }
        }).catch(() => { if (active) setLocalOnly(true); });
    };
    load();
    window.addEventListener("online", load);
    return () => { active = false; window.removeEventListener("online", load); };
  }, [id, session.token]);

  const found = new Set<string>();
  const extras = new Map<string, string>();
  for (const { event_type, payload } of history) {
    if (event_type === "scan_recorded" && payload.match_status === "matched" && payload.asset)
      found.add(payload.asset.id);
    if (event_type === "finding_recorded" && payload.finding)
      extras.set(payload.finding.client_event_id, payload.finding.comment);
  }
  for (const record of records) {
    if (record.kind !== "event" || record.status === "failed_permanent") continue;
    if (record.event_kind === "finding") {
      extras.set(record.client_event_id, (record.payload as FindingDTO).comment);
    } else if (record.event_kind === "scan") {
      const matches = matchInSnapshot(snapshot?.assets ?? [], (record.payload as ScanDTO).code.trim());
      const asset = record.scan_receipt ? record.scan_receipt.asset : matches.length === 1 ? matches[0] : null;
      if (asset) found.add(asset.id);
    }
  }

  async function addExtra() {
    if (busy || !extra.trim()) return;
    setBusy(true);
    setError("");
    try {
      const payload: FindingDTO = {
        assignment_id: id, client_event_id: crypto.randomUUID(), created_at_client: new Date().toISOString(),
        kind: "extra", capture_id: null, asset_id: null, comment: extra.trim(),
      };
      await (await store).enqueueEvent({
        event_kind: "finding", assignment_id: id, client_event_id: payload.client_event_id, payload,
      });
      setExtra("");
      sync();
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    let active = true;
    void (async () => {
      const db = await store;
      const item = await db.getAssignment(id);
      if (active) setAssignment(item);
      const cached = await db.getSnapshot(id);
      const data = cached ?? await api<SnapshotDTO>(`/assignments/${id}/snapshot`, session.token);
      if (!cached) await db.cacheSnapshot(data);
      if (active) setSnapshot(data);
    })().catch((error) => { if (active) setError(message(error)); });
    return () => { active = false; };
  }, [id, session, store]);

  const savePhoto = async (file: Blob) => {
    setError("");
    setBusy(true);
    try {
      await (await store).enqueueCapture({
        assignment_id: id,
        file,
        captured_at_client: new Date().toISOString(),
      });
      sync();
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(false);
    }
  };

  const canRecord = session.role === "inspector" &&
    assignment?.status !== "submitted" && assignment?.status !== "reviewed";

  return (
    <main className="container">
      <Link className="btn btn-back" to="/assignments"><ArrowLeft size={20} /> К заданиям</Link>
      <h1>{assignment?.room_label ?? "Помещение"}</h1>
      {error && <p className="notice" role="alert">{error}</p>}
      {!snapshot && !error && <p role="status">Загружаем реестр…</p>}
      {snapshot && canRecord && (
        <div className="camera-section">
          <Link className="btn btn-primary btn-large" to={`/room/${id}/scanner`}>
            <QrCode size={24} /> Сканировать код
          </Link>
          {isAndroidApp ? (
            <button type="button" className="btn btn-secondary btn-large"
              onClick={() => setCameraOpen(true)} disabled={busy || cameraOpen}>
              <Camera size={24} /> {busy ? "Сохраняем фото…" : "Сделать фото"}
            </button>
          ) : (
            <label className="btn btn-secondary btn-large camera-label">
              <Camera size={24} /> {busy ? "Сохраняем фото…" : "Сделать фото"}
              <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void savePhoto(file);
              }} aria-label="Сделать фото" className="hidden-input" disabled={busy} />
            </label>
          )}
        </div>
      )}
      {cameraOpen && canRecord && <PhotoCamera
        onClose={() => setCameraOpen(false)}
        onPhoto={(photo) => {
          setCameraOpen(false);
          void savePhoto(photo);
        }} />}
      {snapshot && (
        <>
          {localOnly && <p className="hint">Не удалось обновить историю. Показаны доступные на устройстве записи.</p>}
          <h2>Найдено по списку · {found.size} из {snapshot.assets.length}</h2>
          {snapshot.assets.filter(a => found.has(a.id)).map(a => (
            <article key={a.id} className="card">
              <h3>{a.name}</h3><p className="mono">{a.inventory_number}</p>
            </article>
          ))}
          <h2>Найдено вне списка · {extras.size}</h2>
          {Array.from(extras, ([key, text]) => <article key={key} className="card">{text}</article>)}
          {canRecord && <form className="card list" onSubmit={e => { e.preventDefault(); void addExtra(); }}>
            <label htmlFor="extra">Что нашли вне списка?</label>
            <input id="extra" autoFocus={Boolean(state?.extraCode)} value={extra} disabled={busy} maxLength={1200}
              onChange={e => setExtra(e.target.value)} placeholder="Например, монитор Dell, № 1842" />
            <button type="submit" className="btn btn-secondary" disabled={busy || !extra.trim()}>Добавить находку</button>
            <p>Находка сохранится в задании. Реестр останется без изменений.</p>
          </form>}
          <h2>Осталось проверить · {snapshot.assets.length - found.size}</h2>
          {snapshot.assets.length === 0 && <p>В реестре помещения нет объектов с номерами.</p>}
          <div className="list">
            {snapshot.assets.filter(a => !found.has(a.id)).slice(0, assetLimit).map((asset) => (
              <article className="card media-card" key={asset.id}>
                <span className="media-icon"><Box size={20} aria-hidden="true" /></span>
                <div className="media-body">
                  <h3>{asset.name}</h3>
                  <p>Инв. номер <span className="mono">{asset.inventory_number}</span></p>
                  {asset.model && <p>Модель {asset.model}</p>}
                  {asset.serial_number && <p>Серийный номер {asset.serial_number}</p>}
                </div>
              </article>
            ))}
            {snapshot.assets.length - found.size > assetLimit && (
              <button type="button" className="btn btn-secondary" onClick={() => setAssetLimit(assetLimit + PAGE_SIZE)}>
                Показать ещё имущество
              </button>
            )}
          </div>
        </>
      )}
      {records.length > 0 && (
        <>
          <div className="toolbar">
            <h2>Записи на этом телефоне</h2>
            <button type="button" className="btn btn-quiet" onClick={sync}><Upload size={16} /> Отправить</button>
          </div>
          <ul className="list unstyled">
            {records.slice(0, recordLimit).map((record) => (
              <li className="card" key={record.kind === "capture" ? record.client_capture_id : record.client_event_id}>
                <h3>{record.kind === "capture" ? "Фотография" : record.scan_receipt?.asset?.name ??
                  (record.event_kind === "scan" ? (record.payload as ScanDTO).code :
                    record.event_kind === "finding" ? (record.payload as FindingDTO).comment : "Событие")}</h3>
                <p>{uploadStatus(record)}</p>
              </li>
            ))}
            {records.length > recordLimit && (
              <li><button type="button" className="btn btn-secondary" onClick={() => setRecordLimit(recordLimit + PAGE_SIZE)}>
                Показать ещё записи
              </button></li>
            )}
          </ul>
        </>
      )}
    </main>
  );
}
