import { useEffect, useState } from 'react';
import { Html5Qrcode } from 'html5-qrcode';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';

export default function Scanner() {
  const navigate = useNavigate();
  const [scanResult, setScanResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Используем Html5Qrcode (без Scanner), чтобы управлять камерой напрямую
    const html5QrCode = new Html5Qrcode("reader");

    const startCamera = async () => {
      try {
        await html5QrCode.start(
          { facingMode: "environment" }, // Задняя камера
          {
            fps: 10,
            qrbox: { width: 250, height: 250 },
          },
          (decodedText) => {
            // Успех! Код распознан
            setScanResult(decodedText);
            html5QrCode.stop().catch(err => console.error(err));
          },
          () => {
            // Ошибки сканирования (когда код не в фокусе) игнорируем
          }
        );
      } catch (err) {
        setError("Не удалось получить доступ к камере. Разрешите доступ в настройках браузера.");
        console.error(err);
      }
    };

    startCamera();

    // Очистка при переходе на другую страницу
    return () => {
      if (html5QrCode.isScanning) {
        html5QrCode.stop().catch(err => console.error("Failed to stop scanner", err));
      }
    };
  }, []);

  return (
    <div className="container">
      <button className="btn btn-back" onClick={() => navigate('/room')}>
        <ArrowLeft size={20} /> Назад в аудиторию
      </button>
      <h1>Сканирование QR</h1>

      {error && <p style={{ color: 'red', marginBottom: '10px' }}>{error}</p>}

      {!scanResult ? (
        <>
          <p style={{ marginBottom: '20px', color: '#666' }}>
            Наведите камеру на QR-код.
          </p>
          {/* Сюда библиотека вставит поток с камеры */}
          <div id="reader" style={{ width: '100%', borderRadius: '12px', overflow: 'hidden' }}></div>
        </>
      ) : (
        <div className="scan-result">
          <p>✅ Распознан код:</p>
          <strong>{scanResult}</strong>
          <button
            className="btn btn-primary"
            style={{ marginTop: '15px', width: '100%' }}
            onClick={() => navigate('/confirmation', { state: { code: scanResult } })}
          >
            Перейти к анализу ИИ
          </button>
        </div>
      )}
    </div>
  );
}
