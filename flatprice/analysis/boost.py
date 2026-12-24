"""Small gradient boosting for regression, numpy only (flatprice.analysis.fair_price).

Least-squares boosting with complete depth-3 trees and histogram splits. Every tree
sees a random share of the rows, every node a random share of the inputs, and the
largest residuals are clipped at a quantile, so one absurd price cannot bend a tree.
The model is the average over a few fixed seeds: the same rows give the same trees.
What a row or an input draws depends on its own name only, so one new listing does not
change the samples of all the others and estimates stay steady from day to day.

A fitted model is a dict of arrays, one row per tree:

    base        mean of y
    feat, thr   (trees, 7) input index and threshold of the inner nodes, in heap
                order (children of node i: 2i+1 and 2i+2); go right if x > thr,
                left otherwise. A missing input (NaN) always goes left.
    leaf        (trees, 8) what each leaf adds to the prediction

Thresholds and leaves are rounded while fitting, so the copy exported to the site
(`pack`, walked by web/estimate.js) gives the same predictions as the one used here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

import numpy as np

N_TREES = 300
LEARNING_RATE = 0.04
DEPTH = 3
ROW_SHARE = 0.6
COL_SHARE = 0.3
MIN_LEAF = 8
LEAF_PENALTY = 3.0
BINS = 32
CLIP_QUANTILE = 0.9
SEEDS = (0, 1)

INNER = 2 ** DEPTH - 1
THR_DIGITS = 5  # latitude / longitude: about 1 m
LEAF_UNIT = 1e-6  # leaves are exported as integers in this unit
NO_SPLIT = 1e9  # threshold nothing exceeds: every row goes left
ONLY_MISSING_LEFT = -1e9  # threshold every known value exceeds


def _bin(X: np.ndarray) -> tuple[np.ndarray, list[np.ndarray]]:
    """Histogram bin of every value (0 = missing) and each column's bin edges: x is in
    a bin <= b exactly when x <= edges[b - 1]."""
    q = np.linspace(0, 1, BINS + 1)[1:-1]
    codes, edges = np.zeros(X.shape, dtype=np.int64), []
    for j, x in enumerate(X.T):
        known = np.isfinite(x)
        e = np.unique(np.round(np.quantile(x[known], q), THR_DIGITS)) if known.any() else np.zeros(1)
        codes[known, j] = 1 + np.searchsorted(e, x[known], "left")
        edges.append(e)
    return codes, edges


def _best_split(codes: np.ndarray, r: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> tuple[int, int] | None:
    """(column, bin) with the largest drop in squared error; None if no split helps."""
    nb, k, n, total = BINS + 2, len(cols), len(rows), r[rows].sum()
    flat = (codes[np.ix_(rows, cols)] + np.arange(k) * nb).ravel()
    n_left = np.bincount(flat, minlength=k * nb).reshape(k, nb).cumsum(axis=1)
    s_left = np.bincount(flat, np.repeat(r[rows], k), k * nb).reshape(k, nb).cumsum(axis=1)
    gain = (s_left ** 2 / (n_left + LEAF_PENALTY) + (total - s_left) ** 2 / (n - n_left + LEAF_PENALTY)
            - total ** 2 / (n + LEAF_PENALTY))
    gain[(n_left < MIN_LEAF) | (n - n_left < MIN_LEAF)] = -np.inf
    i, b = divmod(int(gain.argmax()), nb)
    return (int(cols[i]), b) if gain[i, b] > 1e-9 else None


def stable_hash(*parts: object) -> int:
    """64-bit hash that is the same in every process."""
    return int.from_bytes(hashlib.blake2b(":".join(map(str, parts)).encode(), digest_size=8).digest(), "big")


def _draws(names: Iterable, seed: int, shape: tuple[int, ...]) -> np.ndarray:
    """Uniform numbers of the given shape for every name, the same whatever the other names are."""
    return np.array([np.random.default_rng([seed, stable_hash(n)]).random(shape) for n in names])


def _grow(codes: np.ndarray, edges: list[np.ndarray], r: np.ndarray, sample: np.ndarray,
          col_draws: np.ndarray) -> tuple[np.ndarray, ...]:
    """One tree on residuals `r` of the rows in `sample`; `col_draws` (inputs, inner nodes)
    choose each node's inputs. Returns (feat, thr, leaf means, leaf index of every row)."""
    n, p = codes.shape
    k = max(1, int(COL_SHARE * p))
    feat, thr = np.zeros(INNER, dtype=np.int64), np.full(INNER, NO_SPLIT)
    leaf = np.zeros(INNER + 1)
    in_node = {0: sample}
    at = np.zeros(n, dtype=np.int64)  # node of every row, sampled or not
    for node in range(INNER):
        rows = in_node[node]
        split = None
        if len(rows) >= 2 * MIN_LEAF:
            split = _best_split(codes, r, rows, np.sort(np.argsort(col_draws[:, node])[:k]))
        f, b = split or (0, BINS + 2)
        if split:
            feat[node], thr[node] = f, edges[f][b - 1] if b else ONLY_MISSING_LEFT
        left = codes[:, f] <= b
        in_node[2 * node + 1], in_node[2 * node + 2] = rows[left[rows]], rows[~left[rows]]
        here = at == node
        at[here] = np.where(left[here], 2 * node + 1, 2 * node + 2)
    for i in range(INNER + 1):
        rows = in_node[INNER + i]
        leaf[i] = r[rows].sum() / (len(rows) + LEAF_PENALTY)
    return feat, thr, leaf, at - INNER


