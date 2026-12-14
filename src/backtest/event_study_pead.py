"""Entry: first post-quarter SSE session close. Exit: fifth open session
strictly after first unpriced preannouncement/formal release (next available
close on suspension). CAR sums daily stock minus equal-weight SW1 returns.
Each leg has unit notional. Charge 30bp per fill, 120bp per long-short pair.
"""

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from src.backtest.cross_sectional import (
    Market,
    panels,
    buckets,
    command,
    report,
    performance,
)
from src.nowcast.implied_sue import factors
from src.nowcast.residual_calibrator import formal_quarters


def event_exit(sessions, announcement):
    i = sessions.searchsorted(pd.Timestamp(announcement), side="right") + 4
    return sessions[i] if i < len(sessions) else pd.NaT


def outcomes(market, t, df, announcements, actual):
    results = []
    for code in df.index:
        if code not in announcements:
            continue
        exit_day = event_exit(market.sessions, announcements[code])
        if pd.isna(exit_day):
            continue
        valid = market.px[code].loc[exit_day:].first_valid_index()
        if valid is None:
            continue
        px = market.marks[code].loc[t:valid]
        industry = market.industry["有色金属"].reindex(px.index[1:])
        if industry.isna().any():
            continue
        car = (px.pct_change().iloc[1:] - industry).sum()
        results.append(
            (
                code,
                car,
                px.iloc[-1] / px.iloc[0] - 1,
                actual.get(code, np.nan),
                len(px) - 1,
            )
        )
    return pd.DataFrame(
        results, columns=["ts_code", "car", "ret", "actual", "holding"]
    ).set_index("ts_code")


def run(c):
    market = Market(c)
    releases = c.sql("""select ts_code,end_date,ann_date from fin_quarterly_pit
        where report_type in ('PREANN','FORMAL')""").df()
    actual = formal_quarters(c, market.sessions[-1].date(), None)
    rows = []
    for t, end, _, data in panels(c, market, quarter_only=True):
        df = factors(data[data.sw_l1 == "有色金属"]).dropna(
            subset=["implied_sue", "unpriced_nowcast_gap"]
        )
        if len(df) < 5:
            continue
        # Rank before matching realized outcomes. No future announcement required to enter.
        first = (
            releases[(releases.end_date == end) & (releases.ann_date >= t)]
            .groupby("ts_code")
            .ann_date.min()
        )
        truth = actual[actual.end_date == end].set_index("ts_code").net_profit_parent
        obs = outcomes(market, t, df, first, truth)
        for name in ("implied_sue", "unpriced_nowcast_gap"):
            ranked = df.assign(bucket=buckets(df[name])).join(obs)
            observed = ranked.dropna(subset=["car"])
            by = observed.groupby("bucket")[["car", "ret"]].mean()
            if not {1, 5}.issubset(by.index):
                continue
            scored = observed.dropna(subset=["actual"])
            hit = np.sign(scored[name]) == np.sign(
                scored.actual - scored.consensus_q_np
            )
            long = observed[observed.bucket == 5]
            short = observed[observed.bucket == 1]
            rows.append(
                dict(
                    factor=name,
                    entry=t.date(),
                    sample="IS" if t < pd.Timestamp(market.cfg["split"]) else "OOS",
                    eligible=len(df),
                    n=len(obs),
                    unresolved=len(df) - len(obs),
                    labeled=len(hit),
                    hits=int(hit.sum()),
                    hit_rate=hit.mean(),
                    long_car=by.car[5],
                    short_car=by.car[1],
                    ls_car=by.car[5] - by.car[1],
                    gross_ls=by.ret[5] - by.ret[1],
                    net_ls=by.ret[5] - by.ret[1] - 0.012,
                    net_car=by.car[5] - by.car[1] - 0.012,
                    win_rate=((long.car > 0).sum() + (short.car < 0).sum())
                    / (len(long) + len(short)),
                    mean_sessions=observed.holding.mean(),
                )
            )
    records = pd.DataFrame(rows)
    summary = []
    for (factor, sample), g in records.groupby(["factor", "sample"]):
        summary.append(
            dict(
                factor=factor,
                sample=sample,
                periods=len(g),
                eligible=g.eligible.sum(),
                n=g.n.sum(),
                unresolved=g.unresolved.sum(),
                labeled=g.labeled.sum(),
                hit_rate=g.hits.sum() / g.labeled.sum(),
                win_rate=g.win_rate.mean(),
                ls_win_rate=(g.net_car > 0).mean(),
                mean_sessions=g.mean_sessions.mean(),
                long_car=g.long_car.mean(),
                short_car=g.short_car.mean(),
                ls_car=g.ls_car.mean(),
                gross_ls=g.gross_ls.mean(),
                net_ls=g.net_ls.mean(),
                net_car=g.net_car.mean(),
                annual_excess=g.ls_car.mean() * 4,
                **performance(g.net_car, 4),
            )
        )
    return pd.DataFrame(summary)


if __name__ == "__main__":
    with command() as c, threadpool_limits(limits=1):
        report(run(c), "event_study")
