import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { BrowserRouter, Navigate, Outlet, Route, Routes } from "react-router-dom";
import { getApiBase, readSession, savedServer, saveSession, type Session } from "./api";
import { OFFLINE_DB_NAME, OfflineStore, OfflineSyncEngine } from "./offline";
import { OUTBOX_CHANGED, WorkspaceContext, type Workspace } from "./workspace";
import Login from "./pages/Login";
import Assignments from "./pages/Assignments";
import Room from "./pages/Room";
import Brand from "./components/Brand";

const Scanner = lazy(() => import("./pages/Scanner"));
const Registry = lazy(() => import("./pages/Registry"));
const Admin = lazy(() => import("./pages/Admin"));
const loadingPage = <main className="container"><p role="status">Загружаем экран…</p></main>;

function SignedIn({ session, signOut }: { session: Session; signOut: () => void }) {
  const [notice, setNotice] = useState("");
  const [workspace, setWorkspace] = useState<Workspace | null>(null);

  useEffect(() => {
    let active = true;
    const server = savedServer();
    const scope = server ? `${server}-${session.id}` : session.id;
    const store = OfflineStore.open(`${OFFLINE_DB_NAME}-${scope}`);
    const changed = () => window.dispatchEvent(new Event(OUTBOX_CHANGED));
    const failed = () => {
      if (active) setNotice("Не удалось открыть локальную очередь.");
    };
    const engine = store.then((db) => new OfflineSyncEngine(db, {
      apiBaseUrl: getApiBase(),
      getAccessToken: () => session.token,
      onResult: (result) => {
        if (!active) return;
        changed();
        if (result.state === "auth_required") {
          setNotice("Сеанс истёк. Войдите снова для отправки очереди.");
        }
      },
    }));
    void engine.then((value) => {
      if (!active) return;
      setWorkspace({
        session, store, signOut,
        sync: () => {
          changed();
          void value.syncOnce().catch(failed);
        },
      });
      value.start();
    }).catch(failed);
    return () => {
      active = false;
      void engine.then(async (value) => {
        value.stop();
        await value.drain();
        (await store).close();
      }).catch(() => undefined);
    };
  }, [session, signOut]);

  return (
    <WorkspaceContext.Provider value={workspace}>
      <header className="topbar"><div className="topbar-inner">
        <Brand /><span className="account-name">{session.username}</span>
      </div></header>
      {notice && <div className="notice" role="alert">{notice} <button onClick={signOut}>Войти снова</button></div>}
      {workspace
        ? <Outlet />
        : !notice && <main className="container"><p role="status">Открываем локальное хранилище…</p></main>}
    </WorkspaceContext.Provider>
  );
}

function App() {
  const [session, setSession] = useState(readSession);
  const registryOnly = session?.role === "registry_reader" || session?.role === "registry_editor";
  const actions = useMemo(() => ({
    signIn: (value: Session) => { saveSession(value); setSession(value); },
    signOut: () => { saveSession(null); setSession(null); },
  }), []);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={session ? <Navigate to={session.role === "admin" ? "/admin" : registryOnly ? "/registry" : "/assignments"} replace /> : <Login onLogin={actions.signIn} />} />
        <Route path="/admin" element={session?.role === "admin"
          ? <Suspense fallback={loadingPage}><Admin session={session} signOut={actions.signOut} /></Suspense>
          : <Navigate to="/" replace />} />
        <Route path="/registry" element={session && (registryOnly || session.role === "admin")
          ? <Suspense fallback={loadingPage}><Registry session={session} signOut={actions.signOut} /></Suspense>
          : <Navigate to="/" replace />} />
        <Route element={session && !registryOnly ? <SignedIn key={session.id} session={session} signOut={actions.signOut} /> : <Navigate to="/" replace />}>
          <Route path="/assignments" element={<Assignments />} />
          <Route path="/room/:id" element={<Room />} />
          <Route path="/room/:id/scanner" element={<Suspense fallback={loadingPage}><Scanner /></Suspense>} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
