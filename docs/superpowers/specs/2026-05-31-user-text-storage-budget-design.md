# Учёт и лимит текстового объёма на пользователя

**Дата:** 2026-05-31
**Статус:** утверждён, готов к плану реализации

## Проблема

Админская страница Storage (`/admin/storage`) показывает объём по пользователям только для **картинок** (trade images на диске + journal images на диске). Текстовые поля в БД не видны и ничем не ограничены в сумме.

Существующие пер-строчные капы ограничивают одну запись, но не суммарный объём на пользователя:

| Поле | Текущий кап на запись | Лимит количества записей |
|------|----------------------|--------------------------|
| `daily_notes.content` | 1 000 000 символов (~1 МБ) | одна на дату (`uq user_id+date`) — за 5 лет ~1800 |
| `journal_templates.content` | 1 000 000 символов (~1 МБ) | без лимита |
| `trades.notes` | 20 000 символов (~20 КБ) | без лимита (тысячи ручных трейдов) |

Злоумышленник может залить гигабайты текста, раздувая БД. Самый тяжёлый **легитимный** пользователь ≈ 12 МБ текста.

## Цели

1. **Видимость:** показать суммарный текстовый объём по каждому пользователю в админке.
2. **Защита:** ввести суммарный пер-юзерский бюджет текста; при превышении блокировать ручное сохранение нового текста.

Не-цели: учёт коротких полей (`setup`, `emotion`, `market_context`, `tags`) — они enum-подобные и малы; блокировка синка/импорта.

## Решения (утверждены)

- **Модель:** суммарный бюджет на пользователя (вариант A).
- **Потолок:** единый **50 МБ** текста на пользователя (без тиров free/pro).
- **Пер-строчный кап заметки и шаблона:** снизить 1 МБ → **256 КБ** (262 144).
- **Учитываемые поля:** `daily_notes.content` + `journal_templates.content` + `trades.notes`.
- **Админка:** одна колонка «Text» + карточка-сводка; текст входит в общий Total; подсветка строки (≥80% — янтарь, ≥100% — красный).
- **Код ошибки при превышении:** HTTP **413 Content Too Large** с JSON-`detail`.

## Измерение объёма

Считаем **байты UTF-8**, не символы (для кириллицы символы занижают вдвое). Диалект-зависимое выражение длины:

- **PostgreSQL** (прод): `func.octet_length(col)`
- **SQLite** (dev/тесты): `func.length(func.cast(col, LargeBinary))` — байты, а не символы

Хелпер `_text_len(col)` в новом модуле выбирает выражение по `db.bind.dialect.name`.

## Архитектура

### Новый модуль `backend/text_budget.py`

Изолированная единица, единственная ответственность — считать и проверять текстовый бюджет.

```python
USER_TEXT_BUDGET_MB  # из config.settings, дефолт 50
TEXT_BUDGET_BYTES = USER_TEXT_BUDGET_MB * 1024 * 1024

def _text_len(col):
    """SQLAlchemy-выражение байтовой длины, зависит от диалекта."""

def current_text_bytes(db, user_id) -> int:
    """SUM(_text_len(...)) по daily_notes.content + journal_templates.content
       + trades.notes, фильтр user_id. coalesce → 0. Три дешёвых запроса
       по индексированному user_id."""

def enforce_text_budget(db, user_id, old_bytes: int, new_bytes: int) -> None:
    """Если new_bytes <= old_bytes — выходим без проверки (всегда разрешаем
       урезать/править вниз, даже если юзер уже за лимитом).
       Иначе: projected = current_text_bytes(db, uid) - old_bytes + new_bytes;
       if projected > TEXT_BUDGET_BYTES: raise HTTPException(413, detail=...)."""
```

`old_bytes` считает вызывающий код из уже загруженной существующей записи (`len(existing.content.encode("utf-8"))`), `new_bytes` — из входных данных. Так избегаем возни с `exclude` в запросе.

### config.py

Добавить `USER_TEXT_BUDGET_MB: int = 50` (паттерн как у `MAX_UPLOAD_SIZE_MB`), читается из `.env`.

### Точки вызова `enforce_text_budget` (только ручной ввод, все под `get_current_user`)

| Эндпоинт | Файл | old_bytes | new_bytes |
|----------|------|-----------|-----------|
| `PUT /journal/{date}` (`upsert_note`) | `routers/journal.py` | байты существующей заметки или 0 | `len(data.content.encode())` |
| create шаблона | `routers/journal.py` | 0 | `len(data.content.encode())` |
| update шаблона | `routers/journal.py` | байты текущего `tpl.content` | `len(data.content.encode())` |
| `POST /trades/` (`create_trade`) | `routers/trades.py` | 0 | `len((data.notes or "").encode())` — только если `notes` задан |
| `PATCH /trades/{trade_id}` (`update_trade`) | `routers/trades.py` | байты текущего `trade.notes` | `len(data.notes.encode())` — только если `notes` присутствует в payload |

