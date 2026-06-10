# Переход на Alembic — план внедрения

> **Для агентов-исполнителей:** РЕКОМЕНДУЕМЫЙ СУБ-НАВЫК — `superpowers:executing-plans`. Шаги помечены чекбоксами (`- [ ]`). **Коммиты:** по предпочтению владельца репозитория — НЕ коммитить между тасками. Сначала весь код (Фаза A), потом фокусные тесты по изменённой области, затем ОДИН коммит — и только по явной команде владельца (см. `feedback_batch_commits`, `feedback_no_auto_push`, `feedback_focused_tests`).

**Goal:** Перевести управление схемой БД DnevnikTrade с ~470 строк сырого `ALTER TABLE ... IF NOT EXISTS` в `backend/main.py` на версионированные ревизии Alembic — с воспроизводимой историей, безопасными деплоями и зелёным дрейф-чеком в CI; работает и на PostgreSQL (прод), и на SQLite (тесты).

**Architecture:** Alembic уже установлен (`alembic>=1.13.1`) и проинициализирован в `backend/`, но `versions/` пуст и файлы — это голый шаблон `alembic init`. Ключевая идея этого плана: **сначала привести `models.py` в точное соответствие фактической прод-схеме** (8 dedup-уникатов как индексы, 4 составных индекса, 1 частичный индекс, серверные дефолты), чтобы baseline-ревизия, сгенерированная из `Base.metadata.create_all()`, совпала с продом почти без ручной правки. Затем — стандартный приём для заполненной БД: `alembic stamp 6754edee5c3b` (стамп БАЗОВОЙ ревизии, НЕ `stamp head` — см. Таск 8) + `alembic upgrade head` (применяет prod_parity), снятие старого DDL из `main.py`, встраивание `alembic upgrade head` в деплой.

**Tech Stack:** Alembic, SQLAlchemy 2.0, PostgreSQL 16 (прод, Windows VPS, Python 3.12), SQLite (тесты/CI, Python 3.13), FastAPI.

---

## 0. Что изменилось относительно прошлой версии плана

Прошлый план был написан до того, как код вырос, и содержал расхождения с реальностью. Исправлено:

| # | Было в старом плане | Реальность (проверено) | Решение в этом плане |
|---|---|---|---|
| 1 | `env.py` §3.2 / `alembic.ini` §3.1 описаны как «целевые», будто уже применены | Фактические [backend/alembic/env.py](../backend/alembic/env.py) и [backend/alembic.ini](../backend/alembic.ini) — голый шаблон `alembic init`, без `compare_type`, `render_as_batch`, `file_template` | Таск 1–2: довести реальные файлы до целевого вида |
| 2 | «Удалить строки `main.py` 40–386», `create_all` на стр. 41 | Блок миграций реально занимает строки ~70–515, `create_all` на строке 71 | Таск 9: ссылки на блоки по именам символов (`_account_cols`, `_indexes`, `_validate_identifier`), а не по номерам строк |
| 3 | Docker-секция §7.1 (`docker-compose.yml`, `Dockerfile`) | В репозитории НЕТ ни `docker-compose.yml`, ни `Dockerfile` | Docker-путь убран; только Windows `.bat` |
| 4 | CI: хак с regex-проверкой автогена (§8.3) | В современном Alembic есть штатная команда `alembic check` | Таск 7: `alembic upgrade head && alembic check` |
| 5 | Baseline = `create_all` + ручная правка файла ревизии под 8 промахов автогена | 8 dedup-уникатов в `models.py` — это `UniqueConstraint`, а на проде — `UNIQUE INDEX`; 5 объектов схемы вообще не объявлены в моделях | Таск 3–4: **сначала чиним `models.py`**, тогда baseline почти не требует правки и `alembic check` остаётся зелёным |
| 6 | Упоминался только enum `tradestatus` | Enum-ов три: `AccountType` (4 значения), `TradeDirection` (2), `TradeStatus` (3) | Все три создаются `create_all`/автогеном корректно; ручная правка enum не нужна (см. §Решения) |
| 7 | Коммит после каждого таска | Владелец просит батч-коммит | Один коммит в конце Фазы A, по явной команде |

---

## 1. Принятые решения и их обоснование (важно прочитать до начала)

**1.1. Baseline из «выправленных моделей», а не ручная правка файла ревизии.**
Старый подход — сгенерировать baseline из `create_all` и руками дописать в файл ревизии всё, что автоген «съел». Минус: `models.py` навсегда расходится с реальной схемой, и `alembic check` потом шумит вечно (или его приходится отключать). Новый подход — привести `models.py` к фактической прод-схеме (Таски 3–4), тогда `create_all` на чистой БД даёт ровно прод, автоген-baseline совпадает, и дрейф-чек зелёный без костылей. Стоит дороже на входе (правки моделей), но один раз и навсегда.

**1.2. `MetaData(naming_convention=...)` — осознанно ОТКЛАДЫВАЕМ.**
Best-practice — задать конвенцию имён ограничений на `Base.metadata`. Но прод-БД уже заполнена, и её ограничения названы дефолтами PostgreSQL (`users_email_key`, `*_fkey`). Включение конвенции сейчас заставило бы либо переименовывать десятки ограничений (включая все FK) на проде в окне выката, либо жить с расхождением «имя в моделях ≠ имя в БД», на которое будет ругаться `alembic check`. При этом все недавно добавленные объекты (8 dedup-индексов, составные индексы, частичный индекс) **уже имеют явные имена** — Alembic такие отслеживает без конвенции. Вывод: пользы мало, риск выката высокий. Откладываем до отдельного maintenance-окна; помечаем в `CLAUDE.md` как известный технический долг. Колоночные `unique=True` (email, username, …) оставляем как есть — они стабильны с начала проекта.

