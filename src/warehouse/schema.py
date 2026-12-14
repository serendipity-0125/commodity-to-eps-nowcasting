from pathlib import Path
import duckdb


def init_warehouse(db_path: str | Path) -> duckdb.DuckDBPyConnection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    conn.execute("""
    CREATE TABLE IF NOT EXISTS trade_calendar(
      trade_date DATE PRIMARY KEY, is_open BOOLEAN, pre_trade_date DATE, next_trade_date DATE);
    CREATE TABLE IF NOT EXISTS mkt_daily(
      trade_date DATE, ts_code VARCHAR, close DOUBLE, adj_factor DOUBLE, amount DOUBLE,
      market_cap DOUBLE, float_mv DOUBLE, is_st BOOLEAN, is_suspended BOOLEAN,
      sw_l1 VARCHAR, sw_l2 VARCHAR, PRIMARY KEY (trade_date, ts_code));
    CREATE TABLE IF NOT EXISTS commodity_daily(
      trade_date DATE, commodity_code VARCHAR, close_price DOUBLE, settle_price DOUBLE,
      frequency VARCHAR, source VARCHAR, PRIMARY KEY (trade_date, commodity_code));
    CREATE TABLE IF NOT EXISTS fin_quarterly_pit(
      ts_code VARCHAR, end_date DATE, ann_date DATE, report_type VARCHAR CHECK(report_type IN ('FORMAL','EXPRESS','PREANN')),
      effective_date DATE, total_operate_income DOUBLE, operate_cost DOUBLE, operate_profit DOUBLE,
      net_profit_parent DOUBLE, net_profit_deducted DOUBLE, fv_change_pnl DOUBLE, invest_income DOUBLE,
      forecast_low DOUBLE, forecast_high DOUBLE, PRIMARY KEY (ts_code, end_date, ann_date, report_type));
    CREATE TABLE IF NOT EXISTS company_profile_pit(
      ts_code VARCHAR, effective_date DATE, product_code VARCHAR, ann_date DATE, end_date DATE,
      template_type VARCHAR, annual_output_est DOUBLE, self_sufficiency_ratio DOUBLE,
      unit_cost_base DOUBLE, cost_linked_commodity VARCHAR, cost_beta DOUBLE, equity_ratio DOUBLE,
      hedge_ratio DOUBLE, PRIMARY KEY (ts_code, effective_date, product_code));
    CREATE TABLE IF NOT EXISTS consensus_raw_pit(
      ts_code VARCHAR, pub_date DATE, target_quarter VARCHAR, org_name VARCHAR,
      np_cny DOUBLE, eps DOUBLE, PRIMARY KEY (ts_code, pub_date, target_quarter, org_name));
    """)
    return conn
