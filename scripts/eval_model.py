"""Cross-validated comparison of fair-price model variants.

    uv run python scripts/eval_model.py [--offer rent|buy|both] [--seeds 5] [--config config.yaml]

The listings go through the pipeline's own preparation (active filter,
cross-portal dedupe, cleaning, municipality / area), so the numbers describe
the rows the shipped model actually sees.

All numbers are 5-fold out-of-fold (duplicate listings kept in one fold) and
measured on the same rows for every variant: regular listings (no lease
takeovers / short-term stays / encumbered sales) with m2 for the full model,
and regular listings without m2 for the no-m2 fallback model.

  rmse_log  root mean squared error of log(price) - log(fair), mean over seeds
  ±sd       its spread over the CV seeds (fold-split noise)
  MAE       mean |fair / price - 1|, in %
  R2        1 - SSE/SST on log price
  Δ vs ship paired bootstrap of the rmse difference to the shipped spec on the
            same rows (squared errors averaged over seeds first): mean and
            95% interval. An interval that contains 0 is no evidence either way.

OLD = the pre-2026-11 method (OLS, old feature set, area dummies with a tiny
ridge, trained on every listing incl. takeovers), run through the same CV.
"""

from __future__ import annotations

import argparse
from dataclasses import replace

import numpy as np

from flatprice.analysis.fair_price import (CV_SEED, OLD_SPEC, RIDGE_LAMBDA, ModelSpec, estimate_class, masks,
                                           prepare)
from flatprice.config import load_config
from flatprice.offers import profile
from flatprice.store import Store

SHIPPED = "SHIPPED (comps blend, inv CV-MSE)"
N_BOOT = 2000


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


def run_variant(df, spec: ModelSpec, seed: int = CV_SEED, offer_type: str = "rent") -> dict:
    """{"high": res, "low": res} of estimate_class, plus each class's eval rows and log prices."""
    d, ctx, groups, folds = prepare(df, seed=seed)
    scam = profile(offer_type).scam_max_price
    m = masks(d, spec)  # the same row roles as fit_fair_price
    y = np.log(d["price"].to_numpy(float))
    ev_hi = m.has_m2 & m.scored
    ev_lo = ~m.has_m2 & m.has_rooms & m.scored  # the rows the fallback serves
    hi = estimate_class(d, ctx, groups, folds, spec, True, m.has_m2 & m.train, m.has_m2, ev_hi, scam_max_price=scam)
    lo = estimate_class(d, ctx, groups, folds, spec, False, m.has_rooms & m.train, ~m.has_m2 & m.has_rooms,
                        ev_lo, tau2_override=hi["tau2"], scam_max_price=scam)
    hi["eval"], lo["eval"] = ev_hi, ev_lo
    return {"high": hi, "low": lo, "y": y}


def sq_errors(r: dict, cls: str) -> np.ndarray:
    """Squared log errors of a class's final estimate on its eval rows (NaN where none)."""
    ev = r[cls]["eval"]
    return (r["y"][ev] - r[cls]["final"][ev]) ** 2


def summarize(runs: list[dict], cls: str) -> dict:
    """Mean / sd over seeds of the CV metrics, and the seed-averaged squared errors per row."""
    ms = [r[cls]["cv"]["final"] for r in runs]
    if not ms or not ms[0].get("n"):
        return {"n": 0}
    rm = np.array([m["rmse_log"] for m in ms])
    return {"n": ms[0]["n"], "rmse": rm.mean(), "sd": rm.std(ddof=1) if len(rm) > 1 else 0.0,
            "mae": np.mean([m["mae_pct"] for m in ms]), "r2": np.mean([m["r2"] for m in ms]),
            "sq": np.nanmean(np.vstack([sq_errors(r, cls) for r in runs]), axis=0)}


def paired_delta(sq: np.ndarray, sq_ref: np.ndarray, rng: np.random.Generator) -> tuple[float, float, float]:
    """rmse(sq) - rmse(sq_ref) and its 95% paired-bootstrap interval."""
    ok = np.isfinite(sq) & np.isfinite(sq_ref)
    a, b = sq[ok], sq_ref[ok]
    idx = rng.integers(0, len(a), size=(N_BOOT, len(a)))
    boot = np.sqrt(a[idx].mean(axis=1)) - np.sqrt(b[idx].mean(axis=1))
    return float(np.sqrt(a.mean()) - np.sqrt(b.mean())), float(np.quantile(boot, .025)), float(np.quantile(boot, .975))


def fmt(s: dict, ref: dict | None, rng) -> str:
    if not s.get("n"):
        return f"{'–':>16} {'–':>7} {'–':>6} {'–':>4} {'':>24}"
    head = f"{s['rmse']:.4f} ±{s['sd']:.4f} {s['mae']:6.2f}% {s['r2']:6.3f} {s['n']:4d}"
    if ref is None or s is ref:
        return head + f" {'(reference)':>24}"
    d, lo, hi = paired_delta(s["sq"], ref["sq"], rng)
    star = "*" if hi < 0 or lo > 0 else " "
    return head + f" {d:+.4f} [{lo:+.4f},{hi:+.4f}]{star}"