**1.3. Фазовый выкат вместо «снять DDL и сразу стампить».**
- **Фаза A** (код, без влияния на прод): таски 1–7 + 10. Старый DDL-блок в `main.py` ОСТАЁТСЯ — текущий деплой продолжает работать. Baseline-ревизия лежит в `versions/`, но прод ещё не застамплен.
- **Фаза B** (выкат на прод): бэкап → деплой кода Фазы A → `alembic stamp 6754edee5c3b` (БАЗОВАЯ ревизия, НЕ `stamp head`!) → `alembic upgrade head` (применяет prod_parity) → проверка. Прод под контролем Alembic.
- **Фаза C** (снятие легаси): убрать DDL из `main.py`, спрятать `create_all` за флагом, добавить `alembic upgrade head` в `backend.bat`. Деплой. Alembic становится единственным источником схемы.

Разнесение Фаз B и C ограничивает радиус поражения: если что-то пойдёт не так на стампе, легаси-DDL ещё на месте.

**1.4. Тесты остаются на `create_all`; дрейф ловим на Postgres в CI.**
`conftest.py` самодостаточен — строит схему через `create_all` на своём SQLite-движке (не зависит от `main.py`). Менять это не нужно. На SQLite сравнение серверных дефолтов/частичных индексов/enum-ов недостоверно, поэтому авторитетный `alembic check` гоняем на Postgres-сервисе в CI (Таск 7), а `test_migrations.py` на SQLite — лёгкий smoke (`upgrade head` проходит + совпадает множество таблиц).

---

## 2. Структура файлов

```
backend/
├── alembic.ini                      # MODIFY  — file_template, prepend_sys_path, script_location=%(here)s/alembic
├── alembic/
│   ├── env.py                       # MODIFY  — compare_type, compare_server_default, render_as_batch(sqlite),
│   │                                #           process_revision_directives, include_object, ALEMBIC_DATABASE_URL
│   ├── script.py.mako               # как есть (из alembic init)
│   └── versions/
│       └── <ts>_baseline.py         # CREATE  — автоген + валидация diff-ом против прод-схемы
├── database.py                      # без изменений (naming_convention отложен — см. §1.2)
├── models.py                        # MODIFY  — Таск 3 (индексы) + Таск 4 (server_default)
├── main.py                          # MODIFY  — Фаза C: снять DDL, create_all за флагом DB_AUTO_CREATE
└── tests/
    └── test_migrations.py           # CREATE  — smoke: upgrade head на SQLite + паритет таблиц
scripts/
└── baseline_create_all.py           # CREATE  — одноразовый, удалить после успешного baseline
.github/workflows/ci.yml             # MODIFY  — job `migrations` (Postgres + alembic check)
CLAUDE.md                            # MODIFY  — раздел «Database migrations»
```

Команды Alembic всегда из корня репо `f:/app` с явным конфигом:
```bash
alembic -c backend/alembic.ini current
alembic -c backend/alembic.ini revision --autogenerate -m "add_trade_column"
alembic -c backend/alembic.ini upgrade head
alembic -c backend/alembic.ini check
```

---

## ФАЗА A — код (без влияния на прод)

### Task 1: Довести `backend/alembic.ini` до рабочего вида

**Files:**
- Modify: `backend/alembic.ini`

- [ ] **Step 1: Заменить шапку секции `[alembic]`**

Текущий файл начинается с `script_location = backend/alembic` и пустого `sqlalchemy.url`. Заменить первые строки (до секции `[loggers]`) на:

```ini
[alembic]
# Путь к каталогу версий — относительно расположения alembic.ini, не cwd.
script_location = %(here)s/alembic
# Корень репозитория в sys.path, чтобы работал `import backend.*`.
prepend_sys_path = %(here)s/..
# Имена файлов ревизий: 20260609_1430_<slug>.py — читаемо в git log.
file_template = %%(year)d%%(month).2d%%(day).2d_%%(hour).2d%%(minute).2d_%%(slug)s
# URL намеренно пустой — env.py берёт его из backend.config.settings.
sqlalchemy.url =
```

Секции `[loggers]`/`[handlers]`/`[formatters]` ниже оставить как есть.

- [ ] **Step 2: Проверить, что конфиг парсится**

Run: `alembic -c backend/alembic.ini history`
Expected: команда отрабатывает без ошибок и печатает пустую историю (ревизий ещё нет).

---

### Task 2: Заменить `backend/alembic/env.py` на укреплённую версию

**Files:**
- Modify: `backend/alembic/env.py` (полная замена содержимого)

- [ ] **Step 1: Записать новый `env.py`**

