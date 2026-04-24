# План перехода на Alembic

План перевода схемы базы данных DnevnikTrade с текущего подхода «сырые `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` на старте» на полноценные миграции Alembic. Цель — воспроизводимая история схемы, безопасные деплои и корректная работа как в PostgreSQL (прод), так и в SQLite (локальная разработка и часть тестов).

## 1. Цель и границы

**Цель.** Заменить весь блок миграций, который сейчас выполняется в `backend/main.py` при импорте модуля, на Alembic-ревизии. Прод-база должна пережить переход без потери данных и без перезаливок таблиц; ежедневные правки моделей должны сопровождаться автогенерируемой ревизией и ревью-проверкой.

**Включено в v1.**
- Baseline-ревизия, точно воспроизводящая текущее состояние прод-схемы.
- Интеграция `alembic upgrade head` в старт Docker-контейнера и в скрипт деплоя на Windows VPS.
- Удаление стартовых DDL-блоков из `main.py` (с опцией `create_all` для дев-окружения).
- Unit- и CI-проверки: «модель синхронизирована с миграциями».

**Не входит в v1.**
- Автоматический rollback по ошибке (ручной `alembic downgrade -1` + восстановление бэкапа, если что).
- Multi-tenant / multi-database конфигурации.
- Слияние веток миграций (у нас один разработчик, `alembic merge` потребуется только если появится команда).
- Переписывание шифрованных колонок на уровне типа (остаются `VARCHAR`, Fernet работает в прикладном коде).

## 2. Предпосылки

1. Alembic уже в `backend/requirements.txt` (строка `alembic>=1.13.1`). Нужно убедиться, что он установлен в прод-`venv`:
   ```powershell
   C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m pip show alembic
   ```
2. `pg_dump` должен быть на PATH на прод-сервере — уже проверено в пункте про `db_backup.py` в `CLAUDE.md`.
3. Отдельная «чистая» Postgres-БД для генерации baseline (локально или во временном контейнере):
   ```bash
   docker run --rm -d --name alembic_clean -e POSTGRES_PASSWORD=x -p 55432:5432 postgres:16-alpine
   ```
4. Полный дамп прод-схемы (не данных) для сверки — см. раздел 4.

## 3. Структура файлов

Alembic инициализируется внутри `backend/`, чтобы путь к `config.py` и `models.py` был простым относительным.

```
backend/
├── alembic.ini                  # конфиг, лежит рядом с main.py
├── alembic/
│   ├── env.py                   # кастомизирован (см. 3.2)
│   ├── script.py.mako           # шаблон ревизии (только правим file_template в alembic.ini)
│   └── versions/
│       ├── 20260425_1200_baseline.py
│       └── 20260426_0930_add_daily_notes_tags.py
├── main.py
├── models.py
└── ...
```

Команды запускаются из `f:/app` (корень репо), с указанием пути к конфигу:

```bash
alembic -c backend/alembic.ini revision --autogenerate -m "add trade column"
alembic -c backend/alembic.ini upgrade head
alembic -c backend/alembic.ini current
alembic -c backend/alembic.ini history
```

### 3.1 `backend/alembic.ini` — минимальный конфиг

```ini
[alembic]
script_location = %(here)s/alembic
prepend_sys_path = %(here)s/..
# Формат имени файла: YYYYMMDD_HHMM_<slug>.py
file_template = %%(year)d%%(month).2d%%(day).2d_%%(hour).2d%%(minute).2d_%%(slug)s
# sqlalchemy.url намеренно пустой — env.py берёт URL из backend.config
sqlalchemy.url =

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console
qualname =

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

`prepend_sys_path = %(here)s/..` делает доступным импорт `backend.config`, `backend.models`, `backend.database` при запуске из корня репо.

### 3.2 `backend/alembic/env.py` (полная замена сгенерированного шаблона)

```python
from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Наши модули. prepend_sys_path в alembic.ini уже добавил корень репо в sys.path.
from backend.config import settings
from backend.database import Base
from backend import models  # noqa: F401  — регистрирует все таблицы в Base.metadata

config = context.config

# Логирование Alembic из alembic.ini.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# URL берём либо из переменной окружения ALEMBIC_DATABASE_URL (для CI/тестов —
# легко подменить на sqlite:///:memory: или тестовую БД), либо из основных
# настроек приложения.
_db_url = os.getenv("ALEMBIC_DATABASE_URL") or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", _db_url)

