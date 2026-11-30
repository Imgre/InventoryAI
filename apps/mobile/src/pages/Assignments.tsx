import { useNavigate } from 'react-router-dom';

const MOCK_ASSIGNMENTS = [
  { id: '1', room: 'Аудитория 101', floor: '1 этаж', status: 'Не начато' },
  { id: '2', room: 'Кабинет 205', floor: '2 этаж', status: 'В процессе' },
];

export default function Assignments() {
  const navigate = useNavigate();

  return (
    <div className="container">
      <h1>Мои задания</h1>
      <div className="list">
        {MOCK_ASSIGNMENTS.map((item) => (
          <div key={item.id} className="card" onClick={() => navigate('/room')}>
            <h3>{item.room}</h3>
            <p>{item.floor}</p>
            <span className={`status ${item.status === 'В процессе' ? 'status-process' : ''}`}>
              {item.status}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
