"""Numpy gradient boosting (flatprice.analysis.boost)."""

from __future__ import annotations

import json

import numpy as np

from flatprice.analysis import boost


def _data(n=400, seed=0):
    rng = np.random.default_rng(seed)
    X = np.column_stack([rng.uniform(0, 10, n), rng.integers(0, 2, n), rng.normal(size=n)]).astype(float)
    y = np.where(X[:, 0] > 5, 2.0, 1.0) + 0.5 * X[:, 1] * (X[:, 0] > 5) + rng.normal(0, 0.05, n)
    X[::7, 2] = np.nan  # an input that is often unknown
    return X, y


def test_learns_steps_and_interactions():
    X, y = _data()
    new, truth = _data(seed=1)
    r = truth - boost.predict(boost.fit(X, y), new)
    assert 1 - r.var() / truth.var() > 0.9


def test_same_rows_same_trees_and_one_outlier_does_not_bend_them():
    X, y = _data()
    p = boost.predict(boost.fit(X, y), X)
    assert (p == boost.predict(boost.fit(X, y), X)).all()
    y[0] += 100
    assert np.abs(boost.predict(boost.fit(X, y), X)[1:] - p[1:]).max() < 1.0


def test_packed_model_predicts_the_same():
    X, y = _data()
    model = boost.fit(X, y)
    card = json.loads(json.dumps(boost.pack(model, ["a", "b", "c"])))
    assert np.abs(boost.predict(boost.unpack(card), X) - boost.predict(model, X)).max() < 1e-9


def test_missing_input_can_be_told_from_every_known_value():
    X = np.linspace(0, 1, 200)[:, None]
    X[:60] = np.nan
    y = np.where(np.isnan(X[:, 0]), 5.0, 1.0)
    p = boost.predict(boost.fit(X, y), np.array([[np.nan], [0.31], [1.0]]))
    assert np.allclose(p, [5, 1, 1], atol=0.05)


def test_constant_target_and_tiny_sample():
    X = np.arange(10.0)[:, None]
    assert np.allclose(boost.predict(boost.fit(X, np.full(10, 3.0)), X), 3.0)


def test_a_new_row_or_input_leaves_the_other_draws_alone():
    a = boost._draws(["x", "y"], 0, (5,))
    b = boost._draws(["new", "y", "x"], 0, (5,))
    assert (a[0] == b[2]).all() and (a[1] == b[1]).all()
    assert not np.allclose(a[0], boost._draws(["x"], 1, (5,))[0])
    X, y = _data()
    ids = [f"flat{i}" for i in range(len(y))]
    order = np.random.default_rng(1).permutation(len(y))
    shuffled = boost.fit(X[order], y[order], [ids[i] for i in order])
    assert np.allclose(boost.predict(shuffled, X), boost.predict(boost.fit(X, y, ids), X), atol=1e-4)
