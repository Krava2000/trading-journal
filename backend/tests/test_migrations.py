"""Smoke: alembic upgrade head на чистом SQLite строит те же таблицы, что и
Base.metadata. Ловит «изменил models.py, забыл сгенерировать ревизию».
Глубокую проверку (типы, server_default, enum) делает CI-job на Postgres."""
from pathlib import Path

import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect

from backend.database import Base
from backend import models  # noqa: F401

# Путь от файла, не от cwd: тесты запускают и из backend/, и из корня репо.
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture
def upgraded_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    cfg = Config(str(ALEMBIC_INI))
    command.upgrade(cfg, "head")
    return url


def test_head_builds_all_tables(upgraded_sqlite):
    engine = create_engine(upgraded_sqlite)
    db_tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    model_tables = set(Base.metadata.tables) - {"alembic_version"}
    missing = model_tables - db_tables
    # e55a16e320d8 dropped the legacy copier_master/copier_slaves tables that
    # c15cade00001 had retained for one release, so nothing extra survives now.
    extra = db_tables - model_tables
    assert not missing and not extra, (
        f"Модели и миграции разошлись. Нет в БД: {missing}. Лишние в БД: {extra}. "
        "Запусти `alembic -c backend/alembic.ini revision --autogenerate -m ...` и закоммить ревизию."
    )