target_metadata = Base.metadata


def _include_object(object_, name, type_, reflected, compare_to):
    """Игнорируем служебные таблицы (если будут), всё остальное — в автоген."""
    if type_ == "table" and name in {"alembic_version"}:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=_include_object,
        compare_type=True,
        compare_server_default=True,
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
            target_metadata=target_metadata,
            include_object=_include_object,
            compare_type=True,
            compare_server_default=True,
            # Для SQLite: batch-режим, чтобы автогенерация умела ALTER COLUMN.
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

Ключевые моменты:
- `compare_type=True` и `compare_server_default=True` нужны, чтобы автоген видел разницу между `Integer` и `BigInteger` (у нас был ручной `ALTER COLUMN mt5_ticket TYPE BIGINT`) и между серверными дефолтами.
- `ALEMBIC_DATABASE_URL` — запасной рычаг: CI/тесты подставляют свой URL, не трогая `.env`.
- `render_as_batch` на SQLite включает «copy-and-move» для ALTER-ов, которых SQLite нативно не поддерживает.

## 4. Baseline на существующей прод-БД (критический раздел)

У прод-БД куча правок, накопленных текущими стартовыми `ALTER TABLE ... IF NOT EXISTS`. Задача — получить baseline-ревизию, которая описывает ровно текущее прод-состояние, и пометить её применённой, не выполняя DDL.

### 4.1 Чек-лист с командами

| # | Шаг | Где | Команда |
|---|---|---|---|
| A | Полный бэкап прод-БД (custom format) | прод | `pg_dump -Fc -U postgres trading_journal -f C:\trading-journal\backups\pre_alembic_<ts>.dump` |
| B | Schema-only дамп для сверки | прод | `pg_dump -s -U postgres trading_journal -f C:\trading-journal\backups\pre_alembic_schema.sql` |
| C | Забрать оба файла на локалку | локально | RDP/SCP |
| D | Поднять чистую Postgres локально | локально | `docker run --rm -d --name alembic_clean -e POSTGRES_PASSWORD=x -p 55432:5432 postgres:16-alpine` |
| E | `Base.metadata.create_all()` в чистую БД | локально | короткий Python-скрипт (см. 4.2) |
| F | Инициализировать Alembic в `backend/` | локально | `alembic -c backend/alembic.ini init alembic` — потом перезаписать `env.py` (см. 3.2) |
| G | Сгенерировать baseline-ревизию от чистой БД | локально | `ALEMBIC_DATABASE_URL=postgresql://postgres:x@localhost:55432/postgres alembic -c backend/alembic.ini revision --autogenerate -m "baseline"` |
| H | Развернуть прод-схему во вторую локальную БД | локально | `createdb -h localhost -p 55432 -U postgres prod_clone && psql -f pre_alembic_schema.sql ...` |
| I | Сравнить baseline vs прод | локально | `pg_dump -s --schema-only prod_clone > prod.sql` + diff против выдачи `alembic upgrade head` на третьей чистой БД |
| J | Отредактировать baseline руками (см. 4.3) | локально | правка `backend/alembic/versions/<ts>_baseline.py` |
| K | Прогнать baseline на третьей чистой БД и заново сверить с прод | локально | diff должен быть пустой |
| L | Закоммитить, развернуть код на прод | git | — |
| M | На проде пометить baseline применённым без DDL | прод | `alembic -c backend/alembic.ini stamp head` |
| N | Перезапустить бэкенд | прод | см. раздел 7 |

Оценка времени: A–C около получаса с учётом сети; D–K — 2–4 часа включая ручную правку baseline; L–N — 20–30 минут в окне.

### 4.2 Мини-скрипт для шага E

`scripts/baseline_create_all.py`:

```python
"""Временный скрипт: заливает текущую SQLAlchemy-схему в чистую БД."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DATABASE_URL"] = "postgresql://postgres:x@localhost:55432/postgres"
from backend.database import engine, Base
from backend import models  # noqa: F401

Base.metadata.create_all(bind=engine)
print("create_all done")
```

Запуск:

```bash
python scripts/baseline_create_all.py
```

