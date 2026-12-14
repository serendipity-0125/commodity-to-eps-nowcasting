import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor
from src.cleaning.pit_aligner import get_pit_single_quarter_financials


def formal_quarters(conn, as_of, codes):
    q = get_pit_single_quarter_financials(conn, as_of, codes)
    return q[
        (q.report_type == "FORMAL")
        & ((q.end_date.dt.quarter == 1) | (q.prior_report_type == "FORMAL"))
    ].copy()


def calibrate(
    history, as_of, target_end, gm, deducted=False, window=8, cold_ratio=np.nan
):
    """One issuer, one QP scenario. GM inputs are frozen at each original cutoff."""
    column = "net_profit_deducted" if deducted else "net_profit_parent"
    h = history[
        (history.effective_date <= pd.Timestamp(as_of))
        & (history.end_date < pd.Timestamp(target_end))
    ]
    h = h.sort_values(["end_date", "effective_date"]).drop_duplicates(
        "end_date", keep="last"
    )
    h = h[["gm", column]].replace([np.inf, -np.inf], np.nan).dropna().tail(window)
    x = h.gm.to_numpy(dtype=float)
    y = h[column].to_numpy(dtype=float)
    if len(x) < 4:
        ok = x != 0
        return float(gm * (np.median(y[ok] / x[ok]) if ok.any() else cold_ratio))
    # Center and scale both axes for billion-yuan observations.
    sx, sy = x.std(), y.std()
    if sx == 0 or sy == 0:
        return float(np.median(y))
    model = HuberRegressor(max_iter=1000).fit(
        ((x - x.mean()) / sx)[:, None], (y - y.mean()) / sy
    )
    return float(y.mean() + sy * model.predict([[(gm - x.mean()) / sx]])[0])
