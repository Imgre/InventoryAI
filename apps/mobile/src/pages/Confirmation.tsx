import { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { ArrowLeft, Check, X, Loader2, Sparkles } from 'lucide-react';

export default function Confirmation() {
  const navigate = useNavigate();
  const location = useLocation();
  const scannedCode = location.state?.code || "INV-UNKNOWN";

  const [isAiThinking, setIsAiThinking] = useState(true);
  const [result, setResult] = useState<string | null>(null);

  // Имитация работы ИИ (ждем 2 секунды)
  useEffect(() => {
    const timer = setTimeout(() => {
      setIsAiThinking(false);
    }, 2000);
    return () => clearTimeout(timer);
  }, []);

  const handleConfirm = (isMatch: boolean) => {
    setResult(isMatch ? 'confirmed' : 'rejected');
  };

  if (result) {
    return (
      <div className="container center-screen">
        <h2 style={{ textAlign: 'center', marginBottom: '20px' }}>
          {result === 'confirmed' ? '✅ Объект подтвержден!' : '❌ Объект отклонен'}
        </h2>
        <p style={{ textAlign: 'center', color: '#666', marginBottom: '30px' }}>
          {result === 'confirmed'
            ? 'Данные сохранены в локальную очередь синхронизации.'
            : 'Вы сможете указать правильный объект вручную.'}
        </p>
        <button className="btn btn-primary btn-large" onClick={() => navigate('/room')}>
          Вернуться в аудиторию
        </button>
      </div>
    );
  }

  return (
    <div className="container">
      <button className="btn btn-back" onClick={() => navigate('/room')}>
        <ArrowLeft size={20} /> Назад
      </button>

      <div className="ai-box">
        <div className="ai-header">
          <Sparkles size={24} color="#8a2be2" />
          <h2>Анализ ИИ</h2>
        </div>

        <p className="scanned-code">Считанный код: <strong>{scannedCode}</strong></p>

        {isAiThinking ? (
          <div className="ai-loading">
            <Loader2 className="spinner" size={40} color="#007bff" />
            <p>Нейросеть анализирует изображение...</p>
          </div>
        ) : (
          <div className="ai-result-block">
            <p style={{ marginBottom: '10px' }}>ИИ предполагает, что это:</p>
            <h3 style={{ fontSize: '22px', color: '#333', marginBottom: '5px' }}>Стул офисный</h3>
            <p style={{ color: '#28a745', fontWeight: 'bold', marginBottom: '20px' }}>
              Уверенность: 87%
            </p>

            <div className="ai-actions">
              <button className="btn btn-success" onClick={() => handleConfirm(true)}>
                <Check size={20} /> Да, это он
              </button>
              <button className="btn btn-danger" onClick={() => handleConfirm(false)}>
                <X size={20} /> Нет, другое
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
