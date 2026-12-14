from datetime import date
import pandas as pd
import numpy as np
import pytest
import duckdb
from src.etl.symbols import normalize_ts_code
from src.etl.qdc_loader import income_sql, config
from src.warehouse.schema import init_warehouse
from src.cleaning.pit_aligner import (
    resolve_effective_date,
    get_pit_financials,
    get_pit_single_quarter_financials,
    get_pit_company_profile,
    get_pit_consensus,
    get_pit_commodity_qtd,
)

D = date.fromisoformat


@pytest.fixture
def c():
    with init_warehouse(":memory:") as db:
        yield db


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("601899.XSHG", "601899.SH"),
        ("000001.XSHE", "000001.SZ"),
        ("430001.XBSE", "430001.BJ"),
        ("688001", "688001.SH"),
        ("300001", "300001.SZ"),
        ("920001", "920001.BJ"),
        ("830001", "830001.BJ"),
        ("600362.SH", "600362.SH"),
    ],
)
def test_codes(raw, expected):
    assert normalize_ts_code(raw) == expected


@pytest.mark.parametrize(
    "raw", [None, "12345", "123456", "601899.SZ", "000001.SHX", "ABC123", 123456]
)
def test_bad_codes(raw):
    with pytest.raises(ValueError):
        normalize_ts_code(raw)


def test_schema_idempotent(tmp_path):
    path = tmp_path / "x.db"
    init_warehouse(path).close()
    with init_warehouse(path) as db:
        assert len(db.sql("show tables").fetchall()) == 6
        with pytest.raises(duckdb.ConstraintException):
            db.execute(
                "insert into fin_quarterly_pit values ('a','2024-03-31','2024-04-01','OTHER',null,null,null,null,null,null,null,null,null,null)"
            )


def test_actual_delisted_schema(c):
    from pathlib import Path

    folder = Path(config("universe")["root"]) / "cn_fin_statements/income_delisted/full"
    sql = income_sql(c, folder / "2022.parquet")
    expected = c.sql(f"""select symbol,报告日期::date,通知日期::date,营业总收入,营业成本,营业利润,
    归属于母公司所有者的净利润,扣除非经常性损益后的净利润,公允价值变动损益,coalesce(投资收益,"加:投资收益"::double)
    from '{folder}/2022.parquet' where 通知日期 is not null""").fetchall()
    assert len(expected) == 801
    assert c.sql(sql).fetchall() == expected
    assert c.sql(sql).columns == c.sql(income_sql(c, folder / "2023.parquet")).columns


def test_next_open(c):
    c.execute(
        "insert into trade_calendar(trade_date,is_open) values ('2024-04-05',true),('2024-04-06',false),('2024-04-08',true)"
    )
    for day in [5, 6, 7]:
        assert resolve_effective_date(c, date(2024, 4, day)) == date(2024, 4, 8)
    with pytest.raises(ValueError):
        resolve_effective_date(c, date(2024, 4, 8))


def test_filing_precedence_and_future_tamper(c):
    c.execute("""insert into fin_quarterly_pit(ts_code,end_date,ann_date,report_type,effective_date,net_profit_parent) values
    ('A','2023-12-31','2024-01-01','PREANN','2024-01-02',1),
    ('A','2023-12-31','2024-01-02','EXPRESS','2024-01-03',2),
    ('A','2023-12-31','2024-01-03','FORMAL','2024-01-04',3),
    ('A','2023-12-31','2024-01-04','PREANN','2024-01-05',4),
    ('A','2023-12-31','2024-01-05','FORMAL','2024-01-08',5)""")
    for day, want in [(2, 1), (3, 2), (4, 3), (5, 3), (8, 5)]:
        assert (
            get_pit_financials(c, date(2024, 1, day), ["A"]).net_profit_parent.item()
            == want
        )
    assert get_pit_financials(c, date(2024, 1, 8), []).empty
    c.execute(
        "update fin_quarterly_pit set net_profit_parent=1e15 where effective_date='2024-01-08'"
    )
    assert get_pit_financials(c, date(2024, 1, 5)).net_profit_parent.item() == 3


def test_ytd_missing_delayed_and_year_reset(c):
    c.execute("""insert into fin_quarterly_pit(ts_code,end_date,ann_date,report_type,effective_date,net_profit_parent,net_profit_deducted) values
    ('A','2023-03-31','2023-04-01','FORMAL','2023-04-03',10,7),
    ('A','2023-06-30','2023-11-01','FORMAL','2023-11-02',25,18),
    ('A','2023-09-30','2023-10-20','FORMAL','2023-10-23',55,38),
    ('A','2023-12-31','2024-03-01','FORMAL','2024-03-04',90,60),
    ('A','2024-03-31','2024-04-01','FORMAL','2024-04-02',1,2),
    ('B','2024-06-30','2024-07-01','FORMAL','2024-07-02',5,4)""")
    early = get_pit_single_quarter_financials(c, D("2023-11-01"))
    assert np.isnan(early.net_profit_parent.iloc[-1])
    late = get_pit_single_quarter_financials(c, D("2024-07-02"))
    np.testing.assert_allclose(late.net_profit_parent, [10, 15, 30, 35, 1, np.nan])
    np.testing.assert_allclose(late.net_profit_deducted, [7, 11, 20, 22, 2, np.nan])
    assert late.effective_date.iloc[2] == pd.Timestamp("2023-11-02")


