"""Сравнение дисциплин очереди на синтетическом потоке IT-заявок."""

import json
from random import Random
from typing import NamedTuple

from .analysis import RULE_WEIGHTS, infer

SEED = 42
RUNS = 30
TICKETS_PER_RUN = 40
HIGH_IMPACT = 8
POLICIES = ("fifo", "deadline", "sugeno")
SCENARIOS = {"normal": (18, 68), "peak": (8, 32)}


class Job(NamedTuple):
    id: int
    arrival: int
    impact: int
    urgency: int
    sla: int
    duration: int

    @property
    def deadline(self):
        return self.arrival + self.sla


def workload(seed, interval):
    random = Random(seed)
    arrival = 0
    for job_id in range(TICKETS_PER_RUN):
        if job_id:
            arrival += random.randint(*interval)
        kind = random.randrange(10)
        if kind < 2:
            impact, urgency, sla = (8, 10), (7, 10), (90, 210)
        elif kind < 6:
            impact, urgency, sla = (4, 7), (4, 8), (150, 360)
        else:
            impact, urgency, sla = (1, 3), (1, 6), (210, 600)
        yield Job(job_id, arrival, random.randint(*impact), random.randint(*urgency),
                  random.randint(*sla), random.randint(15, 65))


def simulate(jobs, policy, *, weights=RULE_WEIGHTS):
    """Вернуть заявки с моментами начала и завершения у одного исполнителя."""
    pending = iter(sorted(jobs, key=lambda job: (job.arrival, job.id)))
    next_job = next(pending, None)
    waiting = []
    now = 0

    def order(job):
        if policy == "deadline":
            return job.deadline, job.arrival, job.id
        if policy == "sugeno":
            score = infer(job.impact, job.urgency, (now - job.arrival) / job.sla, weights=weights)["score"]
            return -score, job.deadline, job.id
        return job.arrival, job.id

    while next_job is not None or waiting:
        if not waiting and next_job is not None:
            now = max(now, next_job.arrival)
        while next_job is not None and next_job.arrival <= now:
            waiting.append(next_job)
            next_job = next(pending, None)
        job = min(waiting, key=order)
        waiting.remove(job)
        finished = now + job.duration
        yield job, now, finished
        now = finished


def metrics(completed):
    high = [(job, begun, finished) for job, begun, finished in completed if job.impact >= HIGH_IMPACT]
    return {
        "count": len(completed),
        "high_count": len(high),
        "met": sum(finished <= job.deadline for job, _, finished in completed),
        "high_met": sum(finished <= job.deadline for job, _, finished in high),
        "wait": round(sum(begun - job.arrival for job, begun, _ in completed) / len(completed), 1),
        "high_wait": round(sum(begun - job.arrival for job, begun, _ in high) / len(high), 1),
    }


def run_experiment():
    scenarios = {}
    for name, interval in SCENARIOS.items():
        flows = [list(workload(seed, interval)) for seed in range(SEED, SEED + RUNS)]
        scenarios[name] = {
            "interval": interval,
            "results": {
                policy: metrics([record for flow in flows for record in simulate(flow, policy)])
                for policy in POLICIES
            },
        }
    return {"seed": SEED, "runs": RUNS, "per_run": TICKETS_PER_RUN,
            "high_impact": HIGH_IMPACT, "scenarios": scenarios}


if __name__ == "__main__":
    print(json.dumps(run_experiment(), ensure_ascii=False, indent=2))
