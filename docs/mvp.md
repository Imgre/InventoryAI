# Запуск локального MVP InventoryAI

## Установка APK для показа на Android

Подключите ноутбук к точке доступа телефона и запустите `./infra/start-mvp.ps1 -HttpTest`. На чистом ноутбуке сначала выполните команды подготовки из следующего раздела. Режим HTTP предназначен для тестовых данных и демоаккаунтов.

Установите APK на Android. На экране входа введите адрес из строки `Open on the phone`, логин `demo-inspector` и значение `DEMO_INSPECTOR_PASSWORD` из `.local/.env` на ноутбуке. Разрешите камеру, а на Android 17 также доступ к локальной сети. Админка доступна на ноутбуке по тому же адресу с `/admin`.

Для самостоятельной сборки нужны Android SDK с платформой API 37 и JDK 21 или новее. Из корня репозитория выполните:

```powershell
cd apps/mobile
npm ci
npm run build
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

Файл сборки появится в `apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk` относительно корня репозитория.

## Тестовый показ по Wi-Fi без сертификата

На новом Windows-компьютере нужны Git, Python 3.12+ и запущенный Docker Desktop с Linux-контейнерами. Подключите компьютер к точке доступа телефона. Для первого скачивания и сборки нужен интернет.

```powershell
git clone -b mvp-integration https://github.com/Imgre/InventoryAI.git
cd InventoryAI
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r services/api/requirements.txt
./infra/start-mvp.ps1 -HttpTest -Build
```

Скрипт напечатает адрес приложения `http://IP_НОУТБУКА:18080` и адрес админки. Он запустит демореестр и создаст отдельные пароли. При последующих запусках используйте `./infra/start-mvp.ps1 -HttpTest`. Если определение Wi-Fi не сработало, возьмите IPv4 нужного интерфейса из `ipconfig` и передайте его через `-LanIp`.

