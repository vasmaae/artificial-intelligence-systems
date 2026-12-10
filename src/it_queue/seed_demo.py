"""Загрузить демонстрационные заявки относительно времени запуска."""

import os
from datetime import datetime, timezone

from .store import connect, demo_rows, initialize, insert


def seed_demo(database, now):
    with connect(database) as db:
        initialize(db)
        return insert(db, list(demo_rows(now)))


def main():
    result = seed_demo(os.getenv("DATABASE_URL", ""), datetime.now(timezone.utc))
    print(f"Добавлено демозаявок: {result['inserted']}. Уже есть: {result['skipped']}.")
