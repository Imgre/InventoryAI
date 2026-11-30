# Распознавание: OCR, VLM и сопоставление с реестром

Модуль роли **5 (OCR + VLM + matching)**. Он не поднимает второй API и не
меняет официальный реестр: на вход приходит уже собранный AI-результат, на
выходе — тот же документ по `contracts/ai-result.schema.json` с предложениями
типов, кодов и кандидатов ОС.

## Что делает

- нормализует инвентарные и серийные номера (регистр, разделители, путаница
  кириллицы и латиницы);
- принимает коды из клиентских сканов (`qr`, `barcode`, `ocr`, `manual`) и из
  серверного OCR-адаптера;
- привязывает код к предмету по bbox; на кадре с несколькими объектами код без
  координат не угадывается;
- уточняет тип предмета через подключаемый VLM-классификатор;
- сравнивает фото с эталонами по SHA-256 и перцептивному dHash;
- ищет кандидатов в неизменяемом snapshot реестра и выставляет
  `suggested` / `ambiguous` / `unknown`;
- оставляет `ambiguous` при нескольких похожих ОС и никогда не подтверждает
  соответствие за человека;
- проверяет итоговый JSON по контракту; при нарушении бросает
  `RecognitionResultError` (безопасный `failed`, а не выдуманный результат).

## Чего не делает

- не запускает `UPDATE` реестра и не создаёт подтверждений;
- не пересчитывает детекции и `counts` (владелец — `services/vision`);
- не проверяет challenge/SHA-файла и дефекты (владелец — `services/verification`);
- не содержит выбранных весов OCR/VLM. Это осознанные точки расширения до PoC.

## Правила сопоставления

| Доказательство | `basis` | Статус |
| --- | --- | --- |
| Уникальный инвентарный номер | `inventory_number` | `suggested`, `needs_review: false` |
| Уникальный серийный номер | `serial_number` | `suggested`, `needs_review: false` |
| Один явный лидер по фото | `visual_similarity` | `suggested`, `needs_review: true` |
| Несколько близких по фото | `visual_similarity` | `ambiguous` |
| Только тип/аудитория | `category_context` | `suggested`/`ambiguous`, `needs_review: true` |
| Ничего не найдено | — | `unknown` |

Порог dHash (`0.78`) и зазор неоднозначности (`0.05`) — `ASSUMPTION` MVP.
Их нужно уточнить на реальных фото пилота; значения вынесены в
`MatchThresholds`.

## Подключение моделей

Интерфейсы лежат в `src/providers/base.py`:

```python
from services.recognition.src.providers import OcrCodeReader
from services.recognition.src.service import RecognitionService

service = RecognitionService(
    code_reader=OcrCodeReader(extract_text=my_ocr, name="paddle", version="3.0"),
    classifier=my_vlm_classifier,  # реализует ItemClassifier
)
result = service.enrich(draft_ai_result, registry=snapshot_assets, scans=scans)
```

`draft_ai_result` — результат CV-модуля; `registry` — `assets` из snapshot
задания. Модуль возвращает новый dict и не мутирует вход.

## Демо и тесты

```powershell
py -m services.recognition.demo
py -m services.recognition.demo --output .local/ai-result.json
py -m pytest -q tests/recognition
py -m services.recognition.src.service.result  # не требуется
```

Демо-сценарий: два монитора. У первого считан `INV-MON-001` — однозначное
предложение; у второго кода нет, а в аудитории ещё два одинаковых монитора —
`ambiguous`, выбор остаётся за человеком.