После этого на чистой БД `alembic revision --autogenerate -m "baseline"` создаст ревизию, которая представляет весь `Base.metadata`. После ревью и правок скрипт удаляется (baseline — одноразовая процедура).

### 4.3 Что автоген «съест неправильно» — список ручных правок baseline

На этом репо автоген даст следующие промахи (их нужно закрыть руками в `backend/alembic/versions/<ts>_baseline.py`):

1. **Композитные `UniqueConstraint` на `trades`** — их семь штук в `__table_args__`:
   - `uq_trades_user_mt5_ticket (user_id, mt5_ticket)`
   - `uq_trades_user_bybit_order_id (user_id, bybit_order_id)`
   - `uq_trades_user_binance_trade_id (user_id, binance_trade_id)`
   - `uq_trades_user_quik_trade_num (user_id, quik_trade_num)`
   - `uq_trades_user_ctrader_deal_id (user_id, ctrader_deal_id)`
   - `uq_trades_user_ctrader_order_id (user_id, ctrader_order_id)`
   - `uq_trades_user_external_id (user_id, external_id)`

   Автоген сгенерирует `op.create_unique_constraint`, но на проде они сейчас созданы как **уникальные индексы** (`CREATE UNIQUE INDEX`), а не как constraints. Это одна и та же семантика, но имена живут в разных системных каталогах. В baseline нужно оставить форму `op.create_index(..., unique=True)`, чтобы не ловить «already exists»/«does not exist» на стампе. После стампа модели в `models.py` остаются с `UniqueConstraint` — они совпадают по имени с индексом, SQLAlchemy такое проглатывает, а следующая реальная миграция (если появится) будет сравнивать по имени.

2. **`UniqueConstraint("user_id", "name", name="uq_import_templates_user_name")`** на `import_templates` — это настоящий constraint, не индекс. Автоген справится, но проверить имя.

3. **`Enum tradestatus`** с добавленным значением `cancelled`. Автоген увидит `TradeStatus` и попытается создать тип; на проде тип уже существует. В baseline оставить `op.execute("CREATE TYPE tradestatus AS ENUM ('open','closed','cancelled')")` и убедиться, что все три значения перечислены в том же порядке, что сейчас в БД (проверить через `SELECT unnest(enum_range(NULL::tradestatus))`).

4. **Тип `mt5_ticket`** — в моделях `BigInteger`, в прод-БД это `BIGINT` после ручного `ALTER COLUMN ... TYPE BIGINT` в старом коде. Сверить в `prod.sql`; если автоген поставил `INTEGER` (такого быть не должно при `compare_type=True`, но это стоит проверить) — исправить на `BigInteger`.

5. **Индексы, созданные «вручную» вне моделей**:
   - `ix_trades_account_close (account_id, close_time)`
   - `ix_trades_account_status_pl (account_id, status, profit_loss)`
   - `ix_trades_user_close (user_id, close_time)`
   - `ix_trades_user_symbol_close (user_id, symbol, close_time)`
   - `ix_accounts_user_id`, `ix_trades_account_id`, `ix_trades_open_time`, `ix_trades_symbol`, `ix_trades_status`, `ix_trades_close_time` — часть создаются через `index=True` в моделях, часть добавлены вручную. Сверить по `\di+` на проде и добавить в baseline недостающие `op.create_index`.

6. **`server_default` на boolean-колонках**. Модели объявляют `default=False` (Python-уровень), а на проде колонки созданы с `DEFAULT FALSE` (SQL-уровень, из-за старого `ADD COLUMN ... BOOLEAN DEFAULT FALSE`). Проверить в `pg_dump -s` и в baseline писать `server_default=sa.text("false")` для тех колонок, где прод имеет серверный дефолт:
   - `accounts.bybit_testnet`, `accounts.binance_testnet`, `accounts.ctrader_needs_reauth`, `accounts.ctrader_is_live`
   - `users.is_verified`, `users.is_admin`, `users.has_viewed_tutorial`
   - `subscriptions.manual_override`
   - `ai_mentor_messages.is_visible` (`true`)
   - `ai_analyses.analysis_type` (`'stats'`)
   - `support_tickets.category` (`'support'`)
   - `users.base_currency` (`'USD'`)

