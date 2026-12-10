"""Воспроизвести выборки прогноза SLA и результаты сравнения очередей."""

import argparse
import csv
import json
from pathlib import Path

from .experiment import SCENARIOS
from .forecast import TEST_SEEDS, TRAIN_SEEDS, RiskFeatures, comparison_results, observations

CSV_COLUMNS = ("scenario", "seed", "ticket_id", "snapshot_minute", *RiskFeatures._fields, "late")


def write_dataset(path, seeds):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(CSV_COLUMNS)
        for scenario, interval in SCENARIOS.items():
            for seed in seeds:
                for row in observations(seed, interval):
                    writer.writerow((scenario, seed, row.ticket_id, row.snapshot_minute,
                                     *row.features[:-1], int(row.features.in_progress), int(row.late)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("data"))
    directory = parser.parse_args().directory
    directory.mkdir(parents=True, exist_ok=True)
    write_dataset(directory / "sla-training.csv", TRAIN_SEEDS)
    write_dataset(directory / "sla-test.csv", TEST_SEEDS)
    report = json.dumps(comparison_results(), ensure_ascii=False, indent=2)
    (directory / "comparison-results.json").write_text(report + "\n", encoding="utf-8")
