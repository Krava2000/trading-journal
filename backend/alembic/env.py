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
from backend.encryption import EncryptedString  # noqa: E402

config = context.config
if config.config_file_name is not None:
    # disable_existing_loggers=False: при in-process запуске (тесты, command.*)
    # дефолтный fileConfig глушит уже созданные логгеры backend.* навсегда.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

_db_url = os.getenv("ALEMBIC_DATABASE_URL") or settings.DATABASE_URL
# set_main_option прогоняет значение через интерполяцию configparser —
# голый % в URL (например %40 в пароле) роняет каждую команду. Экранируем.
config.set_main_option("sqlalchemy.url", _db_url.replace("%", "%%"))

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


def _render_item(type_, obj, autogen_context):
    """EncryptedString — TypeDecorator с impl = String; в DDL это VARCHAR.
    Рендерим sa.String(), чтобы файлы ревизий не импортировали код приложения
    (иначе рефакторинг backend/encryption.py ломал бы исторические миграции)."""
    if type_ == "type" and isinstance(obj, EncryptedString):
        return "sa.String()"
    return False


_common = dict(
    target_metadata=target_metadata,
    include_object=_include_object,
    compare_type=True,
    compare_server_default=True,
    process_revision_directives=_process_revision_directives,
    render_item=_render_item,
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
