import argparse
from pathlib import Path
import duckdb
import pandas as pd
import numpy as np
from src.etl.qdc_loader import config, SEED
from src.cleaning.pit_aligner import resolve_effective_date
from src.nowcast.profit_engine import estimate_gm
from src.nowcast.residual_calibrator import calibrate, formal_quarters


def predict(c):
    params = config("backtest")
    codes = list(config("universe")["benchmark"])
    seed = pd.read_csv(SEED)
    rows = []
    frozen = {}
    for period in pd.period_range(params["start"], params["end"], freq="Q"):
        start, end = period.start_time.date(), period.end_time.date()
        as_of = resolve_effective_date(c, end)
        known = formal_quarters(c, as_of, codes)
        if (known.end_date >= pd.Timestamp(end)).any():
            raise ValueError("Already reported")
        for code in codes:
            hist = known[known.ts_code == code].copy()
            base = hist.net_profit_parent.iloc[-1] if len(hist) else np.nan
            annual = seed[(seed.ts_code == code) & (seed.ann_date < as_of.isoformat())]
            ratio = (
                annual.parent_np_cny.iloc[0]
                / (annual.revenue_cny - annual.cost_cny).sum()
            )
            for lag in params["qp_lag_days"]:
                past = frozen.setdefault((code, lag), {})
                gm = estimate_gm(c, code, as_of, start, hist, lag)
                hist["gm"] = hist.end_date.map(past)
                np_hat = calibrate(
                    hist, as_of, end, gm, window=params["window"], cold_ratio=ratio
                )
                past[pd.Timestamp(end)] = gm
                rows.append((code, lag, pd.Timestamp(end), as_of, gm, np_hat, base))
    return pd.DataFrame(
        rows,
        columns=[
            "ts_code",
            "qp_lag_days",
            "end_date",
            "as_of",
            "gm",
            "nowcast_np",
            "baseline",
        ],
    )


def benchmark(c):
    forecasts = predict(c)
    cutoff = c.sql("select max(effective_date) from fin_quarterly_pit").fetchone()[0]
    actual = formal_quarters(c, cutoff, None)
    df = forecasts.merge(
        actual[["ts_code", "end_date", "ann_date", "net_profit_parent"]],
        how="left",
        validate="many_to_one",
    )
    if (
        not np.isfinite(df[["gm", "nowcast_np", "net_profit_parent"]]).all().all()
        or (df.ann_date <= pd.to_datetime(df.as_of)).any()
    ):
        raise ValueError("Missing prediction/label or forecast after announcement")
    results = []
    for (code, lag), g in df.groupby(["ts_code", "qp_lag_days"]):
        a, p, b = g.net_profit_parent, g.nowcast_np, g.baseline
        hit = (np.sign(a - b) == np.sign(p - b))[b.notna()]
        results.append(
            dict(
                ts_code=code,
                qp_lag_days=lag,
                quarters=len(g),
                direction_n=len(hit),
                direction_accuracy=hit.mean(),
                median_mape=((p - a) / a.replace(0, np.nan)).abs().median(),
                rank_corr=p.corr(a, method="spearman"),
            )
        )
    return pd.DataFrame(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", required=True)
    with duckdb.connect(parser.parse_args().db_path, read_only=True) as c:
        summary = benchmark(c)
    output = Path("data/reports/benchmark_3_mvp_summary.csv")
    output.parent.mkdir(exist_ok=True, parents=True)
    summary.to_csv(output, index=False)
    print(summary.to_string(index=False))
    print(output)
