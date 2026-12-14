import argparse
from pathlib import Path
import yaml
from src.etl.symbols import normalize_ts_code
from src.warehouse.schema import init_warehouse

BASE = Path(__file__).resolve().parents[2]
SEED = BASE / "data/mapping/benchmark_3_profile_pit.csv"


def config(name):
    return yaml.safe_load((BASE / f"config/{name}.yaml").read_text())


def income_sql(conn, path):
    columns = set(conn.read_parquet(str(path)).columns)
    names = "symbol report_date notice_date TOTAL_OPERATE_INCOME OPERATE_COST OPERATE_PROFIT PARENT_NETPROFIT DEDUCT_PARENT_NETPROFIT FAIRVALUE_CHANGE_INCOME INVEST_INCOME".split()
    if "report_date" not in columns and "报告日期" in columns:
        raw = [
            "symbol",
            "报告日期",
            "通知日期",
            "营业总收入",
            "营业成本",
            "营业利润",
            "归属于母公司所有者的净利润",
            "扣除非经常性损益后的净利润",
            "公允价值变动损益",
            "投资收益",
            "加:投资收益",
        ]
    else:
        raw = names.copy()
    if missing := set(raw) - columns:
        raise ValueError(f"blocked {path}: {missing}")
    ann = raw[2]
    if len(raw) > len(names):
        raw[-2:] = ['coalesce(投资收益::double,"加:投资收益"::double)']
    projection = ", ".join(
        f"{field}::{dtype} as {name}"
        for field, name, dtype in zip(
            raw, names, ["varchar", "date", "date"] + ["double"] * 7
        )
    )
    return f"""select {projection} from '{path}' where nullif(trim({ann}::varchar),'') is not null"""


def market(c, root, benchmark=False):
    c.execute(f"""
    insert into trade_calendar select cal_date,is_open,pretrade_date,nexttrade_date
    from '{root}/trade_calendar/full/all.parquet' where exchange='SSE';
    insert into mkt_daily
    with quotes as (
      select cast(to_timestamp(ts / 1000) at time zone 'Asia/Shanghai' as date) trade_date,
      ts_code,symbol,close,amount from '{root}/cn_daily_full/full/*.parquet' join universe using(symbol)
      where ts>=1609430400000 or {benchmark}
    ), halts as (
      select distinct trade_date,ts_code,symbol
      from '{root}/cn_suspend/full/all.parquet' join universe using(ts_code)
      join trade_calendar on is_open and trade_date>=suspend_date and trade_date<coalesce(resume_date,current_date)
      where trade_date between (select min(trade_date) from quotes) and (select max(trade_date) from quotes)
    ), prices as (
      select * from quotes full join halts using(trade_date,ts_code,symbol)
    ), industry as (
      select ts_code,l1_name,l2_name,strptime(in_date,'%Y%m%d')::date d1,
      coalesce(strptime(nullif(out_date,''),'%Y%m%d')::date,date '2099-12-31') d2
      from '{root}/cn_sw_index/index_member_history/full/*.parquet' join universe using(ts_code)
    ), adjusted as (
      select p.*,a.hfq_factor from prices p asof left join '{root}/cn_adj_factor/full/all.parquet' a
      on p.symbol=a.symbol and p.trade_date>=a.d
    )
    select p.trade_date,p.ts_code,p.close,hfq_factor,p.amount,v.market_cap,v.circulating_market_cap,
      exists(from '{root}/cn_st/full/all.parquet' s where s.ts_code=p.ts_code and p.trade_date between st_start and coalesce(st_end,date '2099-12-31')),
      exists(from '{root}/cn_suspend/full/all.parquet' s where s.ts_code=p.ts_code and p.trade_date>=suspend_date and p.trade_date<coalesce(resume_date,date '2099-12-31')),
      i.l1_name,i.l2_name
    from adjusted p left join '{root}/cn_valuation_1d/full/*.parquet' v
    on p.symbol=v.symbol and p.trade_date=v.trade_date::date
    left join industry i on p.ts_code=i.ts_code and p.trade_date between d1 and d2
    qualify row_number() over(partition by p.ts_code,p.trade_date order by i.d1 desc)=1
    """)


def financials(c, root):
    parts = []
    for folder in ["income", "income_delisted"]:
        files = sorted((root / "cn_fin_statements" / folder / "full").glob("*.parquet"))
        if not files:
            raise FileNotFoundError(folder)
        parts.extend(income_sql(c, path) for path in files)
    c.execute("create temp table filings as " + " union all ".join(parts))
    print(
        "Standardized income files:",
        len(parts),
        "dated rows:",
        c.table("filings").count("*").fetchone()[0],
    )
    c.execute(f"""
    insert into fin_quarterly_pit
    with forecasts as (
      select ts_code,strptime(report_period,'%Y%m%d')::date end_date,announce_date ann_date,
        forecast_value,forecast_metric='归属于上市公司股东的净利润' as parent_metric,
        regexp_extract(replace(performance_change,',',''),'盈利:([0-9.]+)万元至([0-9.]+)万元',1) lo,
        regexp_extract(replace(performance_change,',',''),'盈利:([0-9.]+)万元至([0-9.]+)万元',2) hi
      from '{root}/cn_earnings/preann/full/*.parquet' p join universe u on p.symbol=u.num
      where forecast_metric in ('归属于上市公司股东的净利润','扣除非经常性损益后的净利润')
    ), reports as (
      select ts_code,report_date end_date,notice_date ann_date,'FORMAL' kind,
        TOTAL_OPERATE_INCOME,OPERATE_COST,OPERATE_PROFIT,PARENT_NETPROFIT,
        DEDUCT_PARENT_NETPROFIT,FAIRVALUE_CHANGE_INCOME,INVEST_INCOME,null low,null high
      from filings join universe using(symbol)
      union all
      select ts_code,strptime(report_period,'%Y%m%d')::date,announce_date,'EXPRESS',
        revenue,null,null,net_profit,null,null,null,null,null
      from '{root}/cn_earnings/express/full/*.parquet' e join universe u on e.symbol=u.num
      union all
      select ts_code,end_date,ann_date,'PREANN',null,null,null,
        max(forecast_value) filter(parent_metric),max(forecast_value) filter(not parent_metric),
        null,null,max(nullif(lo,'')::double*1e4) filter(parent_metric),
        max(nullif(hi,'')::double*1e4) filter(parent_metric)
      from forecasts group by 1,2,3
    )
    select distinct r.ts_code,end_date,ann_date,kind,t.trade_date,r.* exclude(ts_code,end_date,ann_date,kind)
    from reports r asof left join (select trade_date from trade_calendar where is_open) t
    on r.ann_date<t.trade_date where ann_date is not null;
    insert into consensus_raw_pit
    select ts_code,report_date::date,quarter,org_name,median(np*1e4),median(eps)
    from '{root}/cn_analyst_rating/report_rc/full/*.parquet' join universe using(ts_code)
    where org_name is not null and quarter is not null and report_date is not null
    group by 1,2,3,4
    """)


