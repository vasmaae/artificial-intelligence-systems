"""Однократный перенос заявок из прежнего хранилища в PostgreSQL."""

import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from psycopg import Error

from .store import FIELDS, connect, initialize, insert, validate


def read_legacy(path, now):
    address = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(address, uri=True)) as source:
        rows = []
        for row in source.execute(f"SELECT {', '.join(FIELDS)} FROM tickets ORDER BY id"):
            try:
                rows.append(validate(dict(zip(FIELDS, row, strict=True)), now))
            except ValueError as error:
                raise ValueError(f"Заявка {row[0]}. {error}") from error
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Файл прежней базы SQLite")
    args = parser.parse_args()
    try:
        rows = read_legacy(args.source, datetime.now(timezone.utc))
        with connect(os.getenv("DATABASE_URL", "")) as db:
            initialize(db)
            result = insert(db, rows)
    except (sqlite3.Error, Error, ValueError) as error:
        parser.exit(1, f"Перенос прерван. {error}\n")
    print(f"Перенесено {result['inserted']}, уже есть {result['skipped']}.")
