import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronRight, DoorOpen, LogOut } from "lucide-react";
import { ApiError, api, message } from "../api";
import type { AssignmentDTO, SnapshotDTO } from "../offline";
import { useWorkspace } from "../workspace";

const STATUS: Record<AssignmentDTO["status"], string> = {
  assigned: "Назначено",
  in_progress: "В процессе",
  submitted: "Передано на сверку",
  reviewed: "Проверено",
};

export default function Assignments() {
  const { session, store, signOut } = useWorkspace();
  const [items, setItems] = useState<AssignmentDTO[] | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    void (async () => {
      const db = await store;
      const cached = await db.listAssignments();
      if (active && cached.length) setItems(cached);
      try {
        const assignments = await api<AssignmentDTO[]>("/assignments", session.token);
        if (!active) return;
        setItems(assignments);
        await db.cacheAssignments(assignments);
        // Bound memory use when many rooms need their first offline snapshot.
        const batchSize = 3;
        for (let offset = 0; offset < assignments.length; offset += batchSize) {
          await Promise.allSettled(assignments.slice(offset, offset + batchSize).map(async ({ id }) => {
            if (await db.hasSnapshot(id)) return;
            const snapshot = await api<SnapshotDTO>(`/assignments/${id}/snapshot`, session.token);
            await db.cacheSnapshot(snapshot);
          }));
        }
      } catch (error) {
        if (!active) return;
        setItems(cached);
        setNotice(error instanceof ApiError && error.status === 0 && cached.length
          ? "Показаны загруженные ранее задания."
          : message(error));
      }
    })().catch((error) => { if (active) setNotice(message(error)); });
    return () => { active = false; };
  }, [session, store]);

  return (
    <main className="container">
      <div className="toolbar">
        <h1>Мои задания</h1>
        <button className="btn btn-quiet" onClick={signOut}><LogOut size={17} /> Выйти</button>
      </div>
      {notice && <p role="status" className="notice">{notice}</p>}
      {!items && !notice && <p role="status">Загружаем задания…</p>}
      {items?.length === 0 && <p>Назначений пока нет.</p>}
      <div className="list">
        {items?.map((item) => (
          <Link className="card media-card" key={item.id} to={`/room/${item.id}`}>
            <span className="media-icon"><DoorOpen size={22} aria-hidden="true" /></span>
            <div className="media-body">
              <h3>{item.room_label}</h3>
              <span className={`status ${item.status === "in_progress" ? "status-process" : ""}`}>
                {STATUS[item.status]}
              </span>
            </div>
            <ChevronRight className="muted" size={20} aria-hidden="true" />
          </Link>
        ))}
      </div>
    </main>
  );
}
