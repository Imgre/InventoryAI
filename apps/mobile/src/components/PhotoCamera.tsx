import { useEffect, useRef, useState } from "react";
import { Camera, X } from "lucide-react";

export default function PhotoCamera({ onPhoto, onClose }: {
  onPhoto: (photo: Blob) => void;
  onClose: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let stream: MediaStream | undefined;
    void Promise.resolve().then(() => navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1600 }, height: { ideal: 1200 } },
      audio: false,
    })).then((source) => {
      if (active && video.current) {
        stream = source;
        video.current.srcObject = source;
      } else {
        source.getTracks().forEach((track) => track.stop());
      }
    }).catch(() => {
      if (active) setError("Камера недоступна. Проверьте разрешение в настройках Android.");
    });
    return () => {
      active = false;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  function capture() {
    const preview = video.current;
    if (!preview?.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = preview.videoWidth;
    canvas.height = preview.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      setError("Не удалось сохранить кадр.");
      return;
    }
    context.drawImage(preview, 0, 0);
    setReady(false);
    canvas.toBlob((photo) => {
      if (photo) onPhoto(photo);
      else {
        setError("Не удалось сохранить кадр.");
        setReady(true);
      }
    }, "image/jpeg", 0.94);
  }

  return (
    <section className="card photo-camera" aria-label="Камера для фото">
      {error && <p className="notice" role="alert">{error}</p>}
      <video ref={video} muted autoPlay playsInline onPlaying={() => setReady(true)} />
      <div className="toolbar">
        <button type="button" className="btn btn-primary" onClick={capture} disabled={!ready}>
          <Camera size={19} /> Сохранить фото
        </button>
        <button type="button" className="btn btn-quiet" onClick={onClose}><X size={19} /> Закрыть</button>
      </div>
    </section>
  );
}
