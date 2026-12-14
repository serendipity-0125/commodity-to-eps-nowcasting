"""Prior month-end signals executed at the first open session's CLOSE.
Monthly and quarter-window holdings both run close to close. Returns use
one unit long and one short. Suspended positions marked at last observed close.
"""

import argparse
import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor
from threadpoolctl import threadpool_limits
from src.etl.qdc_loader import BASE, SEED, config
from src.etl.profile_builder import profile_frame
from src.cleaning.domain_hygiene import HygieneConfig
from src.nowcast.implied_sue import factors, anchors, residual
from src.nowcast.profit_engine import panel_gm
from src.nowcast.residual_calibrator import formal_quarters
from src.nowcast.midas_baseline import MidasRidgeBaseline


def options():
    return config("backtest")["phase3"]


def command():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", required=True)
    return duckdb.connect(parser.parse_args().db_path, read_only=True)


def report(frame, name):
    path = BASE / f"data/reports/phase3_{name}.csv"
    path.parent.mkdir(exist_ok=True, parents=True)
    if frame.empty:
        raise ValueError(f"No observations for {name}")
    frame.to_csv(path, index=False)
    print(path.name, len(frame), "rows")
    print(
        frame[(frame.bps == 30) & (frame.coverage == "native")]
        .round(4)
        .to_string(index=False)
        if "bps" in frame
        else frame.round(4).to_string(index=False)
    )


def market_panel(c):
    # Only execution checks consume T's observed return and trading status.
    return c.sql("""
    with p as (
      select m.*,close*adj_factor px,row_number() over(partition by ts_code order by trade_date) rn
      from mkt_daily m join trade_calendar using(trade_date) where is_open
    ), r as (
      select *,px/lag(px) over w-1 as daily,lag(px) over w/lag(px,21) over w-1 as ret20,
        lag(trade_date,21) over w start20,
        lag(float_mv ignore nulls) over w as float_mv_cny,
        lag(is_st or is_suspended) over w prior_blocked,
        avg(coalesce(amount,0)) over(partition by ts_code order by trade_date rows between 20 preceding and 1 preceding) as adv
      from p window w as (partition by ts_code order by trade_date)
    )
    select trade_date,ts_code,sw_l1,sw_l2,px,daily,ret20,start20,adv,float_mv_cny as float_mv,
    not (is_st or is_suspended or prior_blocked) and amount>0 and
      abs(daily)<case when ends_with(ts_code,'.BJ') then .295 when left(ts_code,2) in ('30','68') then .195 else .095 end as executable
    from r where trade_date>='2021-01-01' order by trade_date,ts_code""").df()


class Market:
    def __init__(self, c):
        frame = market_panel(c)
        self.sessions = pd.DatetimeIndex(
            c.sql("""select trade_date from trade_calendar where is_open
            and trade_date between date '2021-01-01' and (select max(trade_date) from mkt_daily) order by 1""")
            .df()
            .trade_date
        )
        self.px = frame.pivot(
            index="trade_date", columns="ts_code", values="px"
        ).reindex(self.sessions)
        self.marks = self.px.ffill()
        self.industry = (
            frame.groupby(["trade_date", "sw_l1"])
            .daily.mean()
            .unstack()
            .reindex(self.sessions)
        )
        self.days = frame.set_index("trade_date").sort_index()
        self.codes = self.px.columns.tolist()
        self.cfg = options()
        self.industries = config("universe")["cyclicals"]

    def universe(self, t):
        d = self.days.loc[[t]].set_index("ts_code")
        first = self.sessions[self.sessions.get_loc(t) - 21]
        d = d[d.sw_l1.isin(self.industries) & (d.start20 == first)].copy()
        d["excess20"] = d.ret20 - d.groupby("sw_l1").ret20.transform("mean")
        return d[
            d.executable.fillna(False)
            & (d.adv >= self.cfg["min_amount"])
            & (d.float_mv > 0)
            & d.excess20.notna()
        ]


