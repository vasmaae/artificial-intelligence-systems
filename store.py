"""Проверка входных данных, импорт CSV и хранение в SQLite."""

import csv
import io
import re
import sqlite3
from datetime import timedelta
from random import Random

from analysis import parse_time, timestamp

CATEGORIES = ("Доступы", "Сеть", "Рабочие места", "Сервисы", "Прочее")
TRANSITIONS = {"in_progress": "new", "resolved": "in_progress"}
FIELDS = ("external_id", "created_at", "title", "category", "impact", "urgency", "sla_hours", "status", "resolved_at")
INSERT = """
INSERT INTO tickets (external_id, created_at, title, category, impact, urgency, sla_hours, status, resolved_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(external_id) DO NOTHING
"""


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


def initialize(db):
    db.execute("""
    CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY,
        external_id TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        impact INTEGER NOT NULL CHECK (impact BETWEEN 0 AND 10),
        urgency INTEGER NOT NULL CHECK (urgency BETWEEN 0 AND 10),
        sla_hours INTEGER NOT NULL CHECK (sla_hours BETWEEN 1 AND 720),
        status TEXT NOT NULL CHECK (status IN ('new', 'in_progress', 'resolved')),
        resolved_at TEXT,
        CHECK ((status = 'resolved') = (resolved_at IS NOT NULL))
    )
    """)


def bounded_int(value, label, lower, upper):
    if type(value) is str and re.fullmatch(r"[0-9]{1,3}", value):
        value = int(value)
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{label} — целое число от {lower} до {upper}.")
    return value


def validate(row, now):
    external_id = row["external_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", external_id):
        raise ValueError("Идентификатор должен содержать 1–64 латинских букв, цифр, дефисов или подчёркиваний.")
    title = row.get("title", "")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 160 or not title.isprintable():
        raise ValueError("Тема должна содержать от 1 до 160 печатных символов.")
    category = row.get("category")
    if category not in CATEGORIES:
        raise ValueError("Выберите категорию из справочника.")
    impact = bounded_int(row.get("impact"), "Влияние", 0, 10)
    urgency = bounded_int(row.get("urgency"), "Срочность", 0, 10)
    sla_hours = bounded_int(row.get("sla_hours"), "Срок SLA", 1, 720)
    created = parse_time(row["created_at"])
    if created > now:
        raise ValueError("Дата поступления не может быть в будущем.")
    status = row["status"]
    resolved_at = row["resolved_at"] or None
    if status not in ("new", *TRANSITIONS) or (status == "resolved") != bool(resolved_at):
        raise ValueError("Допустимые статусы: new, in_progress, resolved. Дата завершения нужна только для resolved.")
    if resolved_at and not created <= parse_time(resolved_at) <= now:
        raise ValueError("Дата завершения должна быть между поступлением и текущим временем.")
    return external_id, timestamp(created), title.strip(), category, impact, urgency, sla_hours, status, resolved_at


def load_csv(data, now):
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(reader, ())) != FIELDS:
            raise ValueError("Заголовок CSV должен совпадать с шаблоном.")
        rows = []
        for cells in reader:
            if not cells:
                continue
            if len(rows) == 1000:
                raise ValueError("За один импорт можно загрузить до 1000 заявок.")
            try:
                if len(cells) != len(FIELDS):
                    raise ValueError(f"Ожидается {len(FIELDS)} столбцов.")
                rows.append(validate(dict(zip(FIELDS, cells)), now))
            except ValueError as error:
                raise ValueError(f"Строка {reader.line_num}. {error}") from error
    except UnicodeDecodeError as error:
        raise ValueError("Сохраните файл CSV в UTF-8.") from error
    except csv.Error as error:
        raise ValueError(f"Строка {reader.line_num}. Проверьте формат CSV.") from error
    if not rows:
        raise ValueError("В CSV нет заявок.")
    return rows


def insert(db, rows):
    with db:
        cursor = db.executemany(INSERT, rows)
    return {"inserted": cursor.rowcount, "skipped": len(rows) - cursor.rowcount}


def advance(db, ticket_id, target, now):
    if not isinstance(target, str) or target not in TRANSITIONS:
        raise ValueError("Недопустимый целевой статус.")
    with db:
        updated = db.execute(
            "UPDATE tickets SET status = ?, resolved_at = ? WHERE id = ? AND status = ?",
            (target, timestamp(now) if target == "resolved" else None, ticket_id, TRANSITIONS[target]),
        )
    if updated.rowcount == 0:
        if db.execute("SELECT 1 FROM tickets WHERE id = ?", (ticket_id,)).fetchone() is None:
            raise LookupError("Заявка не найдена.")
        raise RuntimeError("Статус заявки уже изменён. Обновите очередь.")


def demo_rows(now):
    cases = (
        ("Сеть", "Недоступен VPN филиала", 10, 9, 4),
        ("Сервисы", "Не открывается корпоративная почта", 9, 8, 8),
        ("Доступы", "Запрос роли в системе учёта", 4, 5, 24),
        ("Рабочие места", "Принтер не принимает задания", 3, 4, 48),
        ("Доступы", "Заблокирована учётная запись", 6, 7, 8),
        ("Сеть", "Обрывы Wi-Fi в переговорной", 5, 6, 12),
        ("Сервисы", "Сбой выгрузки ежедневного отчёта", 8, 8, 12),
        ("Рабочие места", "Нужно обновить офисное приложение", 2, 2, 72),
        ("Прочее", "Запрос консультации по резервному копированию", 2, 1, 72),
        ("Сеть", "Потеря связи с сетевым хранилищем", 8, 9, 6),
    )
    active_ages = (5, 7, 9, 2, 6, 3, 11, 35, 8, 2)
    for index, ((category, title, impact, urgency, sla), hours) in enumerate(zip(cases, active_ages), 1):
        yield (f"DEMO-{index:03d}", timestamp(now - timedelta(hours=hours)), title, category,
               impact, urgency, sla, "new" if index % 2 else "in_progress", None)

    random = Random(42)
    for index in range(11, 41):
        category, title, impact, urgency, sla = random.choice(cases)
        duration = random.choice((2, 3, 5, 8, 12, 24, 36))
        created = now - timedelta(hours=duration + random.randrange(12, 300))
        yield (f"DEMO-{index:03d}", timestamp(created), title, category, impact, urgency,
               sla, "resolved", timestamp(created + timedelta(hours=duration)))