7. **CHECK-constraints** — в проекте явных `CheckConstraint` нет (проверено чтением `models.py`). Если Postgres сгенерировал скрытые (напр., на enum) — оставляем как есть.

8. **Типы `TIMESTAMPTZ` vs `TIMESTAMP`**. Все `DateTime(timezone=True)` в моделях — это `TIMESTAMPTZ` в Postgres, `TIMESTAMP` в SQLite. Проверить, что автоген сгенерировал `sa.DateTime(timezone=True)` для всех таких колонок (особенно поздно добавленных: `users.last_activity_at`, `users.last_login_at`, `users.password_changed_at`, `users.stripe_customer_id` (этот — VARCHAR UNIQUE), `accounts.ctrader_token_expires_at`, `support_tickets.user_read_at`).

9. **Foreign keys, созданные старым ALTER-ом**: `tags.user_id -> users.id` добавлен отдельно. В моделях объявлен `ForeignKey("users.id")`. Проверить, что baseline его включает.

### 4.4 Валидация

После шага K:

```bash
# Три чистых БД, одинаковая схема
diff <(pg_dump -s -h localhost -p 55432 -U postgres prod_clone | _normalize) \
     <(pg_dump -s -h localhost -p 55432 -U postgres alembic_head | _normalize)
```

`_normalize` — sed-фильтр, убирающий имена владельцев, комментарии и `SET`-ы в начале дампа. Diff должен быть пустой (или содержать только различия по порядку constraint-ов — безвредно).

На проде после `stamp head`:

```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -d trading_journal -c "SELECT version_num FROM alembic_version;"
```

должен вернуть хеш baseline-ревизии.

## 5. Удаление стартовых ALTER-ов из `main.py`

Удаляем строки `backend/main.py` с 40 по 386 включительно — весь блок «создание таблиц + миграция колонок + создание индексов». Конкретно:

- `models.Base.metadata.create_all(bind=engine)` (стр. 41) — **оставляем только за флагом**, см. ниже.
- Блок `if is_postgres:` с `ALTER TYPE tradestatus ADD VALUE` (стр. 46–52).
- Списки `_account_cols`, `_trade_cols` и все циклы `for col, col_type in ...` (стр. 55–349).
- Список `_indexes` и цикл `for idx_name, table, col in ...` (стр. 352–386).
- Вспомогательные функции `_validate_identifier`, `_validate_col_list` и регексы в верхней части (стр. 17–33) — больше не нужны, после удаления DDL.

Оставшийся импорт `from sqlalchemy import text` тоже можно убрать, если он больше нигде в файле не используется (проверить grep-ом).

**Компромисс для dev-окружения.** Удалять `create_all` полностью не очень удобно: разработчик, клонировавший репо, хочет поднять чистую SQLite/Postgres в один шаг. Решение — оставить `create_all`, но за флагом окружения:

```python
# backend/main.py  (новый минимальный блок на месте удалённых 350 строк)
import os

if os.getenv("DB_AUTO_CREATE") == "1":
    # Только для локальной разработки / CI. На проде запускаем alembic upgrade head.
    models.Base.metadata.create_all(bind=engine)
```

Проект-дефолт: `DB_AUTO_CREATE=1` в `backend/.env.example` и `docker-compose.yml` (dev) не ставим — новичок напорется на ошибку «нет таблиц» и прочитает README. Или ставим и добавляем в README «для dev». Выбираем вариант «не ставим», чтобы поведение dev и prod различалось меньше; инструкция `alembic upgrade head` становится единственным правильным способом поднять схему.

## 6. Fernet-колонки в миграциях

Alembic видит `mt5_password`, `bybit_api_*`, `binance_api_*`, `ctrader_access_token`, `ctrader_refresh_token` как обычные `VARCHAR` — для структуры БД этого достаточно. Проблема появится, если миграция должна **преобразовать** зашифрованные данные (например, ротация `ENCRYPTION_KEY` или переход на другой алгоритм).

Шаблон data-миграции:

