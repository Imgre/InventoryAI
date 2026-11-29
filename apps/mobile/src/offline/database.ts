export const OFFLINE_DB_NAME = "inventory-photoverify";
export const OFFLINE_DB_VERSION = 1;

export const OFFLINE_STORES = {
  assignments: "assignments",
  snapshots: "snapshots",
  captures: "captures",
  events: "events",
} as const;

export type OfflineStoreName =
  (typeof OFFLINE_STORES)[keyof typeof OFFLINE_STORES];

function createSchema(database: IDBDatabase): void {
  if (!database.objectStoreNames.contains(OFFLINE_STORES.assignments)) {
    const assignments = database.createObjectStore(OFFLINE_STORES.assignments, {
      keyPath: "id",
    });
    assignments.createIndex("by_status", "status", { unique: false });
  }

  if (!database.objectStoreNames.contains(OFFLINE_STORES.snapshots)) {
    database.createObjectStore(OFFLINE_STORES.snapshots, {
      keyPath: "assignment_id",
    });
  }

  if (!database.objectStoreNames.contains(OFFLINE_STORES.captures)) {
    const captures = database.createObjectStore(OFFLINE_STORES.captures, {
      keyPath: "client_capture_id",
    });
    captures.createIndex("by_assignment_id", "assignment_id", {
      unique: false,
    });
    captures.createIndex("by_status", "status", { unique: false });
    captures.createIndex("by_created_at", "created_at", { unique: false });
  }

  if (!database.objectStoreNames.contains(OFFLINE_STORES.events)) {
    const events = database.createObjectStore(OFFLINE_STORES.events, {
      keyPath: "client_event_id",
    });
    events.createIndex("by_assignment_id", "assignment_id", {
      unique: false,
    });
    events.createIndex("by_status", "status", { unique: false });
    events.createIndex("by_created_at", "created_at", { unique: false });
    events.createIndex("by_kind", "event_kind", { unique: false });
  }
}

export function openOfflineDatabase(
  name = OFFLINE_DB_NAME,
): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(
      new Error("IndexedDB недоступна в этом окружении."),
    );
  }

  return new Promise((resolve, reject) => {
    const request = indexedDB.open(name, OFFLINE_DB_VERSION);

    request.onupgradeneeded = () => {
      createSchema(request.result);
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
    request.onerror = () => {
      reject(request.error ?? new Error("Не удалось открыть IndexedDB."));
    };
    request.onblocked = () => {
      reject(new Error("Открытие IndexedDB заблокировано другим окном."));
    };
  });
}

export function deleteOfflineDatabase(name = OFFLINE_DB_NAME): Promise<void> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(
      new Error("IndexedDB недоступна в этом окружении."),
    );
  }

  return new Promise((resolve, reject) => {
    const request = indexedDB.deleteDatabase(name);
    request.onsuccess = () => resolve();
    request.onerror = () => {
      reject(request.error ?? new Error("Не удалось удалить IndexedDB."));
    };
    request.onblocked = () => {
      reject(new Error("Удаление IndexedDB заблокировано другим окном."));
    };
  });
}

export function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => {
      reject(request.error ?? new Error("Ошибка операции IndexedDB."));
    };
  });
}

export function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => {
      reject(transaction.error ?? new Error("Транзакция IndexedDB отменена."));
    };
    transaction.onerror = () => {
      reject(transaction.error ?? new Error("Ошибка транзакции IndexedDB."));
    };
  });
}

export async function runTransaction<T>(
  database: IDBDatabase,
  stores: OfflineStoreName[],
  mode: IDBTransactionMode,
  operation: (transaction: IDBTransaction) => Promise<T>,
): Promise<T> {
  const transaction = database.transaction(stores, mode);
  const completion = transactionDone(transaction);

  try {
    const result = await operation(transaction);
    await completion;
    return result;
  } catch (error) {
    try {
      transaction.abort();
    } catch {
      // The transaction may already have been aborted by IndexedDB.
    }
    await completion.catch(() => undefined);
    throw error;
  }
}
