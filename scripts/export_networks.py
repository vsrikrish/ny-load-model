"""Write saved networks (the Python package's pickles) as JSON that the Julia version reads.

Usage, from the repository root:
    uv run python scripts/export_networks.py models/baseline_airport.pkl models/resstock_up01.pkl ...

For each <name>.pkl this writes <name>.network.json next to it: the kind of model and its fields (zones, training
years, time zone and holiday calendar for a baseline model; stock, upgrade, zone shares and zone scales for a building
model), the input and output names, the standardization (mean and scale of each input), and for each training seed
the weights and biases of every layer. The hidden layers use ReLU and the output layer is linear, as scikit-learn's
MLPRegressor does with its defaults. Numbers are written with Python's repr, which reads back as the same float, so
the Julia predictions match the Python ones to rounding. Only load pickles you made: unpickling runs code.
"""
import json
import pickle
import sys
from pathlib import Path

import numpy as np
import sklearn


def layers(model) -> list[dict]:
    if model.activation != "relu" or model.out_activation_ != "identity":
        raise ValueError(f"expected ReLU hidden layers and a linear output, got {model.activation} and "
                         f"{model.out_activation_}")
    # coefs_[i] has one row per input of layer i and one column per output
    return [{"weights": w.tolist(), "biases": b.tolist()} for w, b in zip(model.coefs_, model.intercepts_)]


def ensemble(e) -> dict:
    s = e.scaler
    return {"features": list(e.features), "targets": list(e.targets),
            "mean": np.asarray(s.mean_, float).tolist(), "scale": np.asarray(s.scale_, float).tolist(),
            "networks": [{"layers": layers(m), "iterations": int(m.n_iter_)} for m in e.models]}


def export(path: Path) -> Path:
    with open(path, "rb") as f:
        obj = pickle.load(f)
    kind = type(obj).__name__
    if kind == "BaselineModel":
        info = {"kind": "baseline", "zones": list(obj.zones), "train_years": [int(y) for y in obj.train_years],
                "timezone": getattr(obj, "timezone", "America/New_York"), "holidays": getattr(obj, "holidays", "US")}
    elif kind == "SectorModel":
        scale = obj.zone_shares if obj.zone_scale is None else obj.zone_scale
        info = {"kind": "buildings", "stock": obj.stock, "upgrade": int(obj.upgrade),
                "zone_shares": {k: float(v) for k, v in obj.zone_shares.items()},
                "zone_scale": {k: float(v) for k, v in scale.items()}, "info": obj.info}
    else:
        raise ValueError(f"{path}: not a saved BaselineModel or SectorModel ({kind})")
    info["ensemble"] = ensemble(obj.ensemble)
    info["source"] = path.name
    info["sklearn_version"] = sklearn.__version__
    out = path.with_name(path.stem + ".network.json")
    out.write_text(json.dumps(info, default=str) + "\n")
    return out


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(export(Path(p)))