```python
"""Alembic environment (sync SQLAlchemy 2.0).

URL берётся из backend.config (или ALEMBIC_DATABASE_URL — удобно подменить
в CI на Postgres-сервис, не трогая .env). Поддерживает Postgres (прод) и
SQLite (тесты). Включены: сравнение типов и серверных дефолтов, batch-режим
для SQLite, отсев пустых ревизий, игнор служебной таблицы alembic_version.
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# prepend_sys_path в alembic.ini уже добавляет корень репо; дублируем на случай
# запуска env.py в окружении, где ini-путь не применился.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from backend.config import settings          # noqa: E402
from backend.database import Base            # noqa: E402
from backend import models                   # noqa: E402,F401  — регистрирует таблицы в Base.metadata

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

_db_url = os.getenv("ALEMBIC_DATABASE_URL") or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", _db_url)

target_metadata = Base.metadata


def _include_object(obj, name, type_, reflected, compare_to):
    """Не трогаем служебную таблицу alembic_version."""
    if type_ == "table" and name == "alembic_version":
        return False
    return True


def _process_revision_directives(context_, revision, directives):
    """Не создавать пустые ревизии (когда схема не менялась)."""
    if getattr(config.cmd_opts, "autogenerate", False):
        script = directives[0]
        if script.upgrade_ops.is_empty():
            directives[:] = []


_common = dict(
    target_metadata=target_metadata,
    include_object=_include_object,
    compare_type=True,
    compare_server_default=True,
    process_revision_directives=_process_revision_directives,
)


def run_migrations_offline() -> None:
    context.configure(
        url=_db_url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_common,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            # SQLite не умеет ALTER нативно — batch-режим эмулирует copy-and-move.
            render_as_batch=connection.dialect.name == "sqlite",
            **_common,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

- [ ] **Step 2: Sanity-check (БД пока не трогаем)**

Run: `alembic -c backend/alembic.ini heads`
Expected: отрабатывает без импорт-ошибок; печатает пусто (ревизий нет). Если падает на `import backend.*` — проверить, что команда запущена из `f:/app` и `prepend_sys_path` на месте.

---

### Task 3: Привести индексы в `models.py` к прод-схеме

**Files:**
- Modify: `backend/models.py` — `Trade.__table_args__` ([:241-250](../backend/models.py#L241-L250)), `PartnerPayout` (нет `__table_args__`), импорты

**Контекст.** На проде 8 dedup-уникатов созданы как `CREATE UNIQUE INDEX` (main.py:462-475), а в моделях объявлены как `UniqueConstraint` — это РАЗНЫЕ типы объектов для Alembic. Плюс 4 составных индекса (main.py:498-503) и частичный индекс `uq_one_pending_payout` (main.py:347-359) есть на проде, но НЕ объявлены в моделях. Выправляем модели под прод.

- [ ] **Step 1: Убедиться, что `Index` и `text` импортированы**

В шапке `backend/models.py` в строке импорта из `sqlalchemy` должны присутствовать `Index` и `text`. Если их нет — добавить к существующему импорту (например `from sqlalchemy import (..., Index, text)`).

- [ ] **Step 2: Заменить `Trade.__table_args__`**

Старое (строки 241-250) — восемь `UniqueConstraint`. Заменить на восемь `Index(..., unique=True)` + четыре составных индекса:

```python
    __table_args__ = (
        # Per-user dedup-ключи. На проде это UNIQUE INDEX (main.py создавал их
        # через CREATE UNIQUE INDEX), поэтому в моделях — Index(unique=True),
        # а не UniqueConstraint: иначе baseline-автоген и прод разойдутся по типу
        # объекта. NULL в Postgres и SQLite остаётся различным → не-синканные
        # строки без ID не конфликтуют.
        Index("uq_trades_user_mt5_ticket",       "user_id", "mt5_ticket",       unique=True),
        Index("uq_trades_user_mt4_ticket",       "user_id", "mt4_ticket",       unique=True),
        Index("uq_trades_user_bybit_order_id",   "user_id", "bybit_order_id",   unique=True),
        Index("uq_trades_user_binance_trade_id", "user_id", "binance_trade_id", unique=True),
        Index("uq_trades_user_quik_trade_num",   "user_id", "quik_trade_num",   unique=True),
        Index("uq_trades_user_ctrader_deal_id",  "user_id", "ctrader_deal_id",  unique=True),
        Index("uq_trades_user_ctrader_order_id", "user_id", "ctrader_order_id", unique=True),
        Index("uq_trades_user_external_id",      "user_id", "external_id",      unique=True),
        # Составные индексы под аналитику и fuzzy-dedup (раньше создавались сырым
        # SQL в main.py:498-503, в моделях не были объявлены).
        Index("ix_trades_account_close",     "account_id", "close_time"),
        Index("ix_trades_account_status_pl", "account_id", "status", "profit_loss"),
        Index("ix_trades_user_close",        "user_id", "close_time"),
        Index("ix_trades_user_symbol_close", "user_id", "symbol", "close_time"),
    )
```

- [ ] **Step 3: Добавить `__table_args__` в `PartnerPayout`**

У класса `PartnerPayout` сейчас нет `__table_args__`. Добавить (рядом с объявлением колонок) частичный уникальный индекс «один pending-выплат на партнёра», как на проде (main.py:347-359):

```python
    __table_args__ = (
        Index(
            "uq_one_pending_payout", "partner_user_id", unique=True,
            postgresql_where=text("status='pending'"),
            sqlite_where=text("status='pending'"),
        ),
    )
```

- [ ] **Step 4: Прогнать фокусные тесты (схема строится через create_all в conftest)**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/ -k "account or trade or partner" -q`
Expected: PASS. `Index(unique=True)` функционально эквивалентен `UniqueConstraint` для enforcement — существующие тесты дедупа должны пройти. Если SQLite ругается на частичный индекс — проверить синтаксис `sqlite_where`.

---

### Task 4: Проставить `server_default` колонкам, у которых дефолт есть на проде

**Files:**
- Modify: `backend/models.py` — колонки ниже

