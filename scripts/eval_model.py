"""Cross-validated comparison of fair-price model variants.

    uv run python scripts/eval_model.py [--offer rent|buy|both] [--seeds 2] [--first-seed N]
                                        [--folds flat|project] [--config config.yaml]

Rentals and sales are independent, so they can run side by side:

    for o in rent buy; do uv run python scripts/eval_model.py --offer $o > eval_$o.txt & done; wait

The listings go through the pipeline's own preparation (active filter,
cross-portal dedupe, cleaning, municipality / area), so the numbers describe
the rows the shipped model actually sees.

Main table: 5-fold out-of-fold errors, measured on the same rows for every variant:
regular published listings, with m2 for the full model and without for the no-m2 one.

Every estimate is the average over fair_price.CV_SPLITS fold splits, as shipped; another
"seed" is another set of splits.

  rmse_log   root mean squared error of log(price) - log(fair), mean over seeds
  ±sd        its spread over the CV seeds (fold-split noise)
  MAE        mean |fair / price - 1|, in %
  R2         1 - SSE/SST on log price
  Δ vs prev  difference in rmse to the previous model / to the shipped one on the same
  Δ vs new   rows (squared errors averaged over seeds first), with a 95% interval from
             resampling whole flats. An interval that contains 0 is no evidence either way.

--folds project keeps everything that may be one project in one fold (same flat, title of
18+ characters, numbered street or map point) and resamples projects: how well the model
prices a building it has not seen.

As of a date: the models learn from the ads first seen before the date and price the ones
first seen later (other ads of a known flat left out). This is the closest to daily use.

Coverage: how often the asking price is inside the 50% / 80% range, overall and (80%) by
fifth of the fair price. "margin" uses each rental's own error (fair_price.fit_margin,
fitted here without the listing's fold and per class), "one error" the class's rmse. As of
a date, both are built from the earlier ads only.

Grubbs: the method-comparison split of the CV error, printed as a diagnostic only. It
assumes the linear model and the comparables err independently; they do not (both miss
the same condition, view and building), so its "error sd" is too small.

PREVIOUS = the model shipped until 2026-12: straight-line size and rooms, no word flags,
barely penalised dummies, blended with the comparables by inverse CV MSE.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from typing import Callable

import numpy as np
import pandas as pd

from flatprice.analysis import boost
from flatprice.analysis import fair_price as fp
from flatprice.analysis.estimate import Z50, Z80
from flatprice.config import load_config
from flatprice.offers import profile
from flatprice.store import Store

PREVIOUS, SHIPPED = "PREVIOUS (linear + comparables)", "NEW, as shipped"
N_BOOT = 2000
ASOF_QUANTILES = (0.6, 0.8)  # share of the ads that lies before the cut-off dates


def load_frame(config_path: str, offer_type: str):
    """The active listings plus, marked _train_only, the recent delisted ones (as the pipeline)."""
    from flatprice.analysis.pipeline import _of_type, _prepare, with_history
    from flatprice.config import scoring_for

    cfg = load_config(config_path)
    store = Store(cfg.db_path)
    try:
        frame = store.load_frame(offer_type)
    finally:
        store.close()
    rows = _of_type(frame, offer_type)
    df, _, _ = _prepare(rows, True, offer_type)
    return with_history(df, rows, offer_type, scoring_for(cfg, offer_type).history_days), cfg


def project_groups(df: pd.DataFrame, groups: np.ndarray) -> np.ndarray:
    """Flat groups joined when they share a long title, a numbered street or an exact point
    (points count only where `loc_approx` tells them from a town's default pin)."""
    title = df["title"].fillna("").astype(str).str.lower().str.replace(r"\W", "", regex=True)
    street = df["street"].fillna("").astype(str).str.lower().str.replace(r"\W", "", regex=True)
    point = df["latitude"].round(4).astype(str) + "," + df["longitude"].round(4).astype(str)
    exact = ~df["loc_approx"].fillna(False).astype(bool) if "loc_approx" in df.columns else pd.Series(False, df.index)
    keys = [title.where(title.str.len() >= 18), street.where(street.str.contains(r"[a-z]{4}.*\d")), point.where(exact)]
    out = pd.Series(groups)
    while True:  # the smallest label spreads through every shared key
        before = out
        for k in keys:
            out = out.groupby(k.reset_index(drop=True)).transform("min").fillna(out).astype(int)
            out = out.groupby(groups).transform("min")
        if out.equals(before):
            return out.to_numpy()


@dataclass
class Task:
    """One model class to fit and score: what every variant gets."""

    df: pd.DataFrame
    ctx: fp._Ctx
    groups: np.ndarray
    folds: np.ndarray  # (splits, rows)
    with_m2: bool
    train: np.ndarray
    predict: np.ndarray
    scored: np.ndarray  # rows whose out-of-fold error counts
    offer: str

    @property
    def y(self) -> np.ndarray:
        return np.log(self.df["price"].to_numpy(float))

    def mse(self, pred: np.ndarray, rows: np.ndarray | None = None) -> float:
        rows = self.scored if rows is None else rows
        return float(np.mean((self.y - pred)[rows] ** 2))

    def comps(self, base: np.ndarray, slope: float, misses: bool = False) -> np.ndarray:
        """Comparables-only log estimate; with `misses`, base + the neighbours' median miss."""
        prof = profile(self.offer)
        pool = self.train & ~fp.too_good(self.df, np.exp(base), prof.scam_max_price, prof.is_buy)
        out = np.full(len(self.df), np.nan)
        for i, c in fp.comparables(self.df, pool, self.predict, self.with_m2, slope, self.groups).items():
            if c["logs"] is not None:
                out[i] = base[i] + np.median((self.y - base)[c["rows"]]) if misses else np.median(c["logs"])
        return out


Variant = Callable[[Task], np.ndarray]


def _oof(t: Task, X: np.ndarray, fit: Callable, predict: Callable) -> np.ndarray:
    """Out-of-fold for training rows (averaged over the splits), full fit for the others."""
    pred = np.where(t.train, 0.0, np.nan)
    new = t.predict & ~t.train
    if new.any():
        pred[new] = predict(fit(X[t.train], t.y[t.train]), X[new])
    for split in t.folds:
        for f in np.unique(split[t.train]):
            test, rest = t.train & (split == f), t.train & (split != f)
            pred[test] += predict(fit(X[rest], t.y[rest]), X[test]) / len(t.folds)
    return pred


def previous(t: Task) -> np.ndarray:
    """The model shipped until 2026-12."""
    d, ctx = fp.prepare(t.df.drop(columns="loc_approx", errors="ignore"))[:2]  # it took every point at face value
    t = replace(t, df=d, ctx=ctx)
    size = {"log_m2": np.log(d["living_space_m2"]), "rooms": fp._rooms(d, ctx)} if t.with_m2 else {"rooms": d["rooms"]}
    words = {w[2:] for w in fp.WORD_FLAGS}
    dummies = {n: v for n, v in fp._dummies(d, ctx).items() if n not in words}
    bucket = d["year_built"].map(fp.year_bucket)
    cols = {"intercept": np.ones(len(d)), **size,
            "center": d["_dist_center_km"].fillna(ctx.dist_fill).clip(*fp.DIST_CLIP),
            "lake": np.log1p(d["_dist_lake_km"].fillna(ctx.lake_fill).clip(*fp.LAKE_CLIP)),
            **dummies, **{b: (bucket == b).astype(float) for b in fp.YEAR_BUCKETS}}
    X = np.column_stack([np.asarray(v, dtype=float) for v in cols.values()])
    pen = np.array([0.0 if n == "intercept" else 10.0 if n.startswith("area_") else 1e-3 for n in cols])
    fit = lambda A, y: fp._ridge(A, y, pen)  # noqa: E731
    h = _oof(t, X, fit, lambda beta, A: A @ beta)
    return blended(t, h, t.comps(h, fit(X[t.train], t.y[t.train])[1]))


def blended(t: Task, h: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Inverse-CV-MSE average of model and comparables where that lowers the CV error, else the model."""
    both = t.scored & np.isfinite(h) & np.isfinite(c)
    wh, wc = 1 / t.mse(h, both), 1 / t.mse(c, both)
    mix = np.where(np.isfinite(c), (wh * h + wc * c) / (wh + wc), h)
    return mix if t.mse(mix, both) < t.mse(h, both) else h


def spec_variant(**changes) -> Variant:
    """The shipped model with some ModelSpec fields changed."""
    return lambda t: _estimates(t, **changes)["final"]


def _estimates(t: Task, **changes) -> dict:
    spec = replace(fp.spec_for(t.offer), **changes)
    return fp.class_estimates(t.df, t.ctx, t.train, t.predict, t.with_m2, spec, t.folds)


def trees_only(t: Task) -> np.ndarray:
    X, _ = fp._boost_inputs(t.df, t.ctx, fp.spec_for(t.offer))
    return _oof(t, X, boost.fit, boost.predict)


def with_comps(t: Task) -> np.ndarray:
    e = _estimates(t)
    return blended(t, e["final"], t.comps(e["final"], e["size_slope"]))


def with_misses(t: Task) -> np.ndarray:
    e = _estimates(t)
    c = t.comps(e["final"], e["size_slope"], misses=True)
    return np.where(np.isfinite(c), 0.8 * e["final"] + 0.2 * c, e["final"])


def active_only(t: Task) -> np.ndarray:
    return _estimates(replace(t, train=t.train & ~fp._flag(t.df, "_train_only")))["final"]


def variants(offer: str, with_m2: bool) -> dict[str, Variant]:
    spec = fp.spec_for(offer)
    out: dict[str, Variant] = {PREVIOUS: previous, SHIPPED: spec_variant()}
    if with_m2:
        other = 0.0 if spec.boost_weight else 0.5
        out["NEW, linear model only" if spec.boost_weight else "NEW averaged with trees"] = spec_variant(boost_weight=other)
        out["trees only"] = trees_only
        out["NEW without size interactions"] = spec_variant(interactions=False)
    else:
        out["NEW, Huber weights switched"] = spec_variant(robust_no_m2=not spec.robust_no_m2)
    out["NEW without luxury / lake / pool words"] = spec_variant(words=False)
    out["NEW blended with comparables"] = with_comps
    out["NEW + 0.2 x comparables' misses"] = with_misses
    out["NEW, active listings only"] = active_only
    return out


def tasks(df: pd.DataFrame, offer: str, seed: int, folds: str) -> tuple[dict[str, Task], np.ndarray]:
    """{"with m2": Task, "without m2": Task} and the groups to resample."""
    d, ctx, groups, fold = fp.prepare(df, seed=seed)
    units = project_groups(d, groups) if folds == "project" else groups
    if folds == "project":
        fold = np.stack([fp.cv_folds(units, seed=seed + s) for s in range(fp.CV_SPLITS)])
    m = fp.masks(d)
    make = lambda hi, rows, scored: Task(d, ctx, groups, fold, hi, rows & m.train, rows, scored & m.scored, offer)  # noqa: E731
    return {"with m2": make(True, m.has_m2, m.has_m2),
            "without m2": make(False, m.has_rooms, m.has_rooms & ~m.has_m2)}, units


def paired_delta(sq: np.ndarray, ref: np.ndarray, units: np.ndarray) -> tuple[float, float, float]:
    """rmse(sq) - rmse(ref) and its 95% interval, resampling whole units (flats or projects)."""
    _, u = np.unique(units, return_inverse=True)
    n = u.max() + 1
    a, b, size = np.bincount(u, sq, n), np.bincount(u, ref, n), np.bincount(u, minlength=n)
    pick = np.random.default_rng(0).integers(0, n, size=(N_BOOT, n))
    total = size[pick].sum(axis=1)
    diff = np.sqrt(a[pick].sum(axis=1) / total) - np.sqrt(b[pick].sum(axis=1) / total)
    return float(np.sqrt(sq.mean()) - np.sqrt(ref.mean())), *(float(q) for q in np.quantile(diff, [.025, .975]))


def fmt_delta(sq: np.ndarray, ref: np.ndarray, units: np.ndarray) -> str:
    if sq is ref:
        return f"{'(reference)':>26}"
    d, lo, hi = paired_delta(sq, ref, units)
    return f"{d:+.4f} [{lo:+.4f},{hi:+.4f}]{'*' if hi < 0 or lo > 0 else ' '}"


def coverage(r: np.ndarray, sd) -> str:
    """Share of log deviations inside the central 50% / 80% range for standard deviation `sd` (number or per row)."""
    return " ".join(f"{np.mean(np.abs(r) <= z * sd):.2f}" for z in (Z50, Z80))


def margins(t: Task, pred: np.ndarray, sd: float, learn: np.ndarray, rows: np.ndarray, folds=None) -> np.ndarray:
    """Error per listing of `rows` from the squared errors of the rows in `learn`; with `folds`,
    those outside the listing's own fold."""
    unstated = ~t.df["f_utilities"].to_numpy(bool)
    out = np.full(len(t.df), sd)
    for f in np.unique(folds[rows]) if folds is not None else [None]:
        fit, use = (learn, rows) if f is None else (learn & (folds != f), rows & (folds == f))
        m = fp.fit_margin(pred[fit], unstated[fit], ((t.y - pred)[fit] / sd) ** 2)
        out[use] = sd * fp.margin(m, pred[use], unstated[use])
    return out[rows]


def coverage_report(t: Task, pred: np.ndarray) -> None:
    rows = t.scored
    r, sd = (t.y - pred)[rows], float(np.sqrt(t.mse(pred)))
    fifth = np.searchsorted(np.quantile(pred[rows], [.2, .4, .6, .8]), pred[rows])
    options = {"one error": np.full(len(r), sd)}
    if fp.spec_for(t.offer).row_margin:
        options["margin"] = margins(t, pred, sd, rows, rows, t.folds[0])
    for name, s in options.items():
        by = " ".join(f"{np.mean((np.abs(r) <= Z80 * s)[fifth == k]):.2f}" for k in range(5))
        print(f"coverage 50% / 80%, {name:9s}: {coverage(r, s)}   80% by fifth of the fair price: {by}")


def grubbs(y: np.ndarray, h: np.ndarray, c: np.ndarray) -> dict:
    """Split of two methods' CV errors into a shared part (tau) and their own error sd."""
    mse_h, mse_c = np.mean((y - h) ** 2), np.mean((y - c) ** 2)
    tau2 = (mse_h + mse_c - np.mean((h - c) ** 2)) / 2
    own = lambda v: float(np.sqrt(max(v - tau2, 0)))  # noqa: E731
    return {"tau": float(np.sqrt(max(tau2, 0))), "model": own(mse_h), "comparables": own(mse_c),
            "corr": float(np.corrcoef(y - h, y - c)[0, 1])}


def report(df: pd.DataFrame, offer: str, seeds: list[int], folds: str) -> None:
    hist = fp._flag(df, "_train_only")
    print(f"\n=== {offer}: {(~hist).sum()} active listings + {hist.sum()} delisted (training only), CV seeds {seeds},"
          f" folds by {folds} ===")
    by_seed = [tasks(df, offer, s, folds) for s in seeds]
    units = by_seed[0][1]
    mse_m2 = None
    for cls, with_m2 in (("with m2", True), ("without m2", False)):
        runs = [t[cls] for t, _ in by_seed]
        rows = runs[0].scored
        if rows.sum() < 20:
            print(f"\n{cls}: only {rows.sum()} rows, skipped")
            continue
        y, u = runs[0].y[rows], units[rows]
        pred = {name: np.array([v(t)[rows] for t in runs]) for name, v in variants(offer, with_m2).items()}
        sq = {name: ((y - p) ** 2).mean(axis=0) for name, p in pred.items()}
        print(f"\n{cls} (n={rows.sum()}, {len(np.unique(u))} {folds}s)\n{'variant':40s} {'rmse_log':>8} {'±sd':>7} {'MAE':>6}"
              f" {'R2':>6} {'Δ vs prev [95%]':>25} {'Δ vs new [95%]':>26}")
        for name, p in pred.items():
            rm = np.sqrt(((y - p) ** 2).mean(axis=1))
            r2 = 1 - sq[name].mean() / y.var()
            print(f"{name:40s} {rm.mean():8.4f} ±{rm.std(ddof=1) if len(rm) > 1 else 0:.4f}"
                  f" {np.mean(np.abs(np.exp(p - y) - 1)) * 100:5.1f}% {r2:6.3f}"
                  f" {fmt_delta(sq[name], sq[PREVIOUS], u)} {fmt_delta(sq[name], sq[SHIPPED], u)}")
        t = runs[0]
        e = _estimates(t)
        coverage_report(t, e["final"])
        c = t.comps(e["final"], e["size_slope"])
        ok = rows & np.isfinite(c)
        g = grubbs(t.y[ok], e["final"][ok], c[ok])
        mse = t.mse(e["final"])
        mse_m2 = mse_m2 or mse  # the m2 class comes first
        sigma, tau2 = fp.error_split(mse, mse_m2)
        print(f"published (margin 1): fair_sigma_log {sigma:.3f}, tau {np.sqrt(tau2):.3f} (DEAL_SHARE {fp.DEAL_SHARE});  Grubbs"
              f" diagnostic: tau {g['tau']:.3f}, error sd model {g['model']:.3f} / comparables {g['comparables']:.3f},"
              f" correlation of their errors {g['corr']:.2f}")
        as_of(t, cls)
        misses(t, pred[SHIPPED], rows)
    print("\n* = the 95% interval excludes 0")


def as_of(t: Task, cls: str) -> None:
    """Learn from the ads first seen before a date, price the later ones."""
    seen = pd.to_datetime(t.df["first_seen"], utc=True, errors="coerce", format="mixed")
    for q in ASOF_QUANTILES:
        cut = seen[t.train].quantile(q).ceil("D")
        old = t.train & (seen < cut).to_numpy()
        new = t.scored & (seen >= cut).to_numpy() & ~np.isin(t.groups, t.groups[old])
        if old.sum() < 200 or new.sum() < 20 or (old & t.scored).sum() < 20:
            print(f"as of {cut:%d %b}: too few rows ({old.sum()} before, {new.sum()} after)")
            continue
        past = replace(t, train=old, predict=old | new, scored=old & t.scored)
        p, n = previous(past), spec_variant()(past)
        sd = np.sqrt(past.mse(n))
        r = (t.y - n)[new]
        if fp.spec_for(t.offer).row_margin:
            sd = margins(past, n, sd, past.scored, new)
        sq_p, sq_n = (t.y - p)[new] ** 2, r ** 2
        print(f"as of {cut:%d %b}: {old.sum()} ads before, {new.sum()} scored after: previous {np.sqrt(sq_p.mean()):.4f},"
              f" new {np.sqrt(sq_n.mean()):.4f}  {fmt_delta(sq_n, sq_p, t.groups[new])}  50/80% coverage"
              f" {coverage(r, sd)}  mean ln(price/fair) {r.mean():+.3f}")


def misses(t: Task, pred: np.ndarray, rows: np.ndarray) -> None:
    """The five largest misses of the shipped model."""
    d = t.df[rows].reset_index(drop=True)
    fair = np.exp(pred.mean(axis=0))
    dev = np.log(d["price"].to_numpy(float) / fair)
    for i in np.argsort(-np.abs(dev))[:5]:
        row = d.iloc[i]
        print(f"  {dev[i]:+.2f}  price {row['price']:>10,.0f}  fair {fair[i]:>10,.0f}  rooms {row['rooms']}"
              f"  m2 {row['living_space_m2']}  {str(row.get('portal'))[:9]:9s} {str(row.get('title'))[:60]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offer", choices=["rent", "buy", "both"], default="both")
    ap.add_argument("--seeds", type=int, default=2, help="sets of CV fold splits to average the errors over")
    ap.add_argument("--first-seed", type=int, default=fp.CV_SEED, help="the first set of splits starts at this seed")
    ap.add_argument("--folds", choices=["flat", "project"], default="flat")
    args = ap.parse_args()
    for offer in (["rent", "buy"] if args.offer == "both" else [args.offer]):
        df, _ = load_frame(args.config, offer)
        report(df, offer, [args.first_seed + i * fp.CV_SPLITS for i in range(args.seeds)], args.folds)


if __name__ == "__main__":
    main()