class Rolling:
    """Cache only fits with identical vintage, actuals and frozen GM history."""

    def __init__(self):
        self.past = {}
        self.fits = {}

    def predict(self, gm, h, end, freeze):
        actual = h[
            [
                "ts_code",
                "end_date",
                "net_profit_parent",
                "total_operate_income",
                "operate_cost",
            ]
        ].copy()
        actual["gm"] = [
            self.past.get((s, d), np.nan)
            for s, d in zip(actual.ts_code, actual.end_date)
        ]
        actual["reported"] = actual.total_operate_income - actual.operate_cost
        actual["ratio"] = actual.net_profit_parent / actual.reported.replace(0, np.nan)
        fallback = actual.groupby("ts_code").tail(8).groupby("ts_code").ratio.median()
        train = (
            actual.dropna(subset=["net_profit_parent", "gm"]).groupby("ts_code").tail(8)
        )
        out = gm * fallback.reindex(gm.index)
        for s, b in train.groupby("ts_code"):
            if s not in gm:
                continue
            x = b.gm.to_numpy()
            y = b.net_profit_parent.to_numpy()
            key = (s, x.tobytes(), y.tobytes())
            if key not in self.fits:
                if len(x) < 4:
                    ok = x != 0
                    if not ok.any():
                        continue
                    intercept, slope = 0, np.median(y[ok] / x[ok])
                elif x.std() == 0 or y.std() == 0:
                    intercept, slope = np.median(y), 0
                else:
                    m = HuberRegressor(max_iter=1000).fit(
                        ((x - x.mean()) / x.std())[:, None], (y - y.mean()) / y.std()
                    )
                    slope = m.coef_[0] * y.std() / x.std()
                    intercept = y.mean() + m.intercept_ * y.std() - slope * x.mean()
                self.fits[key] = (intercept, slope)
            a, beta = self.fits[key]
            out.at[s] = a + beta * gm.at[s]
        if freeze:
            self.past.update({(s, end): value for s, value in gm.items()})
        return out


def prepare_profiles(c, prices, exclude):
    p = (
        c.table("company_profile_pit").df()
        if exclude
        else profile_frame(
            c,
            config("universe")["root"],
            BASE / "config/product_rules.yaml",
            SEED,
            False,
        )
    )
    references = {
        d: prices.loc[(prices.index.year == d.year) & (prices.index <= d)].mean()
        for d in p.end_date.unique()
    }
    p["reference"] = [references[d][k] for d, k in zip(p.end_date, p.product_code)]
    return p


def panels(c, market, all_models=False, quarter_only=False):
    cfg = market.cfg
    prices = (
        c.sql("from commodity_daily")
        .df()
        .pivot(index="trade_date", columns="commodity_code", values="close_price")
        .sort_index()
    )
    clean = prepare_profiles(c, prices, True)
    variants = {"M2": (clean, HygieneConfig(), Rolling())}
    if all_models:
        variants["M0"] = (
            prepare_profiles(c, prices, False),
            HygieneConfig(
                enable_smelter_split=False,
                enable_hedge_drag=False,
                enable_byproduct=False,
                enable_event_mask=False,
            ),
            Rolling(),
        )
        variants["M1"] = (
            clean,
            HygieneConfig(
                enable_hedge_drag=False, enable_byproduct=False, enable_event_mask=False
            ),
            Rolling(),
        )
        midas = MidasRidgeBaseline(
            prices.ffill(), market.sessions, cfg["split"], cfg["alphas"]
        )
    for month in pd.period_range("2022-04", cfg["end"], freq="M"):
        t = market.sessions[market.sessions.searchsorted(month.start_time)]
        freeze = t.month in (1, 4, 7, 10)
        if not freeze and (quarter_only or str(month) < cfg["start"]):
            continue
        period = (month - 1).asfreq("Q")
        end = period.end_time.normalize()
        h = formal_quarters(c, t.date(), market.codes)
        h = h[h.end_date < end]
        data = market.universe(t)
        for name, (profiles, hygiene, model) in variants.items():
            gm = panel_gm(profiles, prices, h, t, period, hygiene)
            data[name] = model.predict(gm, h, end, freeze)
        if all_models:
            data["midas_nowcast_np"] = midas.predict(h, t, end, freeze)
        if str(month) < cfg["start"]:
            continue
        a = anchors(c, t.date(), data.index.tolist(), end.date(), 90, h).set_index(
            "ts_code"
        )
        data = data.join(a)
        data["nowcast_np"] = data.M2
        yield t, end, freeze, data


def neutral(score, frame):
    median = score.median()
    mad = (score - median).abs().median()
    winsor = score.clip(median - 3 * mad, median + 3 * mad)
    x = pd.get_dummies(frame.sw_l2, dtype=float, drop_first=True)
    x["log_mv"] = np.log(frame.float_mv)
    r = residual(winsor, x)
    return r / r.std() if r.std() > 1e-12 else r * np.nan


def buckets(score):
    return pd.qcut(score.rank(method="first"), 5, labels=False) + 1


