import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Camera, ArrowLeft, CheckCircle, QrCode } from 'lucide-react';

const MOCK_ASSETS = [
  { id: 'a1', name: 'Стол офисный', inv: 'INV-001' },
  { id: 'a2', name: 'Стул', inv: 'INV-002' },
  { id: 'a3', name: 'Монитор', inv: 'INV-003' },
];

export default function Room() {
  const navigate = useNavigate();
  const [photo, setPhoto] = useState<string | null>(null);

  const handlePhotoUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      const imageUrl = URL.createObjectURL(file);
      setPhoto(imageUrl);
    }
  };

  return (
    <div className="container">
      <button className="btn btn-back" onClick={() => navigate('/assignments')}>
        <ArrowLeft size={20} /> Назад
      </button>
      <h1>Аудитория 101</h1>

      <div className="camera-section">
        {photo ? (
          <div className="photo-preview-container">
            <img src={photo} alt="Снимок" className="photo-preview" />
            <p className="success-text"><CheckCircle size={16} /> Фото добавлено в очередь</p>
            <button className="btn btn-secondary" onClick={() => setPhoto(null)}>Сделать еще</button>
          </div>
        ) : (
          <label className="btn btn-primary btn-large camera-label">
            <Camera size={24} /> Сделать фото
            <input
              type="file"
              accept="image/*"
              capture="environment"
              onChange={handlePhotoUpload}
              className="hidden-input"
            />
          </label>
        )}

        {/* Кнопка сканера */}
        <button
          className="btn btn-secondary btn-large"
          style={{ marginTop: '10px' }}
          onClick={() => navigate('/scanner')}
        >
          <QrCode size={24} /> Сканировать код
        </button>
      </div>

      <h2>Список имущества</h2>
      <div className="list">
        {MOCK_ASSETS.map((asset) => (
          <div key={asset.id} className="card">
            <h3>{asset.name}</h3>
            <p>Инв. номер: {asset.inv}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
