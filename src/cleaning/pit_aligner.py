from datetime import date, timedelta
import pandas as pd


def resolve_effective_date(conn, ann_date: date) -> date:
    d = conn.execute(
        "select min(trade_date) from trade_calendar where trade_date>? and is_open",
        [ann_date],
    ).fetchone()[0]
    if d is None:
        raise ValueError(f"No open session after {ann_date}")
    return d


def get_pit_financials(
    conn, as_of_date: date, ts_codes: list[str] | None = None
) -> pd.DataFrame:
    return conn.execute(
        """
    select * from fin_quarterly_pit where effective_date<=? and (? or ts_code in (select unnest(?)))
    qualify row_number() over(partition by ts_code,end_date order by
      case report_type when 'FORMAL' then 3 when 'EXPRESS' then 2 else 1 end desc,
      ann_date desc)=1 order by ts_code,end_date""",
        [as_of_date, ts_codes is None, ts_codes or []],
    ).df()


def get_pit_single_quarter_financials(
    conn, as_of_date: date, ts_codes: list[str] | None = None
) -> pd.DataFrame:
    df = get_pit_financials(conn, as_of_date, ts_codes)
    fields = df.columns[5:]
    prior = df.groupby("ts_code").shift()
    q = df.end_date.dt.to_period("Q")
    valid = prior.end_date.dt.to_period("Q") == q - 1
    mask = q.dt.quarter != 1
    df.loc[mask, fields] = (df[fields] - prior[fields]).where(valid, axis=0).loc[mask]
    # A late prior filing or amendment also delays availability of the difference.
    both = mask & valid
    df.loc[both, "effective_date"] = pd.concat(
        [df.effective_date, prior.effective_date], axis=1
    ).max(axis=1)[both]
    df["prior_report_type"] = prior.report_type.where(both)
    return df


def get_pit_company_profile(
    conn, as_of_date: date, ts_codes: list[str] | None = None
) -> pd.DataFrame:
    return conn.execute(
        """
    select * from company_profile_pit where effective_date<=? and (? or ts_code in (select unnest(?)))
    qualify row_number() over(partition by ts_code,product_code order by effective_date desc)=1
    order by ts_code,product_code""",
        [as_of_date, ts_codes is None, ts_codes or []],
    ).df()


def get_pit_commodity_qtd(
    conn,
    as_of_date: date,
    commodity_codes: list[str],
    quarter_start: date,
    lag_days: int = 0,
) -> pd.DataFrame:
    if lag_days < 0:
        raise ValueError("Negative QP lag")
    lag = timedelta(days=lag_days)
    return conn.execute(
        """
    select commodity_code,avg(close_price) avg_price,count(close_price) obs_count
    from commodity_daily where trade_date>=? and trade_date<? and commodity_code in (select unnest(?))
    group by commodity_code order by commodity_code""",
        [quarter_start - lag, as_of_date - lag, commodity_codes],
    ).df()


def get_pit_consensus(
    conn,
    as_of_date: date,
    ts_codes: list[str],
    target_quarter: str,
    window_days: int = 90,
) -> pd.DataFrame:
    return conn.execute(
        """
    with latest as (
    select * from consensus_raw_pit where pub_date>=? and pub_date<? and target_quarter=?
      and ts_code in (select unnest(?))
    qualify row_number() over(partition by ts_code,org_name order by pub_date desc)=1)
    select ts_code,median(np_cny) consensus_np, median(eps) consensus_eps,
    count(*) analyst_count,stddev_samp(np_cny) consensus_std from latest group by ts_code order by ts_code
    """,
        [
            as_of_date - timedelta(days=window_days),
            as_of_date,
            target_quarter,
            ts_codes,
        ],
    ).df()