def performance(returns, freq):
    nav = np.cumprod(np.r_[1.0, 1 + np.array(returns)])
    return dict(
        annual_return=np.mean(returns) * freq,
        sharpe=np.mean(returns) / np.std(returns, ddof=1) * np.sqrt(freq)
        if len(returns) > 1 and np.std(returns) > 0
        else np.nan,
        max_drawdown=np.min(nav / np.maximum.accumulate(nav) - 1),
    )


def summarize(records, cfg):
    result = []
    for (coverage, track, model, sample), g in pd.DataFrame(records).groupby(
        ["coverage", "frequency", "model", "sample"]
    ):
        freq = 12 if track == "monthly" else 4
        groups = g[["Q1", "Q2", "Q3", "Q4", "Q5"]].mean() * freq
        prev = pd.Series(dtype=float)
        turn = []
        for w, drift in zip(g.weights, g.drift):
            turn.append(w.sub(prev, fill_value=0).abs().sum())
            prev = drift
        turn[-1] += prev.abs().sum()
        for cost in cfg["costs"]:
            net = g.Q5 - g.Q1 - np.array(turn) * cost / 10000
            result.append(
                dict(
                    coverage=coverage,
                    frequency=track,
                    model=model,
                    first_entry=g.entry.min(),
                    last_entry=g.entry.max(),
                    sample=sample,
                    bps=cost,
                    periods=len(g),
                    observations=g.n.sum(),
                    **groups.to_dict(),
                    monotonicity=groups.rank().corr(
                        pd.Series(np.arange(5), index=groups.index)
                    ),
                    rank_ic=g.ic.mean(),
                    icir=g.ic.mean() / g.ic.std() * np.sqrt(freq)
                    if g.ic.std() > 0
                    else np.nan,
                    gross_ls=groups.Q5 - groups.Q1,
                    annual_turnover=np.mean(turn) * freq,
                    **performance(net, freq),
                )
            )
    return pd.DataFrame(result)


def run(c, ablation=False):
    market = Market(c)
    cfg = market.cfg
    rows = []
    for t, end, freeze, data in panels(c, market, all_models=ablation):
        df = factors(data)
        models = {
            "M2_HedgeAndByproduct": df.implied_sue,
            "M3_Full_UnpricedGap": df.unpriced_nowcast_gap,
        }
        if ablation:
            for label in ["M0_Baseline", "M1_SmelterSplit"]:
                models[label] = factors(
                    data.assign(nowcast_np=data[label[:2]])
                ).implied_sue
            models["M4_MIDAS_Ridge"] = df.midas_implied_sue
        else:
            models = {
                "implied_sue": df.implied_sue,
                "nowcast_qoq": df.nowcast_qoq,
                "unpriced_nowcast_gap": df.unpriced_nowcast_gap,
            }
        universes = {"native": models}
        if ablation:
            common = pd.DataFrame(models).dropna()
            matched = factors(data.loc[common.index])
            common["M3_Full_UnpricedGap"] = matched.unpriced_nowcast_gap
            universes["matched"] = common
        for coverage, scores in universes.items():
            for name, score in scores.items():
                score = score.dropna()
                if len(score) < 10:
                    continue
                z = neutral(score, df.loc[score.index]).dropna()
                if len(z) < 10:
                    continue
                group = buckets(z)
                w = (group == 5).astype(float) / (group == 5).sum() - (
                    group == 1
                ).astype(float) / (group == 1).sum()
                for months in [1, 3] if freeze else [1]:
                    boundary = (t.to_period("M") + months).start_time
                    i = market.sessions.searchsorted(boundary)
                    if (
                        i >= len(market.sessions)
                        or boundary > (pd.Period(cfg["end"], "M") + 1).start_time
                    ):
                        continue
                    # Liquidate on the final IS close: no July OOS prices in IS returns.
                    if boundary == pd.Timestamp(cfg["split"]):
                        i -= 1
                    exit_date = market.sessions[i]
                    ret = (
                        market.marks.loc[exit_date, z.index] / market.px.loc[t, z.index]
                        - 1
                    )
                    gross = ret.groupby(group).mean()
                    drift = w * (1 + ret) / (1 + gross[5] - gross[1])
                    rows.append(
                        dict(
                            coverage=coverage,
                            entry=t.date(),
                            frequency="monthly" if months == 1 else "quarterly",
                            model=name,
                            sample="IS" if t < pd.Timestamp(cfg["split"]) else "OOS",
                            n=len(z),
                            ic=z.rank().corr(ret.rank()),
                            weights=w,
                            drift=drift,
                            **{f"Q{k}": gross[k] for k in range(1, 6)},
                        )
                    )
    return summarize(rows, cfg)


if __name__ == "__main__":
    with command() as c, threadpool_limits(limits=1):
        report(run(c), "cross_sectional")