def fit(X: np.ndarray, y: np.ndarray, ids: Iterable | None = None, names: Iterable | None = None,
        seeds: tuple[int, ...] = SEEDS) -> dict:
    """Boosted trees for y given X (NaN = missing), averaged over `seeds`.

    `ids` name the rows and `names` the inputs (default: their positions); they decide
    which trees see a row and which nodes an input."""
    ids = range(len(y)) if ids is None else ids
    names = range(X.shape[1]) if names is None else names
    codes, edges = _bin(X)
    base = round(float(y.mean()), 6)
    trees = []
    for seed in seeds:
        seen = _draws(ids, seed, (N_TREES,)) < ROW_SHARE
        col_draws = _draws(names, seed, (N_TREES, INNER))
        r = y - base
        for t in range(N_TREES):
            c = np.quantile(np.abs(r), CLIP_QUANTILE)
            feat, thr, leaf, at = _grow(codes, edges, np.clip(r, -c, c), np.flatnonzero(seen[:, t]), col_draws[:, t])
            r = r - LEARNING_RATE * leaf[at]
            trees.append((feat, thr, np.round(leaf * LEARNING_RATE / len(seeds) / LEAF_UNIT) * LEAF_UNIT))
    feat, thr, leaf = (np.array(a) for a in zip(*trees))
    return {"base": base, "feat": feat, "thr": thr, "leaf": leaf}


def predict(model: dict, X: np.ndarray) -> np.ndarray:
    n_trees = np.arange(len(model["feat"]))
    at = np.zeros((len(X), len(n_trees)), dtype=np.int64)
    rows = np.arange(len(X))[:, None]
    for _ in range(DEPTH):
        # NaN > threshold is False: missing goes left
        at = 2 * at + 1 + (X[rows, model["feat"][n_trees, at]] > model["thr"][n_trees, at])
    return model["base"] + model["leaf"][n_trees, at - INNER].sum(axis=1)


def pack(model: dict, names: list[str]) -> dict:
    """The model as compact JSON: thresholds as positions in a per-input list of the
    distinct ones, leaves as integers. Flat arrays, `INNER` / `INNER + 1` values per tree."""
    edges = [np.unique(model["thr"][model["feat"] == j]) for j in range(len(names))]
    cut = [int(np.searchsorted(edges[j], t)) for j, t in zip(model["feat"].ravel(), model["thr"].ravel())]
    return {"names": list(names), "depth": DEPTH, "base": model["base"], "unit": LEAF_UNIT,
            "edges": [e.tolist() for e in edges], "feat": model["feat"].ravel().tolist(), "cut": cut,
            "leaf": np.round(model["leaf"] / LEAF_UNIT).astype(int).ravel().tolist()}


def unpack(card: dict) -> dict:
    """Inverse of `pack`."""
    inner = 2 ** card["depth"] - 1
    feat = np.array(card["feat"], dtype=np.int64).reshape(-1, inner)
    thr = np.array([card["edges"][f][c] for f, c in zip(card["feat"], card["cut"])], dtype=float).reshape(-1, inner)
    return {"base": card["base"], "feat": feat, "thr": thr,
            "leaf": np.array(card["leaf"], dtype=float).reshape(-1, inner + 1) * card["unit"]}
