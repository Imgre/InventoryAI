import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Box, Camera, QrCode, Upload } from "lucide-react";
import { api, isAndroidApp, message } from "../api";
import PhotoCamera from "../components/PhotoCamera";
import type { AssignmentDTO, ScanDTO, SnapshotDTO } from "../offline";
import { uploadStatus, useRoomOutbox, useWorkspace } from "../workspace";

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
          <h2>Список имущества</h2>
          {snapshot.assets.length === 0 && <p>В реестре помещения нет объектов с номерами.</p>}
          <div className="list">
            {snapshot.assets.slice(0, assetLimit).map((asset) => (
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
            {snapshot.assets.length > assetLimit && (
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
                  (record.event_kind === "scan" ? (record.payload as ScanDTO).code : "Событие")}</h3>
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
