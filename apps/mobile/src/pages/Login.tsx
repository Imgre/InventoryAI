import { useState } from 'react';
import { login, message, type Session } from '../api';

export default function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      onLogin(await login(username.trim(), password));
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="container center-screen">
      <h1>Вход в систему</h1>
      <form onSubmit={handleLogin} className="form">
        <input
          type="text"
          placeholder="Логин"
          aria-label="Логин"
          autoComplete="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
        />
        <input
          type="password"
          placeholder="Пароль"
          aria-label="Пароль"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        {error && <p role="alert">{error}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>Войти</button>
      </form>
    </div>
  );
}