На Android откройте в Chrome `chrome://flags/#unsafely-treat-insecure-origin-as-secure`. Впишите ровно адрес приложения из вывода скрипта, с `http://` и портом, выберите **Enabled** и нажмите **Relaunch**. Затем откройте этот адрес, войдите как `demo-inspector` и разрешите камеру. Используйте демонстрационные учётные записи в своей локальной сети. После показа верните флаг в **Default**. [Тестирование HTTP-адреса в Chromium](https://new.chromium.org/Home/chromium-security/deprecating-powerful-features-on-insecure-origins/)

На ноутбуке добавьте к адресу `/admin` и войдите как `demo-admin`. Пароли выводятся из корня проекта следующими командами.

```powershell
$local = Get-Content .local/.env -Raw | ConvertFrom-StringData
$local.DEMO_INSPECTOR_PASSWORD
$local.DEMO_ADMIN_PASSWORD
```

В режиме показа только с ноутбука запустите `./infra/start-mvp.ps1 -HttpTest -LanIp 127.0.0.1` и откройте `http://localhost:18080`. Этот адрес подходит для камеры ноутбука. При первом запуске добавьте `-Build`.

## Подготовка ноутбука

Из корня репозитория в PowerShell. Нужны запущенный Docker Desktop с Linux-контейнерами и Python 3.12 или новее. Для первой подготовки скачайте зависимости и образы с интернетом.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r services/api/requirements.txt
./infra/start-mvp.ps1 -Build
```

Скрипт определяет IPv4 активного Wi-Fi, выпускает сертификат и публикует HTTPS на этом адресе. Он запускает PostgreSQL, SeaweedFS, FastAPI и Caddy, применяет миграции и загружает демореестр. Если Wi-Fi ещё не подключён, можно собрать и запустить стенд с `-Build -LanIp 127.0.0.1`, а после подключения к точке доступа запустить повторно. Для последующих запусков обойдитесь без `-Build`. Compose использует готовые образы и локальные тома.

## Подключение телефона

1. Включите на телефоне точку доступа Wi-Fi. Подключите к ней ноутбук и выполните `./infra/start-mvp.ps1`. При нескольких активных Wi-Fi-адресах возьмите IPv4 ноутбука в выводе `ipconfig` для нужного интерфейса и передайте его параметром `-LanIp`.
2. Передайте на телефон файл `.local/lan-ca.crt`, например по USB, и установите его как доверенный корневой CA. На Android найдите в настройках «Установить сертификат» и выберите «Сертификат центра сертификации». На iPhone установите профиль и включите полное доверие к сертификату **InventoryAI Local CA** в разделе «Основные → Об этом устройстве → Доверие сертификатам». [Настройки iPhone](https://support.apple.com/en-us/102390)
3. Откройте в Chrome или Safari HTTPS-адрес из строки `Open on the phone`. Разрешите камеру. Если страница не открывается, проверьте, что точка доступа допускает связь с ноутбуком, и что брандмауэр Windows разрешает входящий TCP на порт 8443 на интерфейсе точки доступа.
4. Войдите как `demo-inspector`. Следующая команда выводит пароль из файла, созданного на ноутбуке.

   ```powershell
   (Get-Content .local/.env -Raw | ConvertFrom-StringData).DEMO_INSPECTOR_PASSWORD
   ```

При смене IPv4 повторите `./infra/start-mvp.ps1` и откройте новый URL. Корневой CA сохраняется. IndexedDB привязана к адресу сайта. Отправьте очередь перед переходом на новый IP. Первый вход и загрузка реестра требуют связи с ноутбуком. После этого PWA открывается без связи, а очередь отправляется при её восстановлении, пока приложение открыто.

## Демонстрация

Откройте задание для аудитории 101, нажмите **Сканировать код** и наведите камеру на одну из этикеток с экрана ноутбука или распечатки. Под карточкой объекта дождитесь **Сохранено на сервере**. Для проверки фото нажмите **Сделать фото**. Статус загрузки и отметки о повторах показаны в записях помещения.

| QR · DEMO-MONITOR | Data Matrix · DEMO-MONITOR | Code 128 · DEMO-COMPUTER |
| --- | --- | --- |
| ![QR-код DEMO-MONITOR](demo-labels/monitor-qr.png) | ![Data Matrix DEMO-MONITOR](demo-labels/monitor-datamatrix.png) | ![Штрихкод DEMO-COMPUTER](demo-labels/computer-code128.png) |

## Админка

Откройте тот же HTTPS-адрес на ноутбуке, добавив `/admin`, и войдите как `demo-admin`. Пароль уже создан на ноутбуке.

```powershell
(Get-Content .local/.env -Raw | ConvertFrom-StringData).DEMO_ADMIN_PASSWORD
```

В журнале есть поиск по сотруднику, помещению, коду и названию объекта. На вкладке **Сканы** видны формат, карточка и результат поиска в реестре. **Открыть** показывает детали записи. На вкладке **Фото** доступны оригинал и результаты SHA-256 и pHash. Кнопка **Обновить** загружает новые записи, поступившие с телефонов.

### Что сохраняется

Сервер ищет точное совпадение строки с инвентарным или серийным номером в зафиксированном реестре задания. Сканы с неизвестным или неоднозначным кодом также попадают в историю. ИИ, OCR и автоматический подсчёт исключены из сценария.

Сканы хранятся в PostgreSQL как события `scan_recorded`. Оригиналы JPEG/PNG сохраняются в SeaweedFS, метаданные и хеши — в PostgreSQL. Проверка фото действует в пределах задания. SHA-256 выявляет побайтовые повторы, pHash отмечает похожие снимки при расстоянии Хэмминга до 6 бит. Оба результата отображаются как отметки, фото сохраняется. Для фото, загруженных до миграции `0002`, сравнение использует имеющийся SHA-256.

## Проверки

```powershell
docker compose --env-file .local/.env -f infra/compose.yaml run --build --rm test
Push-Location apps/mobile
npm ci
npm run typecheck
npm run lint
npm run test:offline
Pop-Location
```

Для сквозного теста с мобильным профилем Edge и двумя записями видеопотока установите тестовые зависимости. В аргументе передайте HTTPS-адрес из вывода запуска.

```powershell
.venv/Scripts/python.exe -m pip install playwright qrcode python-barcode
.venv/Scripts/python.exe tests/e2e/mvp.py --url 'https://IP_НОУТБУКА:8443'
```

Тест проверяет вход, реестр, скан QR, Data Matrix и Code 128 через `getUserMedia`, сохранение в истории PostgreSQL, открытие PWA без сети, отправку очереди после восстановления связи, проверку фото и просмотр оригинала в админке. Для HTTPS он проверяет цепочку TLS локальным CA. Для `-HttpTest` передайте выведенный HTTP-адрес.
