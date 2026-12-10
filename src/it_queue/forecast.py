"""Прогноз нарушения SLA и его проверка на отдельных прогонах симуляции."""

import json
from bisect import bisect_right
from functools import cache
from math import exp, isfinite
from pathlib import Path
from statistics import mean
from typing import NamedTuple

from .analysis import infer, parse_time
from .experiment import RUNS, SCENARIOS, SEED, run_experiment, simulate, workload

STEP_MINUTES = 15
TEST_RUNS = 10
ALERT_THRESHOLD = 0.5
TRAIN_SEEDS = range(SEED, SEED + RUNS)
TEST_SEEDS = range(TRAIN_SEEDS.stop, TRAIN_SEEDS.stop + TEST_RUNS)
MODEL_PATH = Path(__file__).with_name("sla_model.json")
MODEL_VERSION = 1


class TicketState(NamedTuple):
    id: int
    impact: int
    urgency: int
    remaining: float
    elapsed_ratio: float
    score: float
    in_progress: bool


class RiskFeatures(NamedTuple):
    remaining_minutes: float
    elapsed_ratio: float
    impact: int
    urgency: int
    waiting_others: int
    higher_priority_waiting: int
    in_progress: bool


class Observation(NamedTuple):
    ticket_id: int
    snapshot_minute: int
    features: RiskFeatures
    late: bool


class ForecastModel(NamedTuple):
    mean: tuple[float, ...]
    scale: tuple[float, ...]
    coefficients: tuple[float, ...]
    intercept: float

    def probability(self, features):
        logit = self.intercept + sum(
            weight * ((value - center) / scale)
            for value, center, scale, weight in zip(features, self.mean, self.scale, self.coefficients, strict=True)
        )
        if logit >= 0:
            return 1 / (1 + exp(-logit))
        odds = exp(logit)
        return odds / (1 + odds)


@cache
def load_forecast_model():
    try:
        artifact = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
        if artifact["version"] != MODEL_VERSION or tuple(artifact["features"]) != RiskFeatures._fields:
            raise ValueError("Версия модели или порядок признаков не совпадают с кодом.")
        vectors = tuple(tuple(artifact[field]) for field in ("mean", "scale", "coefficients"))
        intercept = artifact["intercept"]
        if any(len(vector) != len(RiskFeatures._fields) for vector in vectors):
            raise ValueError("Размер параметров модели не совпадает с числом признаков.")
        if not all(isfinite(value) for vector in vectors for value in vector) or not isfinite(intercept):
            raise ValueError("Все параметры модели должны быть конечными числами.")
        if any(scale <= 0 for scale in vectors[1]):
            raise ValueError("Масштабы признаков должны быть положительными.")
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise RuntimeError(f"Не удалось загрузить модель из {MODEL_PATH}. {error}") from error
    return ForecastModel(*vectors, intercept)


def queue_features(active):
    waiting = sorted(ticket.score for ticket in active if not ticket.in_progress)
    return {
        ticket.id: RiskFeatures(
            ticket.remaining, ticket.elapsed_ratio, ticket.impact, ticket.urgency,
            len(waiting) - int(not ticket.in_progress),
            len(waiting) - bisect_right(waiting, ticket.score),
            ticket.in_progress,
        )
        for ticket in active if ticket.remaining > 0
    }


def observations(seed, interval):
    schedule = list(simulate(workload(seed, interval), "sugeno"))
    for minute in range(0, schedule[-1][2], STEP_MINUTES):
        active = []
        labels = {}
        for job, begun, finished in schedule:
            if job.arrival <= minute < finished:
                ratio = (minute - job.arrival) / job.sla
                score = infer(job.impact, job.urgency, ratio)["score"]
                active.append(TicketState(job.id, job.impact, job.urgency,
                                          job.deadline - minute, ratio, score, begun <= minute))
                labels[job.id] = finished > job.deadline
        for ticket_id, features in queue_features(active).items():
            yield Observation(ticket_id, minute, features, labels[ticket_id])


def add_forecasts(data, now):
    counts = data["forecast_counts"] = [0, 0, 0, 0]
    active = []
    for ticket in data["tickets"]:
        if ticket["status"] != "resolved":
            remaining = (parse_time(ticket["deadline"]) - now).total_seconds() / 60
            ratio = 1 - remaining / (60 * ticket["sla_hours"])
            active.append(TicketState(ticket["id"], ticket["impact"], ticket["urgency"], remaining,
                                      ratio, ticket["score"], ticket["status"] == "in_progress"))
    features = queue_features(active)
    if not features:
        return data
    model = load_forecast_model()
    for ticket in data["tickets"]:
        if (inputs := features.get(ticket["id"])) is not None:
            probability = model.probability(inputs)
            rounded = round(probability, 4)
            counts[min(3, int(rounded * 4))] += 1
            ticket["sla_forecast"] = {
                "probability": rounded,
                "alert": probability >= ALERT_THRESHOLD,
                "waiting_others": inputs.waiting_others,
                "higher_priority_waiting": inputs.higher_priority_waiting,
            }
    return data


def alert_metrics(runs, method):
    total = late = detected = false_alerts = 0
    lead_times = []
    for rows, probabilities in runs:
        labels = {row.ticket_id: row.late for row in rows}
        first_alerts = {}
        for row, probability in zip(rows, probabilities, strict=True):
            alert = (probability >= ALERT_THRESHOLD if method == "model"
                     else row.features.elapsed_ratio >= 0.75)
            if alert:
                first_alerts.setdefault(row.ticket_id, row.features.remaining_minutes)
        total += len(labels)
        late += sum(labels.values())
        for ticket_id, remaining in first_alerts.items():
            if labels[ticket_id]:
                detected += 1
                lead_times.append(remaining)
            else:
                false_alerts += 1
    return {
        "tickets": total, "late": late, "detected": detected, "false_alerts": false_alerts,
        "mean_lead_minutes": round(mean(lead_times), 1) if lead_times else None,
    }


def forecast_report():
    model = load_forecast_model()
    results = {}
    for name, interval in SCENARIOS.items():
        runs = []
        for seed in TEST_SEEDS:
            rows = list(observations(seed, interval))
            probabilities = [model.probability(row.features) for row in rows]
            runs.append((rows, probabilities))
        results[name] = {method: alert_metrics(runs, method) for method in ("rule", "model")}
    return {
        "train_runs": RUNS, "test_runs": TEST_RUNS, "step_minutes": STEP_MINUTES,
        "threshold": ALERT_THRESHOLD, "results": results,
    }


@cache
def comparison_results():
    return {**run_experiment(), "forecast": forecast_report()}


def main():
    print(json.dumps(comparison_results(), ensure_ascii=False, indent=2))