**Контекст.** Эти колонки добавлялись на прод сырым `ADD COLUMN ... DEFAULT ...`, поэтому в PostgreSQL у них есть СЕРВЕРНЫЙ дефолт. В моделях указан только Python-уровневый `default=`. При `compare_server_default=True` автоген/`check` увидит расхождение. Добавляем `server_default`, чтобы модели = прод.

- [ ] **Step 1: Добавить `server_default` к каждой колонке по таблице (значения — авторитетные, из прод-DDL)**

Для каждой колонки добавить аргумент `server_default` РЯДОМ с существующим `default=` (Python-`default` оставляем — он удобен для ORM-инзертов). Булевы: `server_default=sa.text("false"|"true")`; строки/числа — `server_default="..."`/`sa.text("30.0")`.

| Таблица.колонка | Добавить аргумент |
|---|---|
| `accounts.bybit_testnet` | `server_default=sa.text("false")` |
| `accounts.binance_testnet` | `server_default=sa.text("false")` |
| `accounts.ctrader_needs_reauth` | `server_default=sa.text("false")` |
| `accounts.ctrader_is_live` | `server_default=sa.text("false")` |
| `trades.is_missed` | `server_default=sa.text("false")` |
| `users.is_verified` | `server_default=sa.text("false")` |
| `users.is_admin` | `server_default=sa.text("false")` |
| `users.has_viewed_tutorial` | `server_default=sa.text("false")` |
| `users.is_partner` | `server_default=sa.text("false")` |
| `users.base_currency` | `server_default="USD"` |
| `users.commission_percent` | `server_default=sa.text("30.0")` |
| `subscriptions.manual_override` | `server_default=sa.text("false")` |
| `support_tickets.category` | `server_default="support"` |
| `ai_analyses.analysis_type` | `server_default="stats"` |
| `ai_mentor_messages.is_visible` | `server_default=sa.text("true")` |

Пример (одна колонка) — было/стало:
```python
# было
is_verified = Column(Boolean, default=False)
# стало
is_verified = Column(Boolean, default=False, server_default=sa.text("false"))
```

`accounts.is_backtest` и `accounts.timezone` уже имеют `server_default` — не трогать. Убедиться, что `import sqlalchemy as sa` (или `from sqlalchemy import text`) доступен в файле; если используется `text` без `sa.`, писать `server_default=text("false")`.

