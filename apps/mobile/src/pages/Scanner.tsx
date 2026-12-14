import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Html5Qrcode, Html5QrcodeSupportedFormats, type Html5QrcodeResult } from "html5-qrcode";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, ImageUp, ScanLine } from "lucide-react";
import { matchInSnapshot, message } from "../api";
import type { EventOutboxRecord, ScanDTO, SnapshotDTO } from "../offline";
import { CODE_TYPE_LABELS, OUTBOX_CHANGED, uploadStatus, useWorkspace } from "../workspace";

const FORMATS = [
  Html5QrcodeSupportedFormats.QR_CODE,
  Html5QrcodeSupportedFormats.DATA_MATRIX,
  Html5QrcodeSupportedFormats.CODE_128,
  Html5QrcodeSupportedFormats.CODE_39,
  Html5QrcodeSupportedFormats.CODE_93,
  Html5QrcodeSupportedFormats.EAN_13,
  Html5QrcodeSupportedFormats.EAN_8,
  Html5QrcodeSupportedFormats.UPC_A,
  Html5QrcodeSupportedFormats.UPC_E,
  Html5QrcodeSupportedFormats.ITF,
  Html5QrcodeSupportedFormats.CODABAR,
];
type OnCode = (code: string, type: ScanDTO["code_type"]) => void;
function codeType(decoded: Html5QrcodeResult): ScanDTO["code_type"] {
  switch (decoded.result.format?.format) {
    case Html5QrcodeSupportedFormats.QR_CODE: return "qr";
    case Html5QrcodeSupportedFormats.DATA_MATRIX: return "datamatrix";
    default: return "barcode";
  }
}

function CameraReader({ onCode }: { onCode: OnCode }) {
  const reader = useId();
  const fileReader = useId();
  const [error, setError] = useState("");
  const [fileError, setFileError] = useState("");
  const [manual, setManual] = useState("");

  useEffect(() => {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      const timer = window.setTimeout(() => setError("Камера доступна по HTTPS после установки сертификата сервера."), 0);
      return () => window.clearTimeout(timer);
    }
    let disposed = false;
    let done = false;
    let scanner: Html5Qrcode | undefined;
    const cameraRoot = document.getElementById(reader);
    let cameraChange = Promise.resolve();
    const updateCamera = () => {
      cameraChange = cameraChange.then(async () => {
        if (disposed || document.hidden) {
          if (scanner?.isScanning) {
            await scanner.stop();
          } else {
            // The stream can be attached before the decoder reports that it is scanning.
            const stream = cameraRoot?.querySelector("video")?.srcObject;
            if (stream instanceof MediaStream) stream.getTracks().forEach((track) => track.stop());
          }
          return;
        }
        if (done || scanner?.isScanning) return;
        setError("");
        scanner = new Html5Qrcode(reader, { formatsToSupport: FORMATS, verbose: false });
        await scanner.start(
          { facingMode: "environment" },
          {
            fps: 8,
            qrbox: (width, height) => ({ width: Math.floor(width * 0.9), height: Math.floor(height * 0.75) }),
            videoConstraints: { facingMode: "environment", width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15 } },
          },
          (code, decoded) => {
            if (disposed || document.hidden || done) return;
            done = true;
            onCode(code, codeType(decoded));
          },
          () => undefined,
        );
      }).catch((cause) => {
        if (!disposed && !document.hidden) {
          setError("Камера недоступна. Проверьте разрешение в браузере или выберите изображение.");
          console.warn("Camera operation failed", cause);
        }
      });
    };
    document.addEventListener("visibilitychange", updateCamera);
    updateCamera();
    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", updateCamera);
      updateCamera();
    };
  }, [reader, onCode]);

  async function scanFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setFileError("");
    const scanner = new Html5Qrcode(fileReader, { formatsToSupport: FORMATS, verbose: false });
    try {
      const decoded = await scanner.scanFileV2(file, false);
      onCode(decoded.decodedText, codeType(decoded));
    } catch {
      setFileError("Код на изображении не прочитан.");
    } finally {
      scanner.clear();
    }
  }

  return (
    <>
      <p className="hint">Поместите QR-код, Data Matrix или штрихкод целиком в рамку.</p>
      {error && <p role="alert" className="notice">{error}</p>}
      <div id={reader} className="reader" />
      <div id={fileReader} hidden />
      <label className="btn btn-secondary btn-large camera-label">
        <ImageUp size={19} /> Считать с изображения
        <input aria-label="Считать с изображения" className="hidden-input" type="file" accept="image/*" onChange={scanFile} />
      </label>
      {fileError && <p role="alert" className="notice">{fileError}</p>}
      <details>
        <summary>Ввести код вручную</summary>
        <form className="form" onSubmit={(event) => {
          event.preventDefault();
          if (manual.trim()) onCode(manual.trim(), "manual");
        }}>
          <input required aria-label="Код" maxLength={1024} value={manual} onChange={(event) => setManual(event.target.value)} />
          <button type="submit" className="btn btn-secondary">Сохранить код</button>
        </form>
      </details>
    </>
  );
}

