import csv
from pathlib import Path

import yaml


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["_out"] = Path(cfg.get("output_dir", "reports"))
    cfg["_data"] = Path(cfg.get("data_dir", "data"))
    cfg["_out"].mkdir(parents=True, exist_ok=True)
    cfg["_data"].mkdir(parents=True, exist_ok=True)
    return cfg


def write_csv(path, rows, fields=None):
    rows = list(rows)
    if not rows and not fields:
        Path(path).write_text("", encoding="utf-8")
        return path
    fields = fields or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path