def variants() -> list[tuple[str, ModelSpec, bool]]:
    """(name, spec, trained with the delisted history too)."""
    base = ModelSpec(features="old", robust=False, area_lambda=RIDGE_LAMBDA, exclude_kinds=True, comps=False)
    new = replace(base, features="new")
    out: list[tuple[str, ModelSpec]] = [
        (SHIPPED, ModelSpec()),
        ("SHIPPED, active listings only", ModelSpec()),
        ("OLD (OLS, old features, all kinds)", OLD_SPEC),
        ("OLS, old features, regular only", base),
        ("OLS + new features", new),
        ("  + Huber robust", replace(new, robust=True)),
    ]
    for lam in (1.0, 30.0):
        out.append((f"OLS + new feat. + area shrink {lam:g}", replace(new, area_lambda=lam)))
    out += [
        ("comps blend, inv error variance", ModelSpec(blend="grubbs")),
        ("SHIPPED but Huber robust", ModelSpec(robust=True)),
        ("comps on hedonic residuals", ModelSpec(comps_on="residual")),
        ("comps on residuals, inv error variance", ModelSpec(comps_on="residual", blend="grubbs")),
    ]
    assert ModelSpec().blend == "cv" and not ModelSpec().robust
    no_history = {"SHIPPED, active listings only", "OLD (OLS, old features, all kinds)"}
    return [(name, spec, name not in no_history) for name, spec in out]


def report(df, offer_type: str, seeds: list[int]) -> None:
    rng = np.random.default_rng(0)
    hist = df["_train_only"].to_numpy(bool) if "_train_only" in df else np.zeros(len(df), bool)
    active = df[~hist].reset_index(drop=True)
    print(f"\n=== {offer_type}: {len(active)} active listings + {int(hist.sum())} delisted (training only),"
          f" CV seeds {seeds} ===")
    cols = f"{'rmse_log':>6} {'±sd':>7} {'MAE':>7} {'R2':>6} {'n':>4} {'Δ vs ship [95%]':>24}"
    print(f"{'variant':36s} | {'full model (m2)':^{len(cols)}} | {'fallback (no m2)':^{len(cols)}}")
    print(f"{'':36s} | {cols} | {cols}")
    print("-" * (36 + 2 * len(cols) + 6))
    runs_by: dict[str, list[dict]] = {}
    ref: dict = {}
    for name, spec, history in variants():
        runs = [run_variant(df if history else active, spec, s, offer_type) for s in seeds]
        runs_by[name] = runs
        sm = {c: summarize(runs, c) for c in ("high", "low")}
        if name == SHIPPED:
            ref = sm
        print(f"{name:36s} | {fmt(sm['high'], ref.get('high'), rng)} | {fmt(sm['low'], ref.get('low'), rng)}")
    print("* = the 95% interval excludes 0")

    print(f"\nComparables diagnostics (shipped spec, seed {seeds[0]}, rows where comps exist):")
    r = runs_by[SHIPPED][0]
    for cls in ("high", "low"):
        cv = r[cls]["cv"]
        f = lambda m: (f"{m['rmse_log']:.4f}" if m and m.get("n") else "–")  # noqa: E731
        print(f"  {cls:4s} n={cv['comps'].get('n', 0):4d}  hedonic {f(cv.get('hedonic_on_comps_rows'))}"
              f"  comps {f(cv.get('comps'))}  blend {f(cv.get('blend'))}")
        g = r[cls].get("grubbs")
        if g:
            print(f"       this class alone: tau={np.sqrt(g['tau2']):.3f}  hedonic err sd={np.sqrt(g['var_h']):.3f}"
                  f"  comps err sd={np.sqrt(g['var_c']):.3f}  w_hedonic={r[cls].get('blend_weight_hedonic') or 0:.3f}")
        if r[cls]["tau2"]:
            print(f"       listing-level sd used: tau={np.sqrt(r[cls]['tau2']):.3f}"
                  + (" (borrowed from the m2 class)" if cls == "low" else ""))
        print(f"       fair_sigma_log by method: { {k: round(v, 4) for k, v in r[cls]['sigma'].items() if v} }")

    print("\nLargest out-of-fold misses (shipped spec, seed-averaged):")
    for cls in ("high", "low"):
        sq = summarize(runs_by[SHIPPED], cls).get("sq")
        if sq is None:
            continue
        d, _, _, _ = prepare(df, seed=seeds[0])  # same row order as run_variant
        rows = d[r[cls]["eval"]].reset_index(drop=True)
        pred = np.exp(r[cls]["final"][r[cls]["eval"]])
        for i in np.argsort(-np.nan_to_num(sq, nan=-1))[:5]:
            row = rows.iloc[i]
            print(f"  {cls:4s} {np.sqrt(sq[i]):.2f}  price {row['price']:>10,.0f}  fair {pred[i]:>10,.0f}"
                  f"  rooms {row['rooms']}  m2 {row['living_space_m2']}  {str(row.get('portal'))[:9]:9s}"
                  f"  {str(row.get('title'))[:60]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offer", choices=["rent", "buy", "both"], default="both")
    ap.add_argument("--seeds", type=int, default=5, help="CV fold splits to average over")
    args = ap.parse_args()
    seeds = [CV_SEED + i for i in range(args.seeds)]
    for offer in (["rent", "buy"] if args.offer == "both" else [args.offer]):
        df, _ = load_frame(args.config, offer)
        report(df, offer, seeds)


if __name__ == "__main__":
    main()
