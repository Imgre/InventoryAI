# Локальный API

Первый этап охватывает вход, текущего пользователя, проверку связи, назначения, снимки учётного состава, исходные и эталонные фото и историю назначения. Сохранённые кадры получают статус `queued`. Анализ, сканы, ручные подсчёты, находки, подтверждения, submit и review входят в следующие этапы.

## Запуск

Выполнить из корня репозитория с Python 3.12+ и запущенным Docker. На Windows команды рассчитаны на PowerShell.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r services/api/requirements-dev.txt
.venv/Scripts/python.exe -m infra.local_setup
docker compose --env-file .local/.env -f infra/compose.yaml up -d --build
docker compose --env-file .local/.env -f infra/compose.yaml run --rm seed
```

На Linux и macOS использовать `.venv/bin/python`. `infra.local_setup` создаёт в игнорируемом каталоге `.local` разные RSA-ключи для TLS и JWT и случайные пароли демоаккаунтов. Повторный вызов сохраняет существующие ключи и пароли. Compose запускает Alembic перед API и публикует HTTPS на `https://localhost:8443`. PostgreSQL и SeaweedFS доступны только внутри сети Compose. Демо-реестр содержит два ОС, восемь учётных стульев и назначение для `demo-inspector`. Тестовые аккаунты из seed предназначены для локального стенда.

## Запросы

```powershell
$local = Get-Content .local/.env -Raw | ConvertFrom-StringData
$ca = (Resolve-Path .local/tls-cert.pem).Path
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

Для загрузки подставить путь к своему JPEG. Для PNG заменить MIME-тип на `image/png`.

```powershell
$file = (Resolve-Path 'photo.jpg').Path
$clientId = [guid]::NewGuid()
$sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant()
$receipt = curl.exe -fsS --cacert $ca -H $auth -F "assignment_id=$id" -F "client_capture_id=$clientId" -F "sha256=$sha" -F "file=@$file;type=image/jpeg" "$base/captures" | ConvertFrom-Json
curl.exe -fsS --cacert $ca -H $auth "$base/photos/$($receipt.id)" -o received.jpg
curl.exe -fsS --cacert $ca -H $auth "$base/assignments/$id/history"
```

Первая отправка возвращает `201` и квитанцию со статусом `queued`. Повтор с тем же `client_capture_id` и телом возвращает `200` и тот же серверный ID. Если данные изменились, сервер отвечает `409`. История включает создание назначения и приём каждого уникального кадра.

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

`alembic/versions/0001_initial_inventory_and_captures.py` создаёт реестр, назначения, снимки, кадры и аудит. Интеграционные тесты поднимают отдельную схему PostgreSQL и временный S3-бакет для каждого теста.

```powershell
.venv/Scripts/python.exe tests/contracts/validate_contracts.py
.venv/Scripts/python.exe -m ruff check services shared infra tests/integration
.venv/Scripts/python.exe -m mypy --ignore-missing-imports --exclude services/api/alembic/ services shared infra/local_setup.py
docker compose --env-file .local/.env -f infra/compose.yaml run --build --rm test
```

Для рабочего сервера нужен сертификат, которому доверяют телефоны. Локальный конфиг использует самоподписанный сертификат и один процесс API с лимитом попыток входа на IP. Решения об окне challenge, доступе контролёра и пределах загрузки описаны в [ADR-0001](../../docs/adr/ADR-0001-api-bootstrap.md).
