"""Фильтры и страницы отсортированного среза очереди."""

import re
from urllib.parse import parse_qs

from .analysis import PRIORITIES
from .store import CATEGORIES, STATUS_SOURCES

STATUSES = tuple(STATUS_SOURCES)


def queue_options(query):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=16)
    view = params.get("view", ["list"])[0]
    choices = {
        "view": ("list", "board"),
        "status": ("all", "active", *STATUSES),
        "category": ("", *CATEGORIES),
        "priority": ("", *PRIORITIES),
        "sla": ("", "ok", "risk", "overdue", "met"),
    }
    page_fields = ("page",) if view == "list" else tuple(f"{status}_page" for status in STATUSES)
    number_fields = (*page_fields, "page_size")
    allowed = {*choices, *number_fields, "query", "focus"}
    if any(key not in allowed or len(values) != 1 for key, values in params.items()):
        raise ValueError("Неизвестный или повторяющийся параметр очереди.")
    values = {key: items[0] for key, items in params.items()}
    for key, options in choices.items():
        if key in values and values[key] not in options:
            raise ValueError(f"Недопустимое значение параметра {key}.")
    for key in number_fields:
        if key in values:
            value = values[key]
            limit = 100 if key == "page_size" else 999_999_999
            if not re.fullmatch(r"[0-9]{1,9}", value) or not 1 <= int(value) <= limit:
                raise ValueError(f"Параметр {key} должен быть целым числом от 1 до {limit}.")
            values[key] = int(value)
    return values


def page_of(tickets, page, size, focus):
    total = len(tickets)
    pages = max(1, (total + size - 1) // size)
    if focus:
        index = next((i for i, ticket in enumerate(tickets) if ticket["external_id"] == focus), None)
        if index is not None:
            page = index // size + 1
    page = min(page, pages)
    start = (page - 1) * size
    return {
        "tickets": tickets[start:start + size],
        "pagination": {"page": page, "page_size": size, "pages": pages, "total": total},
    }


def ticket_pages(tickets, options):
    board = options.get("view") == "board"
    status = options.get("status", "all")
    query = options.get("query", "").strip().casefold()
    focus = options.get("focus")
    size = options.get("page_size", 5 if board else 10)
    filters = {key: options[key] for key in ("category", "priority", "sla") if options.get(key)}
    visible = [
        ticket for ticket in tickets
        if (status == "all" or ticket["status"] == status
            or (status == "active" and ticket["status"] != "resolved"))
        and all(ticket[key] == value for key, value in filters.items())
        and (not query or query in ticket["title"].casefold() or query in ticket["external_id"].casefold())
    ]
    if board:
        result = {"columns": {
            status: page_of(
                [ticket for ticket in visible if ticket["status"] == status],
                options.get(f"{status}_page", 1), size, focus,
            )
            for status in STATUSES
        }}
    else:
        result = page_of(visible, options.get("page", 1), size, focus)
    if focus and not any(ticket["external_id"] == focus for ticket in visible):
        detail = next((ticket for ticket in tickets if ticket["external_id"] == focus), None)
        if detail is not None:
            result["focused_ticket"] = detail
    return result