def commodities(c, root):
    c.execute("create temp table units(code varchar, factor double, freq varchar)")
    c.executemany(
        "insert into units values (?,?,?)",
        [
            (k, v[1], freq)
            for freq, items in config("commodity_mapping").items()
            for k, v in items.items()
        ],
    )
    c.execute(f"""
    create temp view macro as from '{root}/imai_macro/macro_commodities/full/*.parquet';
    insert into commodity_daily
    with rates as (
      select date d,close fx,symbol origin from '{root}/cn_fx_1d/full/*.parquet' where symbol='USDCNH' and close>0
      union all select ref_date,value,series_id from macro where series_id='DEXCHUS' and value>0
    ), fx as (select * from rates qualify row_number() over(partition by d order by origin desc)=1),
    quotes as (
      select date dt,date available,ticker code,close price,'us_futures_1d' provider
      from '{root}/us_futures_1d/full/all.parquet'
      union all
      select last_day(ref_date),(ref_date+interval 2 month)::date,series_id,value,'imai_macro'
      from macro where series_id!='DEXCHUS'
      union all
      select last_day(month),(date_trunc('month',month)+interval 2 month)::date,'COAL_AU',price,'cmo_commodity'
      from '{root}/cmo_commodity/prices/full/*.parquet' where commodity='Coal, Australian'
    )
    select available,code,price*factor*fx.fx,null,freq,provider||'/'||origin
    from quotes join units using(code) asof join fx on dt>=fx.d
    where price is not null and available<=current_date
    """)


def profiles(c, root):
    from src.etl.profile_builder import build_profiles_pit

    build_profiles_pit(c, root, BASE / "config/product_rules.yaml", SEED)


def verify_units(c, root):
    rows, ratio = (
        c.execute(f"""select count(*),median(circulating_market_cap/(close*circulating_shares))
        from '{root}/cn_valuation_1d/full/*.parquet' where close*circulating_shares>0""").fetchone()
    )
    print(f"float_mv: {rows} observations, median cap/(close*shares)={ratio}")
    if not ratio or abs(ratio - 1) > 1e-4:
        raise ValueError("blocked: unexpected circulating_market_cap unit")
    units = c.execute(f"""select distinct unit from '{root}/cmo_commodity/prices/full/*.parquet'
        where commodity='Coal, Australian'""").fetchall()
    if not units or any(u.strip("()") != "$/mt" for (u,) in units):
        raise ValueError(f"blocked: {units}")


def build(db_path, universe="benchmark"):
    settings = config("universe")
    root = Path(settings["root"])
    with init_warehouse(db_path) as c:
        c.execute("begin")
        c.execute(
            "create temp table universe(ts_code varchar,symbol varchar,num varchar)"
        )
        verify_units(c, root)
        codes = (
            settings["benchmark"]
            if universe == "benchmark"
            else [
                r[0]
                for r in c.execute(
                    f"""select distinct ts_code from '{root}/cn_sw_index/index_member_history/full/*.parquet'
          where l1_name in (select unnest(?))""",
                    [settings[universe]],
                ).fetchall()
            ]
        )
        print(universe, len(codes), "distinct issuers")
        for raw in codes:
            code = normalize_ts_code(raw)
            suffix = {"SH": "XSHG", "SZ": "XSHE", "BJ": "XBSE"}[code[-2:]]
            c.execute(
                "insert into universe values (?,?,?)",
                [code, code[:7] + suffix, code[:6]],
            )
        tables = [
            "trade_calendar",
            "mkt_daily",
            "fin_quarterly_pit",
            "consensus_raw_pit",
            "commodity_daily",
            "company_profile_pit",
        ]
        for table in tables:
            c.execute(f"delete from {table}")
        market(c, root, universe == "benchmark")
        for step in [financials, commodities, profiles]:
            step(c, root)
        for table in tables:
            n = c.table(table).count("*").fetchone()[0]
            if not n:
                raise ValueError(table)
            print(table, n)
        print(
            "profile issuers",
            c.sql("select count(distinct ts_code) from company_profile_pit").fetchone()[
                0
            ],
        )
        c.execute("commit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--benchmark", action="store_true")
    group.add_argument("--universe", choices=["benchmark", "nonferrous", "cyclicals"])
    parser.add_argument("--db-path", required=True)
    args = parser.parse_args()
    build(args.db_path, args.universe or "benchmark")
