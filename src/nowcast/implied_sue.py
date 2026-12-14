"""PIT anchors and cross-sectional surprise signals. All money in CNY."""

import numpy as np
import pandas as pd
from src.cleaning.pit_aligner import get_pit_consensus
from src.nowcast.residual_calibrator import formal_quarters


def derive_implied_quarter_consensus(
    conn, as_of_date, ts_codes, target_end_date, window_days=90
) -> pd.DataFrame:
    return anchors(
        conn,
        as_of_date,
        ts_codes,
        target_end_date,
        window_days,
        formal_quarters(conn, as_of_date, ts_codes),
    )


def anchors(c, asof, codes, end, days, history):
    period = pd.Period(end, "Q")
    prev = (period - 1).end_time.date()
    fy = (
        get_pit_consensus(c, asof, codes, f"{period.year}Q4", days)
        .set_index("ts_code")
        .reindex(codes)
    )
    reports = (
        c.execute(
            """select ts_code,end_date,report_type,
        coalesce((forecast_low+forecast_high)/2,net_profit_parent) as np
        from fin_quarterly_pit where effective_date<=? and ts_code in (select unnest(?))
        and ((end_date=? and report_type='FORMAL') or (end_date=? and report_type in ('EXPRESS','PREANN')))
        and coalesce((forecast_low+forecast_high)/2,net_profit_parent) is not null
        qualify row_number() over(partition by ts_code,end_date order by (report_type='EXPRESS') desc,ann_date desc)=1
        """,
            [asof, codes, prev, end],
        )
        .df()
        .set_index("ts_code")
    )
    prior = reports[reports.report_type == "FORMAL"].np.reindex(codes)
    if period.quarter == 1:
        prior[:] = np.nan
    divisor = np.where(prior.notna(), 5 - period.quarter, 4)
    projected = (fy.consensus_np - prior.fillna(0)) / divisor
    # Target preannouncements and express statements are YTD, not single-quarter.
    known = reports[reports.report_type != "FORMAL"].np.reindex(codes)
    if period.quarter > 1:
        known = known - prior
    recent = history[
        (history.end_date < pd.Timestamp(end)) & history.net_profit_parent.notna()
    ].sort_values("end_date")
    groups = recent.groupby("ts_code")
    median = groups.tail(4).groupby("ts_code").net_profit_parent.median()
    fy["last_formal_single_q_np"] = groups.net_profit_parent.last()
    fy["consensus_q_np"] = known.fillna(projected).fillna(median)
    fy["consensus_source"] = np.select(
        [known.notna(), projected.notna()],
        ["PREANN_EXPRESS", "ANALYST_FY"],
        default="HIST_MEDIAN",
    )
    fy["consensus_std_scaled"] = (
        (fy.consensus_std / divisor).where(known.isna(), 0).fillna(0)
    )
    return fy.reset_index()


def residual(y, x):
    frame = pd.concat([y, x], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    a = np.column_stack([np.ones(len(frame)), frame.iloc[:, 1:].to_numpy(float)])
    b = frame.iloc[:, 0].to_numpy(float)
    return pd.Series(
        b - a @ np.linalg.lstsq(a, b, rcond=None)[0], index=frame.index
    ).reindex(y.index)


def factors(frame):
    df = frame.copy()
    mv = df.float_mv.where(df.float_mv > 0)
    scale = np.maximum(0.01 * mv, df.consensus_std_scaled.fillna(0))
    df["implied_sue"] = (df.nowcast_np - df.consensus_q_np) / scale
    df["nowcast_qoq"] = (df.nowcast_np - df.last_formal_single_q_np) / mv
    df["unpriced_nowcast_gap"] = residual(df.implied_sue, df.excess20)
    if "midas_nowcast_np" in df:
        df["midas_implied_sue"] = (df.midas_nowcast_np - df.consensus_q_np) / scale
    return df