```python
"""rotate_fernet_key

Revision ID: 20260515_0900_rotate_fernet_key
"""
from alembic import op
import sqlalchemy as sa

# Оба ключа нужны: старый — для расшифровки имеющихся строк, новый — для
# шифрования обратно. Принимаем через переменные окружения, чтобы ключ
# не попал в историю коммитов.
import os
from cryptography.fernet import Fernet

OLD_KEY = os.environ["OLD_ENCRYPTION_KEY"].encode()
NEW_KEY = os.environ["NEW_ENCRYPTION_KEY"].encode()

revision = "20260515_0900_rotate_fernet_key"
down_revision = "..."
branch_labels = None
depends_on = None


def upgrade() -> None:
    old = Fernet(OLD_KEY)
    new = Fernet(NEW_KEY)
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, mt5_password, bybit_api_key, bybit_api_secret "
        "FROM accounts WHERE mt5_password IS NOT NULL OR bybit_api_key IS NOT NULL"
    )).fetchall()
    for r in rows:
        updates = {}
        for col in ("mt5_password", "bybit_api_key", "bybit_api_secret"):
            val = getattr(r, col)
            if not val:
                continue
            try:
                plaintext = old.decrypt(val.encode())
            except Exception:
                # Унаследованное незашифрованное значение — пропускаем.
                continue
            updates[col] = new.encrypt(plaintext).decode()
        if updates:
            conn.execute(
                sa.text("UPDATE accounts SET " + ", ".join(f"{k} = :{k}" for k in updates) + " WHERE id = :id"),
                {**updates, "id": r.id},
            )


def downgrade() -> None:
    raise RuntimeError("Rotation is one-way; restore from dump to revert.")
```

Важно: **не импортировать `backend.encryption`** в миграциях — модуль читает `ENCRYPTION_KEY` из `config.settings`, и в миграции он зафиксирован на «новый» ключ, тогда как для расшифровки нужен «старый». Поэтому Fernet используется напрямую и ключи читаются из `os.environ`.

## 7. Интеграция в деплой

### 7.1 Docker

`backend/Dockerfile` — без изменений (CMD остаётся на `uvicorn`).

`docker-compose.yml` — переопределяем `command` только для сервиса `backend`:

```yaml
  backend:
    build:
      context: ./backend
    restart: unless-stopped
    depends_on:
      db:
        condition: service_healthy
    environment:
      DATABASE_URL: postgresql://postgres:${DB_PASSWORD:-changeme}@db:5432/trading_journal
      SECRET_KEY: ${SECRET_KEY:-change-this-to-a-strong-random-key}
      ENCRYPTION_KEY: ${ENCRYPTION_KEY:-}
      CORS_ORIGINS: http://localhost:3000,http://frontend:3000
    command: sh -c "alembic -c backend/alembic.ini upgrade head && python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000"
    ports:
      - "8000:8000"
```

Рабочая директория контейнера `/app`, код лежит в `/app/backend/`, поэтому путь к конфигу относительный — `backend/alembic.ini`.

### 7.2 Windows VPS (прод)

Текущий старт бэкенда — `.bat`-файл в папке Startup (см. `reference_deploy.md`). Обновлённая версия:

```bat
@echo off
cd /d C:\trading-journal
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
if errorlevel 1 (
    echo ALEMBIC UPGRADE FAILED — not starting backend.
    pause
    exit /b 1
)
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Плюс в `reference_deploy.md` добавить шаг в разделе «Deploy updates to production → Backend only changes»:

```powershell
# После git pull:
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m pip install -r backend\requirements.txt
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
# И только потом запускать uvicorn.
```

### 7.3 Rollback

`alembic -c backend/alembic.ini downgrade -1` откатывает одну ревизию. Ограничения:

- Если ревизия содержала **data-миграцию** (например, backfill `trades.user_id` из `accounts.user_id`), `downgrade` не вернёт прежние значения — колонка просто будет обнулена или дропнута. Потеря данных реальна. В таких ревизиях в `downgrade()` писать `raise RuntimeError("irreversible; restore from backup")` и в план выката закладывать восстановление из дампа (A из раздела 4.1).
- `alembic downgrade base` оставит пустую `alembic_version` и пустую схему. Никогда не использовать на проде без дампа рядом.
- Если Alembic окончательно встал поперёк (см. раздел 11), экстренный план — вернуть старый `main.py` с ALTER-ами, дропнуть `alembic_version` и жить дальше. Шаги описаны в п. 11.

## 8. Тестирование

### 8.1 Unit-тест «модель == миграции»

`backend/tests/test_migrations.py`:

```python
import os
import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine
from sqlalchemy.schema import MetaData

