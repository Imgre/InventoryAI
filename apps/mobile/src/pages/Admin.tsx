import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine, ArrowLeft, ArrowRight, Camera, CheckCircle2, ChevronRight,
  LogOut, RefreshCw, ScanLine, Search, X,
} from "lucide-react";
import { api, loadPhoto, message, type Session } from "../api";
import { Link } from "react-router-dom";
import Brand from "../components/Brand";
import type { AssetDTO, PhotoUniqueness, ScanDTO, ScanReceiptDTO } from "../offline";
import { CODE_TYPE_LABELS } from "../workspace";

type Kind = "scan" | "photo";
type Details =
  | Pick<ScanDTO, "code" | "code_type" | "capture_id"> &
    Pick<ScanReceiptDTO, "match_status" | "asset"> & { kind: "scan" }
  | { kind: "photo"; capture_id: string; sha256: string; phash: string | null; uniqueness: PhotoUniqueness | null };

interface ActivityItem {
  id: string;
  assignment_id: string;
  employee: string;
  room_label: string;
  received_at_server: string;
  created_at_client: string | null;
  details: Details;
}

interface Activity {
  scans: number;
  matched: number;
  photos: number;
  page_size: number;
  items: ActivityItem[];
}

const MATCH = {
  matched: "Совпадение",
  unknown: "Не найден",
  ambiguous: "Неоднозначно",
};
const PHOTO: Record<PhotoUniqueness, string> = {
  unique: "Уникальное фото", exact_duplicate: "Точный повтор", similar: "Похожее фото",
};
const DATE = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
});

function activityName(details: Details) {
  return details.kind === "scan" ? details.code : "Фотография";
}

function Outcome({ details }: { details: Details }) {
  if (details.kind === "photo") {
    return <span className={`status ${details.uniqueness === "unique" ? "status-good" : details.uniqueness ? "status-process" : ""}`}>
      {details.uniqueness ? PHOTO[details.uniqueness] : "Принято сервером"}
    </span>;
  }
  const tone = { matched: "status-good", unknown: "status-bad", ambiguous: "status-process" };
  return <span className={`status ${tone[details.match_status]}`}>{MATCH[details.match_status]}</span>;
}

function AssetDetails({ asset }: { asset: AssetDTO | null }) {
  return asset && (
    <>
      <dt>Объект</dt><dd>{asset.name}</dd>
      <dt>Инвентарный номер</dt><dd className="mono">{asset.inventory_number}</dd>
      {asset.model && <><dt>Модель</dt><dd>{asset.model}</dd></>}
      {asset.serial_number && <><dt>Серийный номер</dt><dd className="mono">{asset.serial_number}</dd></>}
    </>
  );
}

function PhotoPreview({ id, token }: { id: string; token: string }) {
  const [preview, setPreview] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    let url = "";
    void loadPhoto(id, token).then((blob) => {
      if (!active) return;
      url = URL.createObjectURL(blob);
      setPreview(url);
    }).catch((failure) => {
      if (active) setError(message(failure));
    });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, token]);
  if (error) return <p className="notice" role="alert">{error}</p>;
  if (!preview) return <p className="hint" role="status">Загружаем оригинал…</p>;
  return (
    <figure className="photo-evidence">
      <img src={preview} alt="Оригинал фото сотрудника" />
      <a className="btn btn-secondary" href={preview} download><ArrowDownToLine size={17} /> Скачать оригинал</a>
    </figure>
  );
}