Проверку ставим **после** загрузки существующей записи и **до** `db.commit()`.

**Освобождены от проверки:** CSV/XLSX/ZIP-импорт (`import-csv`, `import-mapped`) и фоновые/ручные синк-потоки (MT5/Bybit/Binance/cTrader) — реальные брокерские данные, не абьюз; блокировать их недопустимо.

### Пер-строчные капы

В `routers/journal.py`:
- `DailyNoteIn.content`: `Field(max_length=1_000_000)` → `Field(max_length=262_144)`
- `TemplateIn.content`: `Field(max_length=1_000_000)` → `Field(max_length=262_144)`

Кап символьный (так работает Pydantic `max_length`); суммарный бюджет — байтовый и остаётся главным барьером. Существующие длинные записи не ломаются: кап применяется только при новом сохранении, а правка «вниз» всегда разрешена бюджет-хелпером.

### Админка — бэкенд (`routers/admin.py`, `_calc_storage`)

После сборки `user_map` (там уже есть все юзеры, включая без картинок):
- три grouped `SUM(_text_len(...))` по `user_id` → `text_by_user[uid]`
- в каждый `user_map[uid]`: `text_bytes` (default 0), `text_mb = round(.../MB, 2)`
- `total_bytes += text_bytes`, пересчитать `total_mb`
- в `result` добавить `text_total_bytes`, `text_total_mb` (для карточки-сводки)

Кеш `_calc_storage` (TTL) переиспользуется — три SUM-запроса дешёвые.

### Админка — фронтенд (`app/admin/storage/page.tsx`)

- `StorageUser`: добавить `text_bytes: number`, `text_mb: number`
- `StorageData`: добавить `text_total_bytes: number`, `text_total_mb: number`
- 4-я карточка-сводка «Text» (иконка `FileText`/`Type` из lucide, цвет напр. emerald) рядом с Trade/Journal Images
- грид карточек: `md:grid-cols-3` → `md:grid-cols-4` (или `lg:grid-cols-4`)
- колонка «Text» в `<thead>`/`<tbody>`/`<tfoot>` (формат как у других: `formatSize(u.text_mb)`)
- `grandTotalMb = totalTradeMb + journal_total_mb + text_total_mb`
- **подсветка строки:** доля `u.text_bytes / (50*1024*1024)` → `>=1` класс красного текста, `>=0.8` — янтарного, на ячейке «Text»
- `usersWithData` (фильтр `total_bytes > 0`) автоматически подхватит юзеров, у которых только текст

### UX при 413

Журнал автосохраняется — отказ нужно показать мягко:
- журнал (`app/dashboard/journal/...`): перехватить 413 на сохранении → тост «Достигнут лимит текста (50 МБ). Удалите часть записей, чтобы продолжить.»
- модалка трейда (`TradeModal.tsx`): тот же тост при 413 на create/update
- i18n: добавить ключ (напр. `textBudgetExceeded`) в `lib/i18n.ts` для RU/EN

## Тестирование

Бэкенд (focused, не весь сюит):
- `current_text_bytes` суммирует три источника по user_id; кириллица считается байтами
- `enforce_text_budget`: пропускает при `new <= old`; блокирует 413 при превышении; пер-юзерская изоляция (чужой текст не влияет)
- эндпоинты: сохранение в пределах бюджета — 200; превышение — 413; правка «вниз» у юзера за лимитом — 200
- импорт/синк не вызывают проверку (трейды создаются и за пределами бюджета)
- админ `/storage` отдаёт `text_bytes`/`text_mb`/`text_total_mb`

Фронтенд: `tsc` + eslint; колонка/карточка рендерятся, подсветка срабатывает на пороге.

## Затрагиваемые файлы

- `backend/text_budget.py` (новый)
- `backend/config.py`
- `backend/routers/journal.py`
- `backend/routers/trades.py`
- `backend/routers/admin.py`
- `backend/.env` / `.env.example` (опц. `USER_TEXT_BUDGET_MB`)
- `frontend/app/admin/storage/page.tsx`
- `frontend/lib/i18n.ts`
- `frontend/app/dashboard/journal/*` (обработка 413)
- `frontend/components/TradeModal.tsx` (обработка 413)
- тесты в `backend/`