from backend.database import Base
from backend import models  # noqa: F401

@pytest.fixture
def empty_db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path/'t.db'}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    return url

def test_head_matches_metadata(empty_db):
    cfg = Config("backend/alembic.ini")
    command.upgrade(cfg, "head")

    engine = create_engine(empty_db)
    reflected = MetaData()
    reflected.reflect(bind=engine)

    model_tables = set(Base.metadata.tables) - {"alembic_version"}
    db_tables = set(reflected.tables) - {"alembic_version"}
    assert model_tables == db_tables, (
        f"Модели и миграции разошлись. "
        f"Только в моделях: {model_tables - db_tables}. "
        f"Только в БД: {db_tables - model_tables}. "
        "Запусти `alembic revision --autogenerate -m ...` и закоммить ревизию."
    )
```

Этот тест ловит самую частую ошибку: «изменил `models.py`, но забыл сгенерировать ревизию». Тест не идеален — `reflect` на SQLite не видит тонкости (server defaults, типы timestamp-tz), но расхождение по именам таблиц/колонок он ловит. Для более строгой проверки на Postgres используется CI-джоб (п. 8.3).

### 8.2 Интеграционный прогон на копии прод-дампа

Перед слиянием ветки с новой ревизией:

```bash
# Локально
createdb -h localhost -p 55432 -U postgres prod_replay
pg_restore -h localhost -p 55432 -U postgres -d prod_replay pre_alembic_<ts>.dump  # дамп из 4.1
# Данные, но без пользовательских секретов (скраб tokens/passwords):
psql -h localhost -p 55432 -U postgres -d prod_replay -c \
    "UPDATE accounts SET mt5_password=NULL, bybit_api_key=NULL, bybit_api_secret=NULL, binance_api_key=NULL, binance_api_secret=NULL, ctrader_access_token=NULL, ctrader_refresh_token=NULL;"
ALEMBIC_DATABASE_URL=postgresql://postgres:x@localhost:55432/prod_replay \
    alembic -c backend/alembic.ini upgrade head
```

Если команда падает — миграция недопустима в текущем виде, надо доработать.

### 8.3 CI-джоб

Дополняем `.github/workflows/ci.yml`:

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
        with: { python-version: "3.13" }
      - run: pip install -r backend/requirements.txt
      - name: alembic upgrade head
        env:
          ALEMBIC_DATABASE_URL: postgresql://postgres:x@localhost:5432/postgres
        run: alembic -c backend/alembic.ini upgrade head
      - name: Проверить, что autogenerate чист (нет несохранённых изменений моделей)
        env:
          ALEMBIC_DATABASE_URL: postgresql://postgres:x@localhost:5432/postgres
        run: |
          alembic -c backend/alembic.ini revision --autogenerate -m "ci_probe" --rev-id ci_probe
          # Если файл содержит непустые op.*, значит разработчик забыл ревизию.
          python -c "
          import re, pathlib, sys
          f = next(pathlib.Path('backend/alembic/versions').glob('*ci_probe*.py'))
          body = f.read_text()
          ops = re.findall(r'op\\.[a-z_]+\\(', body)
          non_pass = [o for o in ops if o not in {'op.f('}]
          if non_pass:
              print('Несохранённые изменения моделей:', non_pass); sys.exit(1)
          "
```

Это ловит сценарий «поменял модель, забыл ревизию».

## 9. Принятая рабочая практика

1. Любая правка `backend/models.py` сопровождается `alembic revision --autogenerate -m "verb_object"` в том же коммите/PR.
2. После автогена — **обязательное ревью файла ревизии**. Типичные правки:
   - Заменить `op.create_unique_constraint` на `op.create_index(..., unique=True)`, если в прод-БД она уже живёт как индекс (см. 4.3.1).
   - Проверить `server_default` на boolean/enum-колонках.
   - Для больших таблиц (`trades`) разнести «add NOT NULL column with default» на две ревизии: сначала nullable, затем заполнить, затем `alter_column nullable=False`.