- [ ] **Step 2: Фокусные тесты**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/ -k "account or user or subscription or ticket" -q`
Expected: PASS. Серверные дефолты не меняют ORM-поведение (Python-`default` остаётся), тесты не должны деградировать.

> **Известный нюанс:** `compare_server_default` для булевых на разных диалектах сравнивает отрендеренный SQL-текст и иногда даёт ложное срабатывание. Если после baseline `alembic check` на Postgres шумит именно по этим колонкам и быстро причесать не выходит — допустимый фолбэк: в `env.py` выставить `compare_server_default=False` (потеряем авто-детект смены дефолтов, но уберём шум). Решение принимать на Таске 5/7 по факту.

---

### Task 5: Сгенерировать и валидировать baseline-ревизию (одноразовый runbook)

**Files:**
- Create: `scripts/baseline_create_all.py` (временный, удалить после)
- Create: `backend/alembic/versions/<ts>_baseline.py` (автоген + правки, если потребуются)

**Цель:** получить ревизию, описывающую ровно текущую прод-схему, и убедиться diff-ом, что она совпадает с продом.

- [ ] **Step 1: Снять дампы прод-схемы (на проде, для сверки и бэкапа)**

```powershell
# На прод-VPS. Полный бэкап (данные) — страховка перед всей затеей.
& "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -Fc -U postgres trading_journal -f C:\trading-journal\backups\pre_alembic.dump
# Только схема — для сверки baseline.
& "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -s -U postgres trading_journal -f C:\trading-journal\backups\pre_alembic_schema.sql
```
Забрать оба файла на локальную машину (RDP/scp).

- [ ] **Step 2: Поднять чистую Postgres локально**

```bash
docker run --rm -d --name alembic_clean -e POSTGRES_PASSWORD=x -p 55432:5432 postgres:16-alpine
```

- [ ] **Step 3: Написать одноразовый скрипт заливки моделей**

`scripts/baseline_create_all.py`:
```python
"""Одноразовый: заливает текущий Base.metadata в чистую БД (для baseline)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "postgresql://postgres:x@localhost:55432/postgres"
from backend.database import engine, Base   # noqa: E402
from backend import models                  # noqa: E402,F401
Base.metadata.create_all(bind=engine)
print("create_all done")
```

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe scripts/baseline_create_all.py`
Expected: `create_all done`. После Тасков 3–4 эта чистая БД содержит 8 уникальных индексов, 4 составных индекса, частичный индекс и серверные дефолты — то есть прод.

- [ ] **Step 4: Сгенерировать baseline**

```bash
set ALEMBIC_DATABASE_URL=postgresql://postgres:x@localhost:55432/postgres   # PowerShell: $env:ALEMBIC_DATABASE_URL="..."
alembic -c backend/alembic.ini revision --autogenerate -m "baseline"
```
Expected: создан `backend/alembic/versions/<ts>_baseline.py` с `op.create_table(...)` для всех таблиц, тремя enum-типами, индексами.

- [ ] **Step 5: Сверить baseline против прод-схемы**

Развернуть прод-схему во вторую чистую БД и сравнить с тем, что даёт baseline на третьей:
```bash
createdb -h localhost -p 55432 -U postgres prod_clone
psql -h localhost -p 55432 -U postgres -d prod_clone -f pre_alembic_schema.sql
createdb -h localhost -p 55432 -U postgres alembic_head
ALEMBIC_DATABASE_URL=postgresql://postgres:x@localhost:55432/alembic_head alembic -c backend/alembic.ini upgrade head
# Сравнить две схемы (нормализуя владельцев/комментарии):
pg_dump -s -h localhost -p 55432 -U postgres prod_clone   > a.sql
pg_dump -s -h localhost -p 55432 -U postgres alembic_head > b.sql
# diff a.sql b.sql  → должно быть пусто (или только порядок объявления)
```
Expected: diff пуст. **Если есть расхождения** — это и есть остаточные промахи автогена; править ВРУЧНУЮ в файле `<ts>_baseline.py` (вероятные кандидаты: предикат частичного индекса `WHERE status='pending'`, серверные дефолты булевых, порядок значений enum `tradestatus` = `open,closed,cancelled`, тип `BigInteger` у `mt5_ticket`/`mt4_ticket`/`ctrader_account_id`). После каждой правки — пересоздать `alembic_head` и пересравнить, пока diff не опустеет.

- [ ] **Step 6: Зафиксировать в docstring baseline, что бэкафиллы не воспроизводятся**

В начале `upgrade()` baseline-ревизии добавить комментарий: исторические бэкафиллы (`trades.user_id` из `accounts`, нормализация знака комиссии, орфан-теги, партнёрские дефолты) НЕ повторяются — на проде они уже применены, а на свежей БД таблицы пусты, так что они no-op.

- [ ] **Step 7: Удалить временный скрипт и погасить контейнер**

```bash
del scripts\baseline_create_all.py        # rm scripts/baseline_create_all.py
docker rm -f alembic_clean
```

---

### Task 6: `test_migrations.py` — smoke на SQLite

**Files:**
- Create: `backend/tests/test_migrations.py`

- [ ] **Step 1: Написать тест (сначала падает — ревизий ещё нет, потом проходит после Таска 5)**

```python
"""Smoke: alembic upgrade head на чистом SQLite строит те же таблицы, что и
Base.metadata. Ловит «изменил models.py, забыл сгенерировать ревизию».
Глубокую проверку (типы, server_default, enum) делает CI-job на Postgres."""
import os
import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.database import Base
from backend import models  # noqa: F401


@pytest.fixture
def upgraded_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    cfg = Config("backend/alembic.ini")
    command.upgrade(cfg, "head")
    return url


def test_head_builds_all_tables(upgraded_sqlite):
    engine = create_engine(upgraded_sqlite)
    db_tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    model_tables = set(Base.metadata.tables) - {"alembic_version"}
    missing = model_tables - db_tables
    extra = db_tables - model_tables
    assert not missing and not extra, (
        f"Модели и миграции разошлись. Нет в БД: {missing}. Лишние в БД: {extra}. "
        "Запусти `alembic -c backend/alembic.ini revision --autogenerate -m ...` и закоммить ревизию."
    )
```

- [ ] **Step 2: Запустить**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_migrations.py -v`
Expected: PASS (после того как baseline из Таска 5 на месте). Если падает на `command.upgrade` с ошибкой batch/ALTER на SQLite — проверить, что `render_as_batch` в `env.py` включается для sqlite.

---

### Task 7: CI-job `migrations` (Postgres + `alembic check`)

**Files:**
- Modify: `.github/workflows/ci.yml`

- [ ] **Step 1: Добавить job в конец `ci.yml`**

```yaml
  migrations:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16-alpine
        env:
          POSTGRES_PASSWORD: x
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready --health-interval 5s --health-timeout 5s --health-retries 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Install dependencies
        run: pip install -r backend/requirements.txt
      - name: Apply migrations
        env:
          ALEMBIC_DATABASE_URL: postgresql://postgres:x@localhost:5432/postgres
        run: alembic -c backend/alembic.ini upgrade head
      - name: Check models == migrations (no drift)
        env:
          ALEMBIC_DATABASE_URL: postgresql://postgres:x@localhost:5432/postgres
        run: alembic -c backend/alembic.ini check
```

`alembic check` завершается ненулевым кодом, если `Base.metadata` разошёлся с применённой схемой — то есть кто-то поменял модель и не сгенерировал ревизию. Это штатная замена старому regex-хаку.

- [ ] **Step 2: Прогнать локально эквивалент проверки (если есть локальная Postgres)**

Run: `ALEMBIC_DATABASE_URL=postgresql://postgres:x@localhost:55432/alembic_head alembic -c backend/alembic.ini check`
Expected: `No new upgrade operations detected.` Если есть операции — выправить модели/baseline (это и есть остаточный дрейф из Таска 5; см. также нюанс про `compare_server_default` в Таске 4).

---

### Task 10: Документация (делается в Фазе A, до выката)

**Files:**
- Modify: `CLAUDE.md` — новый раздел
- Modify: `C:\Users\Krava\.claude\projects\f--app\memory\reference_deploy.md` — шаг деплоя

- [ ] **Step 1: Добавить в `CLAUDE.md` раздел «Database migrations»**

```markdown
### Database migrations (Alembic)
Schema is managed by Alembic (`backend/alembic/`), NOT by raw DDL on startup.
- Add/alter a column: edit `backend/models.py`, then
  `alembic -c backend/alembic.ini revision --autogenerate -m "verb_object"`.
- ALWAYS review the generated file. Composite/partial indexes and
  `CREATE INDEX CONCURRENTLY` are not fully autogenerated — write by hand.
- Apply locally: `alembic -c backend/alembic.ini upgrade head`. Roll back one:
  `... downgrade -1`. Current rev: `... current`. Drift check: `... check`.
- Prod applies `alembic upgrade head` in `backend.bat` before uvicorn.
- KNOWN DEBT: no MetaData naming_convention yet (deferred — prod has Postgres
  default constraint names; adopt in a maintenance window). The 8 per-user dedup
  uniques are unique INDEXES (not constraints) to match prod.
```

- [ ] **Step 2: Дописать в `reference_deploy.md` (память) шаг миграций**

После `git pull` и `pip install`, перед стартом uvicorn:
```powershell
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
```

- [ ] **Step 3 (ЗАВЕРШЕНИЕ ФАЗЫ A): фокусные тесты целиком по затронутой области, затем ОДИН коммит — по явной команде владельца**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_migrations.py tests/ -k "account or trade or user or partner or subscription or ticket" -q
```
Expected: PASS. Только после подтверждения владельца:
```bash
git add backend/alembic.ini backend/alembic/env.py backend/models.py \
        backend/alembic/versions/ backend/tests/test_migrations.py \
        .github/workflows/ci.yml CLAUDE.md
git commit   # сообщение: feat(db): adopt Alembic — hardened env, prod-matched models, baseline + CI drift check
```

---

## ФАЗА B — выкат на прод (стамп)

### Task 8: Production cutover — бэкап → деплой кода Фазы A → `stamp 6754edee5c3b` → `upgrade head`

> Выполнять в спокойное окно. Легаси-DDL в `main.py` на этом этапе ещё на месте — это нарочно.

- [ ] **Step 1: Свежий бэкап прод-БД** (если со Step 1 Таска 5 прошло время)
```powershell
& "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -Fc -U postgres trading_journal -f C:\trading-journal\backups\pre_stamp.dump
```

- [ ] **Step 2: Выкатить код Фазы A на прод** (`git pull` + `pip install -r backend/requirements.txt`). НЕ перезапускать бэкенд иначе как обычным способом; легаси-DDL отработает идемпотентно и ничего не сломает (все объекты уже существуют).

- [ ] **Step 3: Застамповать прод БАЗОВОЙ ревизией (НЕ `stamp head`!)**
```powershell
cd C:\trading-journal
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini stamp 6754edee5c3b
```
`stamp` лишь записывает ревизию в `alembic_version`, НЕ выполняя DDL. Baseline `6754edee5c3b` описывает прод КАК ЕСТЬ, поэтому стампим именно его. `stamp head` здесь НЕЛЬЗЯ — он пометил бы и `f3c9a47b21d8` (prod_parity) применённой, не выполнив её DDL, и прод навсегда разошёлся бы с моделями.

- [ ] **Step 4: Применить prod_parity обычным upgrade**
```powershell
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
```
Применяет `f3c9a47b21d8`: 9 серверных дефолтов, NOT NULL на `is_partner`/`commission_percent`/`is_missed` (NULL-ов в данных нет — проверено на дампе от 2026-06-09), `ix_trades_user_id`, `ix_trades_external_id`, FK `trades_user_id_fkey`, DROP мёртвой `goals` (0 строк). На текущем объёме (6.5k трейдов) — секунды, всё в одной транзакции.

- [ ] **Step 5: Проверить**
```powershell
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini current
```
Expected: печатает `f3c9a47b21d8 (head)`.

---

## ФАЗА C — снять легаси-DDL, встроить миграции в деплой

### Task 9: Убрать стартовый DDL из `main.py`, спрятать `create_all` за флагом, обновить `backend.bat`

**Files:**
- Modify: `backend/main.py`
- Modify: `backend.bat` на проде (в Startup)

- [ ] **Step 1: Удалить блок миграций из `main.py`**

Удалить (ссылки по символам — номера строк дрейфуют):
- хелперы валидации идентификаторов: `_validate_identifier`, `_SAFE_SQL_IDENTIFIER`, `_SAFE_SQL_COLS` (и `_validate_col_list`, если есть);
- блок `_wait_for_db(...)` оставить — он полезен и для Alembic-старта;
- `if is_postgres: ... ALTER TYPE tradestatus ADD VALUE ...`;
- списки `_account_cols`, `_trade_cols`, `_user_partner_cols` и все циклы `for col, col_type in ...`;
- блоки `DROP CONSTRAINT`/`DROP INDEX`, бэкафиллы (`UPDATE trades SET user_id ...`, нормализация комиссии, орфан-теги), `ALTER COLUMN mt5_ticket TYPE BIGINT`, частичный индекс `uq_one_pending_payout`, цикл по `_indexes`, блок создания 8 составных уникальных индексов.

- [ ] **Step 2: Заменить безусловный `create_all` (строка ~71) на флаг**

```python
import os
# Прод поднимает схему через `alembic upgrade head`. Для локалки/CI можно
# собрать схему на лету флагом (тесты этого не требуют — conftest.py делает
# свой create_all на своём движке).
if os.getenv("DB_AUTO_CREATE") == "1":
    models.Base.metadata.create_all(bind=engine)
```

Если после удаления DDL импорт `from sqlalchemy import text` в `main.py` больше нигде не используется — убрать его.

- [ ] **Step 3: Проверить, что приложение и тесты импортируются/проходят**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/ -q`
Expected: PASS. `conftest.py` строит схему сам (`create_all` на своём движке), поэтому снятие DDL из `main.py` тесты не ломает.

- [ ] **Step 4: Обновить `backend.bat` на проде — `alembic upgrade head` ПЕРЕД uvicorn**

```bat
@echo off
cd /d C:\trading-journal
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
if errorlevel 1 (
    echo ALEMBIC UPGRADE FAILED - backend not started.
    pause
    exit /b 1
)
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

- [ ] **Step 5: Выкатить Фазу C на прод, перезапустить, проверить**

После деплоя: `alembic upgrade head` (на стампленной БД это no-op — она уже на head), затем рестарт бэкенда. Проверить `alembic current` = baseline и что приложение поднялось.

- [ ] **Step 6: Финальный коммит Фазы C — по явной команде владельца**

```bash
git add backend/main.py
git commit   # сообщение: refactor(db): remove startup DDL — schema now managed by Alembic
```

---

## Рабочая практика после внедрения

1. Любая правка `backend/models.py` → `alembic -c backend/alembic.ini revision --autogenerate -m "verb_object"` в том же PR.
2. **Обязательное ревью файла ревизии.** Автоген НЕ умеет: составные/частичные индексы, `CREATE INDEX CONCURRENTLY`, переименования (видит как drop+add), тонкости серверных дефолтов. Их пишем/правим руками.
3. Новый composite-unique — руками: `op.create_index("uq_...", "trades", ["user_id","new_id"], unique=True)` + `op.drop_index` в `downgrade`.
4. Индексы на большой `trades` в проде — через `autocommit_block` + `CREATE INDEX CONCURRENTLY` (автоген не умеет):
   ```python
   def upgrade():
       with op.get_context().autocommit_block():
           op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_trades_foo ON trades(foo)")
   ```
5. Data-миграции по шифрованным колонкам — прямой `Fernet` с ключами из `os.environ`, НЕ импортировать `backend.encryption` (он зафиксирован на текущий ключ; для расшифровки старых строк нужен старый ключ). Шаблон — в Приложении.

---

## Риски и их снятие

- **Baseline ≠ прод.** Снимается diff-сверкой (Таск 5, Step 5) на трёх чистых БД + бэкапом из Таска 5/8. Если расхождение всплывёт после стампа — первая «настоящая» ревизия доводит, паниковать не нужно.
- **`compare_server_default` шумит на булевых.** Фолбэк: `compare_server_default=False` (Таск 4, нюанс).
- **Забыли ревизию после правки модели.** Ловит `alembic check` в CI (Таск 7) и `test_migrations.py` (Таск 6).
- **SQLite в dev/тестах не умеет ALTER.** Решает `render_as_batch` (Таск 2). Глубокую сверку всё равно делаем на Postgres в CI.
- **Откат необратимой data-миграции.** В таких `downgrade()` писать `raise RuntimeError("irreversible; restore from backup")`; в окне выката держать дамп.
- **naming_convention отложен.** Технический долг, помечен в `CLAUDE.md`. Влияния на работоспособность нет — все ключевые объекты уже именованы явно.

## Полный откат всей затеи

1. Прод: `DROP TABLE alembic_version;`.
2. `git revert` коммита Фазы C (вернуть DDL-блок и безусловный `create_all` в `main.py`).
3. Убрать `alembic upgrade head` из `backend.bat`.
4. Рестарт — легаси-`ALTER ... IF NOT EXISTS` снова приведут схему в порядок.
5. Каталог `backend/alembic/` оставить в репо неиспользуемым.

Данные не теряются: удаляется только `alembic_version`.

## Проверочные команды
```bash
alembic -c backend/alembic.ini current      # текущая ревизия
alembic -c backend/alembic.ini heads         # одна голова
alembic -c backend/alembic.ini history -v    # цепочка
alembic -c backend/alembic.ini check         # модели == применённая схема
```

## Оценка трудозатрат

| Этап | Часы |
|---|---|
| Таск 1–2: alembic.ini + env.py | 0.5 |
| Таск 3–4: выправить модели (индексы + server_default) | 1.5 |
| Таск 5: baseline + diff-валидация (узкое место) | 2–3 |
| Таск 6–7: test_migrations + CI-job | 1.5 |
| Таск 10: документация | 0.5 |
| Фаза B (Таск 8): выкат + стамп | 0.5 |
| Фаза C (Таск 9): снять DDL + backend.bat + выкат | 1 |
| **Итого** | **~7.5–9.5 часов** |

## Поставка (пофайлово)

- `backend/alembic.ini` — MODIFY (file_template, prepend_sys_path, script_location).
- `backend/alembic/env.py` — MODIFY (полная замена, Таск 2).
- `backend/models.py` — MODIFY (Таск 3: индексы; Таск 4: server_default).
- `backend/alembic/versions/<ts>_baseline.py` — CREATE.
- `backend/tests/test_migrations.py` — CREATE.
- `.github/workflows/ci.yml` — MODIFY (job `migrations`).
- `backend/main.py` — MODIFY (Фаза C: снять DDL, create_all за флагом).
- `CLAUDE.md` — MODIFY (раздел Database migrations).
- `reference_deploy.md` (память) — шаг `alembic upgrade head`.
- `backend.bat` (прод) — `alembic upgrade head` перед uvicorn.
- `scripts/baseline_create_all.py` — CREATE и удалить после Таска 5.
- `database.py` — без изменений (naming_convention отложен).

---

## Приложение: шаблон data-миграции по шифрованным колонкам

```python
"""rotate_fernet_key — пример необратимой data-миграции."""
import os
from alembic import op
import sqlalchemy as sa
from cryptography.fernet import Fernet

revision = "<ts>_rotate_fernet_key"
down_revision = "<prev>"
branch_labels = None
depends_on = None

OLD = Fernet(os.environ["OLD_ENCRYPTION_KEY"].encode())
NEW = Fernet(os.environ["NEW_ENCRYPTION_KEY"].encode())
COLS = ("mt5_password", "bybit_api_key", "bybit_api_secret",
        "binance_api_key", "binance_api_secret",
        "ctrader_access_token", "ctrader_refresh_token")


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(f"SELECT id, {', '.join(COLS)} FROM accounts")).fetchall()
    for r in rows:
        upd = {}
        for c in COLS:
            v = getattr(r, c)
            if not v:
                continue
            try:
                upd[c] = NEW.encrypt(OLD.decrypt(v.encode())).decode()
            except Exception:
                continue  # унаследованное незашифрованное значение
        if upd:
            conn.execute(
                sa.text("UPDATE accounts SET "
                        + ", ".join(f"{k}=:{k}" for k in upd) + " WHERE id=:id"),
                {**upd, "id": r.id},
            )


def downgrade() -> None:
    raise RuntimeError("Rotation is one-way; restore from dump to revert.")
```

---

## Ready-to-execute checklist

**Фаза A (код):** — выполнена 2026-06-09
- [x] Таск 1 — `alembic.ini`: `script_location=%(here)s/alembic`, `prepend_sys_path`, `file_template` (+`path_separator=os`; комментарии ASCII-only — кириллица в .ini ломает configparser в cp1252)
- [x] Таск 2 — `env.py`: compare_type/server_default, render_as_batch(sqlite), process_revision_directives, include_object, ALEMBIC_DATABASE_URL
- [x] Таск 3 — `models.py`: 8 dedup-уникатов → `Index(unique=True)`, +4 составных индекса, +`uq_one_pending_payout` в `PartnerPayout` (291 тест зелёные)
- [x] Таск 4 — `models.py`: `server_default` 15 колонкам (191 тест зелёные)
- [x] Таск 5 — baseline + diff-сверка. **Открытие:** прод-схема НЕ совпадала с табличкой Таска 4 — у 9 колонок дефолтов на проде нет, `is_partner`/`commission_percent`/`is_missed` nullable, нет `ix_trades_user_id`/`ix_trades_external_id`/FK `trades.user_id→users`, живёт мёртвая `goals` (0 строк, фича удалена в dfecd47). Решение: **две ревизии** — `6754edee5c3b` baseline = прод КАК ЕСТЬ (включая goals) + `f3c9a47b21d8` prod_parity = доводка до models.py. Сверено: baseline == прод (дифф только порядок колонок), head == create_all(models) побайтово, `alembic check` зелёный. Прод-дамп взят из ночного Drive-бэкапа (00:00 UTC), маркеры прода подтверждены (56 юзеров, 6537 трейдов, активность по 2026-06-08)
- [x] Таск 6 — `test_migrations.py` (SQLite upgrade head + паритет таблиц; путь к ini от `__file__`, не от cwd)
- [x] Таск 7 — CI job `migrations` (Postgres + `alembic check`; +`DATABASE_URL`/`SECRET_KEY` в env job-а — обязательные поля Settings)
- [x] Таск 10 — `CLAUDE.md` + `reference_deploy.md`
- [x] Фокусные тесты зелёные (385 passed) + ревью (7 файндеров, 10 находок починены и перепроверены) → ОДИН коммит Фазы A

**Фаза B (стамп + parity):** — выполнена 2026-06-10 удалённо (WinRM)
- [x] Таск 8 — бэкап прод-БД (`pre_stamp.dump`, 447 КБ), деплой 9b4addd, `stamp 6754edee5c3b`, `upgrade head` → `f3c9a47b21d8 (head)`. Проверено на проде: goals удалена, оба индекса + FK на месте, 9/9 дефолтов, 3/3 NOT NULL, данные целы (57 юзеров / 6660 трейдов), `alembic check` зелёный, бэкенд работал без перерыва. Детали шагов:
  1. `alembic stamp 6754edee5c3b` — стампим БАЗОВУЮ ревизию (**НЕ `stamp head`** — иначе prod_parity будет помечена применённой без выполнения её DDL!)
  2. `alembic upgrade head` — применяет `f3c9a47b21d8` prod_parity: 9 серверных дефолтов, 3 NOT NULL (данные чисты — проверено на дампе), `ix_trades_user_id`, `ix_trades_external_id`, FK `trades_user_id_fkey`, DROP `goals`. На 6.5k строк — секунды, транзакционно
  3. `alembic current` → должен печатать `f3c9a47b21d8 (head)`

**Фаза C (снять легаси):** — выполнена 2026-06-10
- [x] Таск 9 — DDL-блок снят из `main.py` (−465 строк, `_wait_for_db` оставлен), `create_all` за флагом `DB_AUTO_CREATE`, полный прогон 1011 тестов зелёный, `backend.bat` на проде получил `alembic upgrade head` с стоп-гардом, бэкенд перезапущен в desktop-сессии. Локальная dev-БД конвергирована к head (parity + зачистка легаси-артефактов: старые idx_*, goals, historical_tz_offset_minutes, FK без CASCADE) — `alembic check` зелёный локально и на проде
