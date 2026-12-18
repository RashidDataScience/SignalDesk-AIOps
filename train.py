"""Rebuild the bundled database, model and evaluation from the original input ZIP."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.tree import DecisionTreeClassifier

from engine import CLASSES, FEATURES, FORMAT_VERSION, KEYS

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "data" / "aiops_dataset.zip"
DEST = ROOT / "artifacts" / "signaldesk.sqlite3"
VALID_START = pd.Timestamp("2026-09-05", tz="UTC")
TEST_START = pd.Timestamp("2026-09-06", tz="UTC")
GAP = pd.Timedelta(minutes=30)
DEPTHS = (5, 7, 9, 11)
MIN_LEAF = 25
SEED = 42


def load_clean():
    with zipfile.ZipFile(SOURCE) as archive, archive.open("aiops_enterprise_dataset.csv") as source:
        raw = pd.read_csv(source, dtype=str, keep_default_na=False)
    raw_count, column_count = raw.shape
    frame = raw.drop_duplicates().copy()
    duplicates = raw_count - len(frame)
    del raw
    if frame.record_id.duplicated().any() or frame.record_id.str.strip().eq("").any():
        raise ValueError("Conflicting or empty record identifiers in the source.")
    frame["timestamp"] = pd.to_datetime(frame.timestamp, errors="coerce", format="ISO8601", utc=True)
    bad_time = int(frame.timestamp.isna().sum())
    needed = ["record_id", "timestamp", "server_id", "service", "incident_type", *KEYS]
    frame = frame.loc[frame.timestamp.notna(), needed].copy()
    frame = frame.sort_values(["timestamp", "record_id"]).reset_index(drop=True)
    frame["service"] = frame.service.str.strip().str.lower().replace(
        ["", "nan", "n/a", "unknown", "not_recorded", "--"], "unrecorded")
    frame["incident_type"] = frame.incident_type.str.strip().str.lower()
    if set(frame.incident_type) != set(CLASSES):
        raise ValueError("Unexpected incident labels. Check the source data dictionary.")
    missing = {}
    for spec in FEATURES:
        key = spec["key"]
        values = pd.to_numeric(frame[key], errors="coerce")
        valid = np.isfinite(values) & values.ge(0) & values.le(spec.get("max", np.finfo("float32").max))
        if spec.get("integer"):
            valid &= values.mod(1).eq(0)
        frame[key] = values.where(valid)
        missing[key] = int(frame[key].isna().sum())
    quality = {"raw": raw_count, "columns": column_count, "duplicates": duplicates,
               "invalid_time": bad_time, "missing_by_feature": missing}
    return frame, quality


def fit_tree(depth, x, y):
    tree = DecisionTreeClassifier(max_depth=depth, min_samples_leaf=MIN_LEAF, random_state=SEED)
    return tree.fit(x, y)


def metrics(actual, predicted):
    ids = list(range(len(CLASSES)))
    p, r, f, support = precision_recall_fscore_support(actual, predicted, labels=ids, zero_division=0)
    return {
        "accuracy": float(accuracy_score(actual, predicted)), "macro_f1": float(f.mean()),
        "classes": {key: {"precision": float(p[i]), "recall": float(r[i]),
                          "f1": float(f[i]), "support": int(support[i])}
                    for i, key in enumerate(CLASSES)},
        "matrix": confusion_matrix(actual, predicted, labels=ids).tolist(),
    }


def export_tree(tree, medians):
    raw, nodes = tree.tree_, []
    for i, feature in enumerate(raw.feature):
        if raw.children_left[i] == raw.children_right[i]:
            weights = raw.value[i, 0]
            winner = int(np.argmax(weights))
            support = int(raw.n_node_samples[i])
            matching = int(round(weights[winner] / weights.sum() * support))
            nodes.append({"class_id": int(tree.classes_[winner]), "support": support, "matching": matching})
        else:
            nodes.append({"feature": int(feature), "threshold": float(raw.threshold[i]),
                          "left": int(raw.children_left[i]), "right": int(raw.children_right[i])})
    return {"nodes": nodes, "medians": medians.to_dict()}


def experiment(frame):
    x = frame[KEYS]
    y = frame.incident_type.map({c: i for i, c in enumerate(CLASSES)})
    times = frame.timestamp
    fit = times < VALID_START - GAP
    valid = (times >= VALID_START) & (times < TEST_START - GAP)
    train = times < TEST_START - GAP
    test = times >= TEST_START
    inner_medians = x.loc[fit].median()
    x_fit, x_valid = x.loc[fit].fillna(inner_medians), x.loc[valid].fillna(inner_medians)
    trials = []
    for depth in DEPTHS:
        candidate = fit_tree(depth, x_fit, y[fit])
        score = f1_score(y[valid], candidate.predict(x_valid), labels=range(len(CLASSES)),
                         average="macro", zero_division=0)
        trials.append({"depth": depth, "macro_f1": float(score)})
    best = max(trials, key=lambda row: row["macro_f1"])["depth"]  # depths are in ascending order
    medians = x.loc[train].median()
    if medians.isna().any():
        raise ValueError("A training feature has no usable values.")
    tree = fit_tree(best, x.loc[train].fillna(medians), y[train])
    model = export_tree(tree, medians)
    prediction = tree.predict(x.loc[test].fillna(medians))
    majority = int(y[train].mode().iloc[0])
    result = metrics(y[test], prediction)
    baseline = metrics(y[test], np.full(int(test.sum()), majority))
    frame["partition"] = np.select([train, test], ["train", "test"], default="gap")
    summary = {
        "tree": result, "baseline": {"label": CLASSES[majority], "accuracy": baseline["accuracy"],
                                    "macro_f1": baseline["macro_f1"]},
        "trials": trials, "depth": best, "leaves": int(tree.get_n_leaves()), "min_leaf": MIN_LEAF,
        "train": int(train.sum()), "test": int(test.sum()), "gap": int((~(train | test)).sum()),
        "selection_fit": int(fit.sum()), "selection_validation": int(valid.sum()),
        "train_end_exclusive": (TEST_START-GAP).isoformat(), "test_start": TEST_START.isoformat(),
        "correct": int((prediction == y[test]).sum()),
    }
    return model, summary


def build_overview(frame, quality):
    def counts(part):
        classes = part.incident_type.value_counts().to_dict()
        return {"total": len(part), "servers": int(part.server_id.nunique()),
                "counts": {key: int(classes.get(key, 0)) for key in CLASSES}}

    days = {day: counts(part) for day, part in frame.groupby(frame.timestamp.dt.strftime("%Y-%m-%d"))}
    hourly = (frame.assign(incident=frame.incident_type.ne("normal"))
              .groupby(frame.timestamp.dt.floor("h")).incident.agg(["sum", "size"]))
    hours = [{"time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "incidents": int(row["sum"]),
              "total": int(row["size"])} for t, row in hourly.iterrows()]
    complete_test = frame.loc[frame.partition.eq("test")].dropna(subset=KEYS)
    examples = complete_test.drop_duplicates("incident_type").set_index("incident_type").record_id.to_dict()
    if set(examples) != set(CLASSES):
        raise ValueError("A class has no complete test example.")
    return {"overall": counts(frame), "days": days, "hours": hours, "quality": quality,
            "start": frame.timestamp.min().isoformat(), "end": frame.timestamp.max().isoformat(),
            "servers": sorted(frame.server_id.unique().tolist()), "examples": examples}


def write_database(frame, assets):
    DEST.parent.mkdir(exist_ok=True)
    handle, name = tempfile.mkstemp(dir=DEST.parent, suffix=".tmp")
    os.close(handle)
    try:
        with closing(sqlite3.connect(name)) as db:
            telemetry_sql = ", ".join(f"{key} REAL" for key in KEYS)
            db.execute(f"""CREATE TABLE observations (
                record_id TEXT NOT NULL UNIQUE, timestamp TEXT NOT NULL, server_id TEXT NOT NULL,
                service TEXT NOT NULL, incident_type TEXT NOT NULL, partition TEXT NOT NULL,
                {telemetry_sql})""")
            columns = ["record_id", "timestamp", "server_id", "service", "incident_type", "partition", *KEYS]
            records = frame[columns].copy()
            records["timestamp"] = records.timestamp.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            records.to_sql("observations", db, if_exists="append", index=False, chunksize=2000)
            for col in ["timestamp", "server_id", "incident_type", "partition"]:
                db.execute(f"CREATE INDEX idx_{col} ON observations ({col})")
            db.execute("CREATE TABLE assets (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.executemany("INSERT INTO assets VALUES (?,?)",
                           ((key, json.dumps(value, allow_nan=False)) for key, value in assets.items()))
            db.execute(f"PRAGMA user_version = {FORMAT_VERSION}")
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite integrity check failed.")
        os.replace(name, DEST)
    finally:
        Path(name).unlink(missing_ok=True)


def main():
    print("Cleaning the supplied CSV...", flush=True)
    frame, quality = load_clean()
    print("Selecting a tree depth on earlier dates, then evaluating on the final dates...", flush=True)
    model, evaluation = experiment(frame)
    overview = build_overview(frame, quality)
    write_database(frame, {"model": model, "overview": overview, "evaluation": evaluation})
    score = evaluation["tree"]
    print(f"Saved {DEST.name} with {len(frame):,} observations.")
    print(f"Held-out macro F1 {score['macro_f1']:.4f}   accuracy {score['accuracy']:.4f}")


if __name__ == "__main__":
    main()
