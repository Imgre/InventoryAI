import { useState } from 'react';
import { ArrowRight } from 'lucide-react';
import { isAndroidApp, login, message, savedServer, type Session } from '../api';
import Brand from '../components/Brand';

export default function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [server, setServer] = useState(savedServer);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      onLogin(await login(username.trim(), password, server));
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login-page">
      <section className="login-panel">
      <Brand />
      <h1>Вход в систему</h1>
      <p className="hint">Используйте учётную запись сотрудника или администратора.</p>
      <form onSubmit={handleLogin} className="form">
        {isAndroidApp && <>
          <label htmlFor="login-server">Адрес сервера</label>
          <input id="login-server" type="text" inputMode="url"
            placeholder="http://192.168.1.10:18080" autoCapitalize="none" spellCheck={false}
            autoComplete="url" required value={server} onChange={(e) => setServer(e.target.value)} />
        </>}
        <label htmlFor="login-name">Логин</label>
        <input
          id="login-name"
          type="text"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
        />
        <label htmlFor="login-password">Пароль</label>
        <input
          id="login-password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        {error && <p className="notice" role="alert">{error}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? "Входим…" : "Войти"} <ArrowRight size={18} aria-hidden="true" />
        </button>
      </form>
      </section>
    </main>
  );
}
