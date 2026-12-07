# Локальный API

API поддерживает вход, проверку связи, назначения, снимки учётного состава, сканы, исходные и эталонные фотографии и историю назначения. Для локального запуска с мобильным приложением используйте [руководство по MVP](../../docs/mvp.md).

## Запуск

Выполнить из корня репозитория с Python 3.12+ и запущенным Docker. На Windows команды рассчитаны на PowerShell.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r services/api/requirements-dev.txt
.venv/Scripts/python.exe -m infra.local_setup
$env:INVENTORY_JWT_PEM = Get-Content .local/jwt.pem -Raw
docker compose --env-file .local/.env -f infra/compose.yaml up -d --build
Remove-Item Env:INVENTORY_JWT_PEM
docker compose --env-file .local/.env -f infra/compose.yaml run --rm seed
```

На Linux и macOS используйте `.venv/bin/python` и передайте ключ только команде `up` через `INVENTORY_JWT_PEM="$(cat .local/jwt.pem)" docker compose …`. `infra.local_setup` создаёт локальный CA, сертификат Caddy, ключ JWT и случайные пароли демоаккаунтов в игнорируемом каталоге `.local`. Compose передаёт ключ JWT в API как секрет, запускает Alembic перед API и публикует PWA и API через Caddy на `https://localhost:8443`. PostgreSQL и SeaweedFS доступны внутри сети Compose.

## Запросы

```powershell
$local = Get-Content .local/.env -Raw | ConvertFrom-StringData
$ca = (Resolve-Path .local/lan-ca.pem).Path
$base = 'https://localhost:8443/api/v1'
$body = @{ username = 'demo-inspector'; password = $local.DEMO_INSPECTOR_PASSWORD } | ConvertTo-Json -Compress
$token = $body | curl.exe -fsS --cacert $ca -H 'Content-Type: application/json' --data-binary '@-' "$base/auth/login" | ConvertFrom-Json
$auth = "Authorization: Bearer $($token.access_token)"

curl.exe -fsS --cacert $ca -H $auth "$base/health"
curl.exe -fsS --cacert $ca -H $auth "$base/me"
$assignments = curl.exe -fsS --cacert $ca -H $auth "$base/assignments" | ConvertFrom-Json
$id = $assignments[0].id
curl.exe -fsS --cacert $ca -H $auth "$base/assignments/$id/snapshot"
```

`/health` отвечает `{"status":"ok"}` с токеном и `401 UNAUTHORIZED` без него. Назначение можно создать с токеном `demo-admin` POST-запросом на `/assignments` с полями `campaign_id`, `room_id` и `user_id` из списка назначений. Успех возвращает `201` и назначение со статусом `assigned`.

Для записи QR-кода демомонитора используйте следующий запрос.

```powershell
$scan = @{
    assignment_id = $id
    client_event_id = [guid]::NewGuid().ToString()
    created_at_client = $null
    capture_id = $null
    code = 'DEMO-MONITOR'
    code_type = 'qr'
} | ConvertTo-Json -Compress
$scan | curl.exe -fsS --cacert $ca -H $auth -H 'Content-Type: application/json' --data-binary '@-' "$base/observations/scans"
```

Ответ `201` содержит `id`, `client_event_id`, `assignment_id`, `created_at_server`, `match_status: "matched"` и объект `asset` с карточкой монитора. Повтор запроса с тем же телом возвращает `200` и ту же квитанцию. При неизвестном коде `match_status` равен `unknown`, а `asset` равен `null`.

Для Data Matrix клиент передаёт `code_type: "datamatrix"` и считанное значение в `code`. Сопоставление использует те же поля реестра, что и QR.

Журнал администратора получает данные через `GET /api/v1/admin/activity?kind=scan&q=demo-inspector&page=1`. Записи упорядочены по времени приёма сервером. В ответе есть счётчики, размер страницы и массив `items`. Для фото укажите `kind=photo`. Оригинал открывается через `/api/v1/photos/{capture_id}` с токеном администратора.

Для загрузки подставить путь к своему JPEG. Для PNG заменить MIME-тип на `image/png`.

```powershell
$file = (Resolve-Path 'photo.jpg').Path
$clientId = [guid]::NewGuid()
$sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant()
$receipt = curl.exe -fsS --cacert $ca -H $auth -F "assignment_id=$id" -F "client_capture_id=$clientId" -F "sha256=$sha" -F "file=@$file;type=image/jpeg" "$base/captures" | ConvertFrom-Json
curl.exe -fsS --cacert $ca -H $auth "$base/photos/$($receipt.id)" -o received.jpg
curl.exe -fsS --cacert $ca -H $auth "$base/assignments/$id/history"
```

Первая отправка возвращает `201` и квитанцию со статусом `completed`, полями `sha256`, `phash` и `uniqueness`. Повтор с тем же `client_capture_id` и телом возвращает `200` и прежнюю квитанцию. Если данные изменились, сервер отвечает `409`. Каждая принятая фотография отражается в истории.

## Код и проверки

Каждая предметная область имеет собственную папку. В `src/api/` лежат HTTP-маршруты, в `src/service/` — бизнес-логика.

```text
services/
├── auth_service/src/
│   ├── api/auth_router.py
│   └── service/auth_service.py
├── assignment_service/src/
│   ├── api/assignment_router.py
│   └── service/assignment_service.py
├── capture_service/src/
│   ├── api/capture_router.py
│   └── service/capture_service.py
└── api/
    ├── main.py          # подключает три роутера к FastAPI
    ├── dependencies.py  # сервисы и текущий пользователь для контроллеров
    ├── handlers/        # сообщения об ошибках и серверные traceback
    ├── middleware.py    # идентификатор запроса, заголовки и лимиты
    ├── schemas.py       # DTO публичного API
    ├── models/          # ORM-модели общей БД
    ├── repositories/    # запросы SQLAlchemy
    ├── uow.py           # транзакция бизнес-операции
    └── alembic/         # миграции
```

Общие для сервисов настройки, время UTC, ошибки и адаптер S3 находятся в `shared/` в корне репозитория.

Фронт показывает `error.message` и при наличии подсвечивает поля из `error.details.fields`. Для обращения в поддержку можно скопировать `error.details.request_id`. Этот же идентификатор приходит в заголовке `X-Request-ID`. Найти запись запроса и traceback серверного сбоя в PowerShell можно так:

```powershell
docker compose --env-file .local/.env -f infra/compose.yaml logs api | Select-String -SimpleMatch '<request_id>' -Context 0,40
```

`0001` создаёт реестр, назначения, снимки, кадры и аудит. `0002` добавляет pHash, результат проверки фото и ключ идемпотентности для событий сканирования. Интеграционные тесты поднимают отдельную схему PostgreSQL и временный S3-бакет для каждого теста.

```powershell
.venv/Scripts/python.exe tests/contracts/validate_contracts.py
.venv/Scripts/python.exe -m ruff check services shared infra tests/integration
.venv/Scripts/python.exe -m mypy --ignore-missing-imports --exclude services/api/alembic/ services shared infra/local_setup.py
docker compose --env-file .local/.env -f infra/compose.yaml run --build --rm test
```

Caddy завершает TLS и передаёт запросы одному процессу API с лимитом попыток входа на IP. Процедура установки доверенного локального CA описана в [руководстве по MVP](../../docs/mvp.md).
