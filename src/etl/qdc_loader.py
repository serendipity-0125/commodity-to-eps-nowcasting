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


def market(c, root):
    c.execute(f"""
    insert into trade_calendar select cal_date,is_open,pretrade_date,nexttrade_date
    from '{root}/trade_calendar/full/all.parquet' where exchange='SSE';
    insert into mkt_daily
    with quotes as (
      select cast(to_timestamp(ts / 1000) at time zone 'Asia/Shanghai' as date) trade_date,
      ts_code,symbol,close,amount from '{root}/cn_daily_full/full/*.parquet' join universe using(symbol)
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
    select r.ts_code,end_date,ann_date,kind,t.trade_date,r.* exclude(ts_code,end_date,ann_date,kind)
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
    )
    select available,code,price*factor*fx.fx,null,freq,provider||'/'||origin
    from quotes join units using(code) asof join fx on dt>=fx.d
    where price is not null and available<=current_date
    """)


def profiles(c, root):
    # FY21 sales as run rate; Zijin costs = disclosed unit costs x sales.
    # Later years: segment sales / annual CNY price = price-equivalent units,
    # not physical output. Preserve Jiangxi FY21 own-mine tonnage as a proxy.
    # Smelter base is signed net processing cost (negative segment GM/unit).
    # No invented TC, hedge, equity or alumina quotes. Use consolidated figures.
    c.execute(f"""
    insert into company_profile_pit
    with seed as (from read_csv_auto('{SEED}')),
    matched as (
      select u.ts_code,report_date::date end_date,operating_revenue,operating_cost,
      case when u.num='601600' and main_business_composition in ('原铝','原铝板块') then 'PALUMUSDM'
           when u.num='600362' and main_business_composition='阴极铜' then 'HG'
           when u.num='601899' and main_business_composition in ('矿山产金','矿山产金锭','矿山产金精矿') then 'GC'
           when u.num='601899' and main_business_composition in
            ('矿山产铜精矿','矿山产电积铜','矿山产电解铜','其中:铜精矿(不含卡莫阿)','其中:电积铜','其中:电解铜') then 'HG'
      end product_code
      from '{root}/cn_revenue_segment/full/*.parquet' s join universe u on s.symbol=u.num
      where category_type='按产品分类' and month(report_date::date)=12
    ), segments as (
      select ts_code,end_date,product_code,sum(operating_revenue) rev,sum(operating_cost) as cost
      from matched where product_code is not null group by 1,2,3
      having count(operating_cost)=count(*) and count(operating_revenue)=count(*)
    ), versions as (
      select ts_code,ann_date,end_date,product_code,template_type,sales_units,revenue_cny rev,cost_cny as cost,own_tonnes from seed
      union all
      select m.ts_code,f.ann_date,m.end_date,m.product_code,s.template_type,null,rev,cost,s.own_tonnes
      from segments m join seed s using(ts_code,product_code)
      join fin_quarterly_pit f on f.ts_code=m.ts_code and f.end_date=m.end_date and f.report_type='FORMAL'
    ), sized as (
      select v.*,coalesce(sales_units,rev/(select avg(close_price) from commodity_daily
        where commodity_code=v.product_code and year(trade_date)=year(v.end_date) and trade_date<v.ann_date)) qty
      from versions v
    )
    select ts_code,t.trade_date,product_code,ann_date,end_date,template_type,qty,
      own_tonnes/qty,case when template_type='SMELTER_FEE' then (cost-rev)/qty else cost/qty end,
      null,null,null,null
    from sized asof join (select trade_date from trade_calendar where is_open) t on ann_date<t.trade_date
    """)


def build(db_path):
    settings = config("universe")
    root = Path(settings["root"])
    with init_warehouse(db_path) as c:
        c.execute("begin")
        c.execute(
            "create temp table universe(ts_code varchar,symbol varchar,num varchar)"
        )
        for raw in settings["benchmark"]:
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
        for step in [market, financials, commodities, profiles]:
            step(c, root)
        for table in tables:
            n = c.table(table).count("*").fetchone()[0]
            if not n:
                raise ValueError(table)
            print(table, n)
        c.execute("commit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmark", action="store_true", required=True)
    parser.add_argument("--db-path", required=True)
    build(parser.parse_args().db_path)