def test_profile_version(c):
    c.execute("""insert into company_profile_pit(ts_code,effective_date,product_code,annual_output_est) values
    ('A','2023-01-01','HG',10),('A','2023-02-01','HG',30),('A','2023-01-01','GC',5)""")
    assert get_pit_company_profile(c, D("2023-01-31")).annual_output_est.tolist() == [
        5,
        10,
    ]
    assert get_pit_company_profile(c, D("2023-02-01")).annual_output_est.tolist() == [
        5,
        30,
    ]


def test_price_cutoff_and_qp(c):
    c.execute("""insert into commodity_daily(trade_date,commodity_code,close_price)
    select date '2023-01-01'+i::int,'HG',i from range(100) r(i)""")

    def qtd(lag):
        return get_pit_commodity_qtd(c, D("2023-04-01"), ["HG"], D("2023-02-01"), lag)

    assert qtd(0).avg_price.item() == 60
    assert qtd(20).avg_price.item() == 40
    c.execute(
        "update commodity_daily set close_price=-999 where trade_date>='2023-04-01'"
    )
    assert qtd(0).avg_price.item() == 60
    with pytest.raises(ValueError):
        qtd(-1)


def test_consensus_left_closed_org_latest(c):
    c.execute("""insert into consensus_raw_pit values
    ('A','2024-01-01','2024Q4','X',1,1),('A','2024-01-02','2024Q4','X',3,3),
    ('A','2024-01-01','2024Q4','Y',5,5),('A','2024-01-03','2024Q4','Z',50,50),
    ('A','2023-12-31','2024Q4','W',100,100),('A','2024-01-02','2025Q4','Z',9,9)""")
    r = get_pit_consensus(c, D("2024-01-03"), ["A"], "2024Q4", 2).iloc[0]
    assert (r.consensus_np, r.consensus_eps, r.analyst_count) == (4, 4, 2)
    assert r.consensus_std == pytest.approx(2**0.5)


def test_real_units_and_cutoffs():
    from src.etl.qdc_loader import BASE

    root = config("universe")["root"]
    with duckdb.connect(str(BASE / "data/pit_warehouse.duckdb"), read_only=True) as c:
        assert (
            c.sql("""select count(*) from fin_quarterly_pit f
            where effective_date is distinct from (select min(trade_date) from trade_calendar
            where is_open and trade_date>f.ann_date)""").fetchone()[0]
            == 0
        )
        assert (
            c.sql("""select count(*) from company_profile_pit p
            where effective_date is distinct from (select min(trade_date) from trade_calendar
            where is_open and trade_date>p.ann_date)""").fetchone()[0]
            == 0
        )
        assert (
            c.sql("""select np_cny from consensus_raw_pit where ts_code='601899.SH'
            and pub_date='2022-04-13' and org_name='华安证券' and target_quarter='2024Q4'""").fetchone()
            == (35417000000.0,)
        )
        assert c.sql("""select net_profit_parent,net_profit_deducted,forecast_low,forecast_high
            from fin_quarterly_pit where ts_code='601600.SH' and end_date='2021-12-31'
            and report_type='PREANN'""").fetchone() == (5.1e9, 7.2e9, 4.9e9, 5.3e9)
        assert c.sql("""select is_suspended,close from mkt_daily where ts_code='601899.SH'
            and trade_date='2019-11-15'""").fetchone() == (True, None)
        assert c.sql("""select is_suspended from mkt_daily where ts_code='601899.SH'
            and trade_date='2019-11-21'""").fetchone() == (False,)
        for ticker, mult in [("HG", 1000 / 0.45359237), ("GC", 1 / 31.1034768)]:
            expected = (
                c.sql(f"""select f.close*x.close from '{root}/us_futures_1d/full/all.parquet' f
                join '{root}/cn_fx_1d/full/*.parquet' x using(date) where f.date='2022-03-01'
                and ticker='{ticker}' and symbol='USDCNH'""").fetchone()[0]
                * mult
            )
            assert c.sql(f"""select close_price from commodity_daily where commodity_code='{ticker}'
                and trade_date='2022-03-01'""").fetchone()[0] == pytest.approx(expected)
        expected = c.sql(f"""select value*x.close from '{root}/imai_macro/macro_commodities/full/*.parquet'
                cross join '{root}/cn_fx_1d/full/*.parquet' x where x.date='2022-01-31'
                and symbol='USDCNH' and series_id='PALUMUSDM' and ref_date='2022-01-01'""").fetchone()[
            0
        ]
        assert c.sql("""select close_price from commodity_daily where commodity_code='PALUMUSDM'
                and trade_date='2022-03-01'""").fetchone()[0] == pytest.approx(expected)