export default function Scanner() {
  const { id = "" } = useParams();
  const { store, sync } = useWorkspace();
  const [scan, setScan] = useState<ScanDTO | null>(null);
  const [snapshot, setSnapshot] = useState<SnapshotDTO | null>(null);
  const [error, setError] = useState("");
  const locked = useRef(false);
  const [saved, setSaved] = useState<EventOutboxRecord | null>(null);
  const eventId = scan?.client_event_id;

  useEffect(() => {
    if (!eventId) return;
    let active = true;
    const refresh = () => {
      void store.then((db) => db.getEvent(eventId)).then((record) => {
        if (active) setSaved(record);
      }).catch(() => undefined);
    };
    window.addEventListener(OUTBOX_CHANGED, refresh);
    refresh();
    return () => {
      active = false;
      window.removeEventListener(OUTBOX_CHANGED, refresh);
    };
  }, [eventId, store]);

  useEffect(() => {
    let active = true;
    void store.then((db) => db.getSnapshot(id)).then((data) => {
      if (active) setSnapshot(data);
    }).catch(() => undefined);
    return () => { active = false; };
  }, [id, store]);

  const recordScan = useCallback<OnCode>((value, type) => {
    if (locked.current) return;
    const code = value.trim();
    if (!code || code.length > 1024) {
      setError("Код должен содержать от 1 до 1024 символов.");
      return;
    }
    locked.current = true;
    setError("");
    const payload: ScanDTO = {
      assignment_id: id,
      client_event_id: crypto.randomUUID(),
      created_at_client: new Date().toISOString(),
      capture_id: null,
      code,
      code_type: type,
    };
    setScan(payload);
    void store.then((db) => db.enqueueEvent({
      event_kind: "scan",
      assignment_id: id,
      client_event_id: payload.client_event_id,
      payload,
    })).then(sync).catch((error) => setError(message(error)));
  }, [id, store, sync]);

  const receipt = saved?.scan_receipt;
  const localMatches = scan && snapshot ? matchInSnapshot(snapshot.assets, scan.code) : null;
  const asset = receipt ? receipt.asset : localMatches?.length === 1 ? localMatches[0] : null;
  const ambiguous = receipt ? receipt.match_status === "ambiguous" : (localMatches?.length ?? 0) > 1;

  return (
    <main className="container">
      <Link className="btn btn-back" to={`/room/${id}`}><ArrowLeft size={20} /> К помещению</Link>
      <h1>Сканирование кода</h1>
      {error && <p role="alert" className="notice">{error}</p>}
      {!scan ? <CameraReader onCode={recordScan} /> : (
        <section className="scan-result" aria-live="polite">
          <div className="result-mark"><ScanLine size={25} aria-hidden="true" /></div>
          <p className="hint">{CODE_TYPE_LABELS[scan.code_type]} <strong className="mono">{scan.code}</strong></p>
          {asset ? (
            <>
              <h2>{asset.name}</h2>
              <p>Инв. номер {asset.inventory_number}</p>
              {asset.model && <p>Модель {asset.model}</p>}
              {asset.serial_number && <p>Серийный номер {asset.serial_number}</p>}
            </>
          ) : (receipt || localMatches) && (
            <p>{ambiguous ? "В реестре найдено несколько объектов с этим кодом." : "Код не найден в реестре помещения."}</p>
          )}
          {!asset && !ambiguous && (receipt || localMatches) && (
            <Link className="btn btn-secondary" to={`/room/${id}#extra`} state={{ extraCode: scan.code }}>
              Отметить вне списка
            </Link>
          )}
          {!error && <p role="status" className={`status ${saved?.status === "uploaded" ? "status-good"
            : saved?.status === "failed_permanent" ? "status-bad" : "status-process"}`}>
            {saved ? uploadStatus(saved) : "Сохраняем на телефоне…"}
          </p>}
          <button type="button" className="btn btn-primary btn-large" onClick={() => {
            locked.current = false;
            setScan(null);
            setSaved(null);
            setError("");
          }}>Сканировать ещё</button>
        </section>
      )}
    </main>
  );
}
