"""Обучить прогноз SLA по CSV и сохранить его параметры в JSON."""

import argparse
import csv
import io
import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .forecast import MODEL_PATH, MODEL_VERSION, RiskFeatures


def train(dataset):
    source = dataset.read_bytes()
    reader = csv.DictReader(io.StringIO(source.decode("utf-8")))
    feature_names = RiskFeatures._fields
    if not set((*feature_names, "late")).issubset(reader.fieldnames or ()):
        raise ValueError("CSV должен содержать семь признаков модели и метку late.")
    features = []
    labels = []
    for row in reader:
        features.append(tuple(float(row[name]) for name in feature_names))
        labels.append(int(row["late"]))
    if set(labels) != {0, 1}:
        raise ValueError("В обучающей выборке нужны оба значения метки late: 0 и 1.")

    model = make_pipeline(StandardScaler(), LogisticRegression()).fit(features, labels)
    scaler = model["standardscaler"]
    regression = model["logisticregression"]
    return {
        "version": MODEL_VERSION,
        "features": feature_names,
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coefficients": regression.coef_[0].tolist(),
        "intercept": float(regression.intercept_[0]),
        "training_rows": len(labels),
        "training_sha256": sha256(source).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("data/sla-training.csv"))
    parser.add_argument("--output", type=Path, default=MODEL_PATH)
    args = parser.parse_args()
    try:
        artifact = train(args.dataset)
        serialized = json.dumps(artifact, indent=2, allow_nan=False) + "\n"
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(serialized)
                file.close()
                temporary.chmod(0o644)
                temporary.replace(args.output)
            finally:
                temporary.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError, csv.Error) as error:
        parser.exit(1, f"Модель не сохранена. {error}\n")
    print(f"Параметры по {artifact['training_rows']} наблюдениям сохранены в {args.output}.")