3. Имена ревизий — `file_template` из `alembic.ini` даёт `YYYYMMDD_HHMM_<slug>.py` (человекочитаемо в git log).
4. Indexes on trades — через `CREATE INDEX CONCURRENTLY`, чтобы не ловить блокировку на прод-таблице:

   ```python
   def upgrade():
       with op.get_context().autocommit_block():
           op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_trades_foo ON trades(foo)")
   ```

   Автоген этого **не умеет** — пишем руками.

### 9.1 Три типовых примера

**Пример 1 — добавить колонку в `Trade`.**

```python
# backend/models.py
class Trade(Base):
    ...
    new_flag = Column(Boolean, nullable=True, default=False)
```

```bash
alembic -c backend/alembic.ini revision --autogenerate -m "add_trade_new_flag"
# ревью → коммит
```

**Пример 2 — новый composite unique.** Автогену не доверяем, пишем руками:

```python
def upgrade():
    op.create_index(
        "uq_trades_user_some_new_id",
        "trades",
        ["user_id", "some_new_id"],
        unique=True,
    )

def downgrade():
    op.drop_index("uq_trades_user_some_new_id", table_name="trades")
```

**Пример 3 — ротация Fernet-ключа.** См. шаблон в разделе 6.

## 10. Риски и открытые вопросы

- **Baseline не совпадает с прод.** Митигация: шаг K из раздела 4.1 (diff schemas) + бэкап из шага A держать месяц. Если после `stamp head` всплывёт расхождение — первая «настоящая» ревизия сделает доводку, а не паниковать.
- **Разработчик забыл сгенерировать ревизию.** Ловится CI-джобом (8.3) и `test_migrations.py` (8.1).
- **SQLite в dev.** Не поддерживает `ALTER COLUMN TYPE`, drop-с-переименованием и т.д. Решения:
  (a) Все dev-окружения переводим на Postgres (проще: `docker compose up db`). Рекомендую.
  (b) В миграциях использовать `with op.batch_alter_table()` — Alembic сам эмулирует copy-and-move. Работает, но медленнее и не все случаи покрывает.
  Пока база небольшая — берём (a), `sqlite` остаётся только в `test_migrations.py`.
- **Стартовые backfill-ы** (`UPDATE trades SET user_id = accounts.user_id`, `UPDATE tags SET user_id = first_user`, `source='import'` при импорте) — эти операции уже выполнены на проде. В baseline `upgrade()` их не повторяем (схема и так уже содержит результат); если кто-то поднимает свежую БД через `alembic upgrade head`, backfill-ам неоткуда взяться (таблицы пустые) — тоже ок. Документируем этот нюанс в docstring baseline-ревизии.
- **Прод и dev запускают разные версии Python** (3.12 vs 3.13). Alembic и SQLAlchemy на обоих работают; проверить, что `compare_type`/`compare_server_default` дают одинаковый вывод — прогнать CI на 3.12 тоже.
- **Concurrent-index на больших таблицах.** Требует подключения вне транзакции (`autocommit_block`). Автоген этого не делает — ручная правка обязательна.
- **Шифрованные колонки и data-миграции.** Пишем прямые Fernet-вызовы с ключами из env, НЕ импортируем `backend.encryption` (см. раздел 6).

## 11. План выката (откат всей затеи)

Если в первые недели Alembic принесёт больше боли, чем пользы:

1. На проде: `DROP TABLE alembic_version;` в psql.
2. В git: `git revert <commit_с_удалением_ALTER>` (или cherry-pick старого `main.py`).
3. Убрать шаг `alembic upgrade head` из `.bat` и `docker-compose.yml`.
4. Перезапустить бэкенд — стартовые `ALTER TABLE IF NOT EXISTS` снова приведут схему в согласованное состояние.
5. Папку `backend/alembic/` оставить закоммиченной, но неиспользуемой, — на случай повторной попытки.

Выкат не теряет данные: `alembic_version` — единственный артефакт, который удаляем.

## 12. Проверочные команды

Локально после настройки:

```bash
alembic -c backend/alembic.ini current              # покажет текущую ревизию
alembic -c backend/alembic.ini history --verbose    # вся цепочка
alembic -c backend/alembic.ini heads                # должна быть одна голова
alembic -c backend/alembic.ini check                # 1.13+: проверяет, что модели == head
```

На проде:

```powershell
# Ревизия, на которой живёт БД
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini current
# Сверить структуру критичной таблицы до/после
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -d trading_journal -c "\d+ trades" > trades_after.txt
diff trades_before.txt trades_after.txt
```

