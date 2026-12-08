"""The neural networks: scikit-learn multilayer perceptrons, averaged over training seeds.

Each network is acorn-julia's: MLPRegressor with two hidden layers of 100 units, early stopping, at most 5,000
iterations, inputs standardized. Networks trained from different random seeds differ (on the 2016 test of the
baseline, NYCA error ranged 1.93-2.01% across three seeds), so predictions are the mean over seeds.
"""
import json
import pickle
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

HIDDEN = (100, 100)
MAX_ITER = 5000
SEEDS = (0, 1, 2)


@dataclass
class Ensemble:
    features: list[str]
    targets: list[str]
    scaler: StandardScaler = None
    models: list = field(default_factory=list)

    def fit(self, X: pd.DataFrame, y: pd.DataFrame, seeds=SEEDS, hidden=HIDDEN, max_iter=MAX_ITER, verbose=True):
        Xa = X[self.features].to_numpy(float)
        ya = y[self.targets].to_numpy(float)
        if ya.shape[1] == 1:
            ya = ya.ravel()
        self.scaler = StandardScaler().fit(Xa)
        Xs = self.scaler.transform(Xa)
        self.models = []
        for s in seeds:
            m = MLPRegressor(hidden_layer_sizes=hidden, early_stopping=True, max_iter=max_iter, random_state=s)
            m.fit(Xs, ya)
            if verbose:
                print(f"  seed {s}: {m.n_iter_} iterations, validation score {m.best_validation_score_:.4f}",
                      flush=True)
            self.models.append(m)
        return self

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        if not self.models:
            raise RuntimeError("the ensemble has not been fitted")
        Xs = self.scaler.transform(X[self.features].to_numpy(float))
        p = np.mean([np.asarray(m.predict(Xs)).reshape(len(X), -1) for m in self.models], axis=0)
        return pd.DataFrame(p, index=X.index, columns=self.targets)


def save(obj, path, info: dict):
    """Pickle `obj` to `path` and write `info` (plus versions and date) to the same name with .json."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump(obj, f)
    meta = dict(info, sklearn_version=sklearn.__version__, numpy_version=np.__version__,
                pandas_version=pd.__version__, saved=date.today().isoformat())
    path.with_suffix(".json").write_text(json.dumps(meta, indent=2, default=str) + "\n")


def load(path):
    """Unpickle a saved model. Only load files you made: unpickling runs code."""
    path = Path(path)
    meta_path = path.with_suffix(".json")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if meta.get("sklearn_version") != sklearn.__version__:
            print(f"warning: {path} was saved with scikit-learn {meta.get('sklearn_version')}, "
                  f"this is {sklearn.__version__}")
    with open(path, "rb") as f:
        return pickle.load(f)