function ActivityDialog({ item, token, onClose }: {
  item: ActivityItem; token: string; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  const { details } = item;
  return (
    <dialog ref={dialog} className="activity-dialog" aria-labelledby="activity-title" onClose={onClose}>
      <div className="toolbar dialog-heading">
        <h2 id="activity-title">{details.kind === "scan" ? "Детали скана" : "Детали фотографии"}</h2>
        <form method="dialog"><button className="btn btn-quiet icon-button" aria-label="Закрыть"><X size={21} /></button></form>
      </div>
      <Outcome details={details} />
      <dl className="detail-list">
        <dt>Сотрудник</dt><dd>{item.employee}</dd>
        <dt>Помещение</dt><dd>{item.room_label}</dd>
        <dt>Принято сервером</dt><dd>{DATE.format(new Date(item.received_at_server))} (локальное время)</dd>
        {item.created_at_client && <><dt>Время на устройстве</dt><dd>{DATE.format(new Date(item.created_at_client))}</dd></>}
        {details.kind === "scan" ? (
          <>
            <dt>Считанный код</dt><dd className="mono">{details.code}</dd>
            <dt>Формат</dt><dd>{CODE_TYPE_LABELS[details.code_type]}</dd>
            <AssetDetails asset={details.asset} />
          </>
        ) : (
          <>
            <dt>SHA-256</dt><dd className="mono">{details.sha256}</dd>
            {details.phash && <><dt>pHash</dt><dd className="mono">{details.phash}</dd></>}
          </>
        )}
        <dt>ID записи</dt><dd className="mono">{item.id}</dd>
      </dl>
      {details.capture_id && <PhotoPreview id={details.capture_id} token={token} />}
    </dialog>
  );
}

export default function Admin({ session, signOut }: { session: Session; signOut: () => void }) {
  const [kind, setKind] = useState<Kind>("scan");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<ActivityItem | null>(null);

  function load() {
    setError("");
    setActivity(null);
    setReload((value) => value + 1);
  }

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams({ kind, q: query, page: String(page) });
    void api<Activity>(`/admin/activity?${params}`, session.token).then((data) => {
      if (active) setActivity(data);
    }).catch((failure) => {
      if (active) setError(message(failure));
    });
    return () => { active = false; };
  }, [session.token, kind, query, page, reload]);

  const total = activity ? (kind === "scan" ? activity.scans : activity.photos) : 0;
  const pageCount = activity ? Math.max(1, Math.ceil(total / activity.page_size)) : 1;
  const stats = [
    { name: "Сканы", count: activity?.scans, Icon: ScanLine },
    { name: "Совпадения в реестре", count: activity?.matched, Icon: CheckCircle2 },
    { name: "Фотографии", count: activity?.photos, Icon: Camera },
  ];

  return (
    <>
      <header className="topbar"><div className="topbar-inner admin-topbar">
        <Brand />
        <div className="toolbar">
          <span className="account-name">{session.username}</span>
          <button type="button" className="btn btn-header" onClick={signOut}><LogOut size={17} /> Выйти</button>
        </div>
      </div></header>
      <main className="admin-page">
        <Link className="btn btn-secondary" to="/registry">Реестр объектов →</Link>
        <div className="page-heading toolbar">
          <div>
            <h1>Журнал инвентаризации</h1>
            <p className="hint">Сканы и фотографии, полученные локальным сервером.</p>
          </div>
          <button type="button" className="btn btn-secondary" onClick={load}><RefreshCw size={17} /> Обновить</button>
        </div>
        <div className="stats">
          {stats.map(({ name, count, Icon }) => (
            <div className="stat" key={name}>
              <span className="media-icon"><Icon size={20} aria-hidden="true" /></span>
              <div><p>{name}</p><strong>{count ?? "—"}</strong></div>
            </div>
          ))}
        </div>
        <section className="journal" aria-label="Записи сотрудников">
          <div className="journal-filters">
            <div className="segmented" aria-label="Тип записи">
              <button type="button" aria-pressed={kind === "scan"} onClick={() => {
                if (kind !== "scan") { setKind("scan"); setPage(1); load(); }
              }}><ScanLine size={17} /> Сканы</button>
              <button type="button" aria-pressed={kind === "photo"} onClick={() => {
                if (kind !== "photo") { setKind("photo"); setPage(1); load(); }
              }}><Camera size={17} /> Фото</button>
            </div>
            <form className="journal-search" onSubmit={(event) => {
              event.preventDefault();
              setPage(1);
              setQuery(search.trim());
              load();
            }}>
              <input type="search" aria-label="Поиск по журналу" maxLength={255}
                placeholder="Сотрудник, помещение или код"
                value={search} onChange={(event) => setSearch(event.target.value)} />
              <button className="btn btn-secondary" type="submit"><Search size={17} /> Найти</button>
            </form>
          </div>
          {error && <p className="journal-message notice" role="alert">{error}</p>}
          {!activity && !error && <p className="journal-message hint" role="status">Загружаем журнал…</p>}
          {activity?.items.length === 0 && <p className="journal-message hint">Записей по этому запросу нет.</p>}
          {activity && activity.items.length > 0 && (
            <table className="activity-table">
              <thead><tr><th>Сотрудник</th><th>Код / запись</th><th>{kind === "scan" ? "Объект и результат" : "Проверка фото"}</th><th>Принято сервером</th><th>Детали</th></tr></thead>
              <tbody>
                {activity.items.map((item) => {
                  const { details } = item;
                  return (
                    <tr key={item.id}>
                      <td><strong>{item.employee}</strong><small>{item.room_label}</small></td>
                      <td><span className={details.kind === "scan" ? "mono" : ""}>{activityName(details)}</span>
                        <small>{details.kind === "scan" ? CODE_TYPE_LABELS[details.code_type] : `SHA-256 ${details.sha256.slice(0, 12)}…`}</small></td>
                      <td>{details.kind === "scan" && details.asset && <strong>{details.asset.name}</strong>}
                        <Outcome details={details} /></td>
                      <td><time dateTime={item.received_at_server}>{DATE.format(new Date(item.received_at_server))}</time></td>
                      <td><button type="button" className="btn btn-quiet details-button"
                        aria-label={`Детали: ${activityName(details)}, ${item.employee}`} onClick={() => setSelected(item)}>
                        Открыть <ChevronRight size={17} />
                      </button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          {activity && total > 0 && (
            <div className="journal-pagination toolbar">
              <span>Записей {total}</span>
              {pageCount > 1 && <div className="toolbar">
                <button type="button" className="btn btn-secondary icon-button" aria-label="Предыдущая страница"
                  disabled={page === 1} onClick={() => { setPage(page - 1); load(); }}><ArrowLeft size={17} /></button>
                <span>{page} из {pageCount}</span>
                <button type="button" className="btn btn-secondary icon-button" aria-label="Следующая страница"
                  disabled={page >= pageCount} onClick={() => { setPage(page + 1); load(); }}><ArrowRight size={17} /></button>
              </div>}
            </div>
          )}
        </section>
      </main>
      {selected && <ActivityDialog item={selected} token={session.token} onClose={() => setSelected(null)} />}
    </>
  );
}
