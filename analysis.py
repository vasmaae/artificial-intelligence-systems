"""Нечёткая оценка приоритета и показатели потока заявок."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import product
from math import prod

STAMP = "%Y-%m-%dT%H:%M:%SZ"
TERMS = ("низкий", "средний", "высокий")
PRIORITIES = ("Низкий", "Средний", "Высокий", "Критический")


def timestamp(value):
    return value.astimezone(timezone.utc).strftime(STAMP)


def parse_time(value):
    parsed = datetime.strptime(value, STAMP).replace(tzinfo=timezone.utc)
    if timestamp(parsed) != value:
        raise ValueError("Используйте дату в формате 2026-11-10T12:00:00Z.")
    return parsed


def membership(value):
    """Левое плечо, треугольник и правое плечо на [0, 1]."""
    x = min(1.0, max(0.0, value))
    return max(0.0, 1 - 2 * x), 1 - abs(2 * x - 1), max(0.0, 2 * x - 1)


def infer(impact, urgency, elapsed_ratio):
    degrees = (membership(impact / 10), membership(urgency / 10), membership(elapsed_ratio))
    active_terms = [
        [(term, degree) for term, degree in enumerate(axis) if degree > 0]
        for axis in degrees
    ]
    rules = []
    for (i, mu_i), (u, mu_u), (s, mu_s) in product(*active_terms):
        weight = prod((mu_i, mu_u, mu_s))
        result = 10 + 17.5 * i + 15 * u + 7.5 * s
        if i == u == 2:
            result += 10
        rules.append({
            "impact": TERMS[i], "urgency": TERMS[u], "sla": TERMS[s],
            "weight": weight, "result": result,
        })

    score = round(
        sum(rule["weight"] * rule["result"] for rule in rules)
        / sum(rule["weight"] for rule in rules), 1,
    )
    level = sum(score >= threshold for threshold in (40, 60, 80))
    return {
        "score": score, "priority": PRIORITIES[level],
        "rules": sorted(rules, key=lambda rule: -rule["weight"]),
    }


def evaluate(ticket, now):
    created = parse_time(ticket["created_at"])
    finished = parse_time(ticket["resolved_at"]) if ticket["resolved_at"] else now
    deadline = created + timedelta(hours=ticket["sla_hours"])
    ratio = (finished - created) / (deadline - created)
    if finished > deadline:
        sla = "overdue"
    elif ticket["resolved_at"]:
        sla = "met"
    elif ratio >= 0.75:
        sla = "risk"
    else:
        sla = "ok"
    return {
        **ticket, "deadline": timestamp(deadline), "sla": sla,
        "elapsed_percent": round(ratio * 100, 1),
        **infer(ticket["impact"], ticket["urgency"], ratio),
    }


def snapshot(rows, now):
    tickets = [evaluate(dict(row), now) for row in rows]
    tickets.sort(key=lambda t: (t["status"] == "resolved", -t["score"], t["deadline"], t["id"]))
    active = [t for t in tickets if t["status"] != "resolved"]
    resolved = [t for t in tickets if t["status"] == "resolved"]
    arrivals = Counter(t["created_at"][:10] for t in tickets)
    completions = Counter(t["resolved_at"][:10] for t in resolved)
    categories = Counter(t["category"] for t in active)
    days = [(now.date() - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
    return {
        "as_of": timestamp(now), "tickets": tickets,
        "metrics": {
            "active": len(active), "critical": sum(t["priority"] == "Критический" for t in active),
            "risk": sum(t["sla"] == "risk" for t in active),
            "overdue": sum(t["sla"] == "overdue" for t in active),
            "resolved": len(resolved), "met": sum(t["sla"] == "met" for t in resolved),
        },
        "categories": [{"name": k, "count": v} for k, v in sorted(categories.items(), key=lambda pair: (-pair[1], pair[0]))],
        "days": [{"date": day, "arrived": arrivals[day], "resolved": completions[day]} for day in days],
    }