## 13. Оценка трудозатрат

| Этап | Часы |
|---|---|
| Установить alembic, настроить `alembic.ini` + `env.py` | 1 |
| Собрать baseline: дампы, чистая БД, автоген | 1 |
| Ручная правка baseline (раздел 4.3), валидация diff-ом | 2–3 |
| Удалить старый DDL из `main.py`, оставить `DB_AUTO_CREATE` | 0.5 |
| Docker-compose команда + Windows `.bat` + правка deploy-памятки | 0.5 |
| `test_migrations.py` + CI-джоб | 1.5 |
| Прогон на копии прод-дампа, окно выката | 1 |
| Документация в `CLAUDE.md` (раздел «Migrations») | 0.5 |
| **Итого** | **~8–10 часов** |

## 14. Поставка (пофайлово)

- `backend/alembic.ini` — новый.
- `backend/alembic/env.py` — новый (полностью заменён после `alembic init`).
- `backend/alembic/script.py.mako` — новый, из `alembic init`.
- `backend/alembic/versions/<ts>_baseline.py` — новый, отредактирован вручную.
- `backend/main.py` — удалены блоки DDL (строки 17–33, 40–386), оставлен `create_all` за флагом.
- `backend/tests/test_migrations.py` — новый.
- `.github/workflows/ci.yml` — добавлен job `migrations`.
- `docker-compose.yml` — добавлен `command: sh -c "alembic upgrade head && uvicorn ..."` в сервисе `backend`.
- `backend/Dockerfile` — без изменений.
- `scripts/baseline_create_all.py` — одноразовый, удаляем после успешного baseline.
- `CLAUDE.md` — новый раздел «Database migrations» с коротким «как добавить колонку».
- `reference_deploy.md` (в памяти, не в репо) — добавить шаг `alembic upgrade head` в деплой-инструкцию.

---

## Ready-to-execute checklist (вставить в TodoWrite)

- [ ] Убедиться, что `alembic` установлен в прод-venv
- [ ] Снять полный `pg_dump -Fc` прод-БД и забрать локально
- [ ] Снять `pg_dump -s` прод-схемы и забрать локально
- [ ] Поднять чистую Postgres в Docker на порту 55432
- [ ] `alembic init alembic` внутри `backend/`, переписать `env.py` (раздел 3.2)
- [ ] Создать `backend/alembic.ini` с `file_template` (раздел 3.1)
- [ ] Скрипт `scripts/baseline_create_all.py`, залить `Base.metadata` в чистую БД
- [ ] `alembic revision --autogenerate -m "baseline"` от чистой БД
- [ ] Восстановить прод-схему во вторую локальную БД, сравнить с автогеном
- [ ] Исправить baseline: композитные уникальные индексы (7 шт. на `trades` + `import_templates`), enum `tradestatus`, `BigInteger mt5_ticket`, server-defaults, `TIMESTAMPTZ` колонки, вручную созданные индексы (раздел 4.3)
- [ ] Третья чистая БД: `alembic upgrade head`, diff против прод-схемы — пусто
- [ ] Удалить DDL-блоки из `backend/main.py`, оставить `create_all` за `DB_AUTO_CREATE=1`
- [ ] Обновить `docker-compose.yml` (добавить `command:` с `alembic upgrade head`)
- [ ] Обновить `backend.bat` на проде (добавить `alembic upgrade head` перед uvicorn)
- [ ] `backend/tests/test_migrations.py`: прогон head на SQLite и сверка с `Base.metadata`
- [ ] CI-джоб `migrations` в `.github/workflows/ci.yml`
- [ ] Прогнать `alembic upgrade head` на копии прод-дампа локально — проверить, что работает
- [ ] На проде: бэкап, `git pull`, `pip install -r backend/requirements.txt`, `alembic stamp head`
- [ ] Перезапустить бэкенд, убедиться что стартует, проверить `alembic current` = baseline
- [ ] Первая тест-ревизия (например, «add trade.new_flag nullable») как smoke-test всей цепочки
- [ ] Обновить `CLAUDE.md`: секция «Database migrations»
- [ ] Обновить `reference_deploy.md`: добавить шаг `alembic upgrade head` в деплой-workflow
