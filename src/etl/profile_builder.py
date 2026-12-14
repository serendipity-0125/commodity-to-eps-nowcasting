"""Consolidate matching products into commodity exposures, versioned by filing."""

from pathlib import Path
import numpy as np
import pandas as pd
import yaml
from src.cleaning.domain_hygiene import HygieneConfig


def classify(names, margin, rules):
    miner = names.str.contains(rules["miner"])
    high = margin >= rules["high"]
    return np.select(
        [
            miner & high,
            names.str.contains(rules["spread"]),
            names.str.contains(rules["smelter"]) | (~miner & (margin < rules["low"])),
            high,
        ],
        ["PURE_MINER", "COST_SPREAD", "SMELTER_FEE", "PURE_MINER"],
        default="SMELTER_FEE",
    )


def profile_frame(conn, qdc_root, rules_path, seed_csv=None, exclude_trade=True):
    rules = yaml.safe_load(Path(rules_path).read_text())
    # Only the first disclosure can timestamp unversioned segment records.
    df = (
        conn.execute(f"""
    with formal as (
      select ts_code,end_date,ann_date,effective_date from fin_quarterly_pit
      where report_type='FORMAL' and month(end_date) in (6,12) and effective_date is not null
      qualify row_number() over(partition by ts_code,end_date order by ann_date)=1)
    select f.*,main_business_composition as product,operating_revenue as rev,
      coalesce(operating_cost,operating_revenue*(1-gross_margin)) as expenses,
      coalesce(gross_margin,1-operating_cost/operating_revenue) as margin
    from '{qdc_root}/cn_revenue_segment/full/*.parquet' s join formal f
      on s.symbol=left(f.ts_code,6) and s.report_date::date=f.end_date
    where category_type='按产品分类' and operating_revenue>0 and main_business_composition is not null
    """)
        .df()
        .dropna(subset=["margin", "expenses"])
    )
    names = df["product"]
    # Avoid double counting parent and "其中" child lines.
    codes = rules["commodity_rules"]
    df["product_code"] = np.select(
        [names.str.contains(p) for p in codes.values()], list(codes), default=""
    )
    df["template_type"] = classify(names, df.margin, rules["template_rules"])
    if exclude_trade:
        df = df[~names.str.contains(rules["exclude_patterns"])]
    df = df[df.product_code != ""].copy()
    keys = ["ts_code", "end_date", "ann_date", "effective_date", "product_code"]
    df["child"] = df["product"].str.startswith("其中")
    df = df[df.child == df.groupby(keys).child.transform("min")]
    # Schema permits one row per commodity. Use dominant template and explicitly
    # retain the revenue share exposed to the commodity when mixing mine/smelter.
    df = df.assign(exposed=df.rev.where(df.template_type != "SMELTER_FEE", 0))
    df = (
        df.sort_values("rev", ascending=False)
        .groupby(keys, as_index=False)
        .agg(
            rev=("rev", "sum"),
            expenses=("expenses", "sum"),
            exposed=("exposed", "sum"),
            template_type=("template_type", "first"),
        )
    )
    df["share"] = df.exposed / df.rev
    df.loc[df.share.between(0, 1, inclusive="neither"), "template_type"] = "SMELTER_FEE"
    df["sales_units"] = np.nan
    df["own_tonnes"] = np.nan
    if seed_csv:
        seed = conn.execute(
            """select s.ts_code,s.end_date,s.ann_date,t.trade_date effective_date,product_code,
            template_type,sales_units,revenue_cny rev,cost_cny expenses,own_tonnes
            from read_csv_auto(?) s asof join (select trade_date from trade_calendar where is_open) t
            on s.ann_date<t.trade_date""",
            [str(seed_csv)],
        ).df()
        seed["sales_units"] = seed.sales_units.astype(float)
        seed["own_tonnes"] = seed.own_tonnes.astype(float)
        df = pd.concat(
            [df.drop(columns=["sales_units", "own_tonnes"]), seed], ignore_index=True
        )
    conn.register("segment_input", df)
    try:
        return conn.execute(
            """
        with ref as (
          select distinct product_code,end_date from segment_input
        ), prices as (
          select product_code,end_date,avg(close_price) as px from ref join commodity_daily
          on product_code=commodity_code and trade_date between date_trunc('year',end_date) and end_date
          group by 1,2 having avg(close_price)>0
        ), sized as (
          select *,coalesce(sales_units,rev/px) as qty from segment_input join prices using(product_code,end_date)
        )
        select ts_code,effective_date,product_code,ann_date,end_date,template_type,
          qty*12/month(end_date) annual_output_est,coalesce(own_tonnes/qty,share) self_sufficiency_ratio,
          (expenses-if(template_type='SMELTER_FEE',rev,0))/qty unit_cost_base,
          null::varchar cost_linked_commodity,null::double cost_beta,null::double equity_ratio,null::double hedge_ratio
        from sized where qty>0
        qualify row_number() over(partition by ts_code,effective_date order by end_date desc,rev desc,product_code)<=?
        order by ts_code,effective_date,rev desc,product_code""",
            [HygieneConfig().top_n],
        ).df()
    finally:
        conn.unregister("segment_input")


def build_profiles_pit(conn, qdc_root, rules_path, seed_csv=None, exclude_trade=True):
    frame = profile_frame(conn, qdc_root, rules_path, seed_csv, exclude_trade)
    conn.register("new_profiles", frame)
    try:
        conn.execute(
            "insert or replace into company_profile_pit by name select * from new_profiles"
        )
    finally:
        conn.unregister("new_profiles")
