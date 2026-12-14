from datetime import date
import numpy as np
import pandas as pd
import pytest
from src.warehouse.schema import init_warehouse
from src.cleaning.domain_hygiene import HygieneConfig
from src.nowcast.profit_engine import (
    PureMinerTemplate,
    CostSpreadTemplate,
    SmelterFeeTemplate,
    estimate_gm,
)
from src.nowcast.residual_calibrator import calibrate, formal_quarters
from src.nowcast.benchmark_runner import predict
from src.etl.qdc_loader import BASE


def test_templates():
    assert PureMinerTemplate().margin(100, 40) == 60
    assert CostSpreadTemplate().margin(100, 40, 20, 2) == 20
    assert SmelterFeeTemplate().margin(100, 4, 12, 1, 0.1, 80) == 10
    assert SmelterFeeTemplate().margin(1000, 4, 12, 1) == 8
    with pytest.raises(ValueError):
        PureMinerTemplate(-1)


@pytest.fixture
def market():
    with init_warehouse(":memory:") as c:
        c.execute("""insert into company_profile_pit(ts_code,effective_date,product_code,end_date,template_type,annual_output_est,unit_cost_base,self_sufficiency_ratio,hedge_ratio)
        values ('A','2023-01-01','HG','2022-12-31','SMELTER_FEE',40,-2,.1,.5),
        ('A','2023-01-01','GC','2022-12-31','PURE_MINER',4,5,null,0);
        insert into commodity_daily(trade_date,commodity_code,close_price) values
        ('2022-12-20','HG',50),('2023-03-25','HG',100),('2023-04-01','HG',100000),
        ('2022-12-20','GC',10),('2023-03-25','GC',20);
        insert into fin_quarterly_pit(ts_code,end_date,ann_date,report_type,effective_date,fv_change_pnl,operate_profit)
        values ('A','2022-03-31','2022-04-01','FORMAL','2022-04-02',-2,10)""")
        yield c


def test_switches_and_qp(market):
    asof = date(2023, 4, 1)
    h = formal_quarters(market, asof, ["A"])

    def run(lag=0, mask=1, **kw):
        return estimate_gm(
            market,
            "A",
            asof,
            date(2023, 1, 1),
            h,
            lag,
            HygieneConfig(**kw),
            {"HG": mask},
        )

    assert run() == pytest.approx(80)
    assert run(enable_byproduct=False) == pytest.approx(65)
    assert run(enable_hedge_drag=False) == pytest.approx(85)
    assert run(enable_smelter_split=False) == pytest.approx(485)
    assert run(mask=0) == 15
    assert run(mask=0, enable_event_mask=False) == pytest.approx(80)
    assert run(lag=20) == 25


def test_no_history_and_median():
    h = pd.DataFrame(
        dict(
            end_date=pd.date_range("2022-03-31", periods=3, freq="QE"),
            effective_date=pd.date_range("2022-04-30", periods=3, freq="QE-APR"),
            gm=[2, 4, 8],
            net_profit_parent=[1, 4, 80],
            net_profit_deducted=[2, 8, 80],
        )
    )
    args = ("2023-01-01", "2022-12-31", 10)
    assert np.isnan(calibrate(h.iloc[:0], *args))
    assert calibrate(h.iloc[:0], *args, cold_ratio=0.2) == 2
    assert calibrate(h, *args) == 10
    assert calibrate(h, *args, deducted=True) == 20
    h["gm"] = 0
    assert np.isnan(calibrate(h, *args))


def test_huber_window_future_outlier():
    dates = pd.date_range("2019-03-31", periods=12, freq="QE")
    x = np.arange(1, 13, dtype=float)
    h = pd.DataFrame(
        dict(
            end_date=dates,
            effective_date=dates + pd.Timedelta(days=20),
            gm=x,
            net_profit_parent=2 * x + 3,
        )
    )
    h.loc[6, "net_profit_parent"] = 1000

    def fit():
        return calibrate(h, "2021-10-21", "2021-12-31", 12)

    before = fit()
    assert before == pytest.approx(27, abs=0.1)
    h.loc[[0, 1, 2, 11], "net_profit_parent"] = -1e9
    assert fit() == before


def test_actual_warehouse_future_mutations():
    # Copy to memory so edits never reach the user's database.
    with init_warehouse(":memory:") as c:
        c.execute(f"attach '{BASE}/data/pit_warehouse.duckdb' as realdb (read_only)")
        for table in [
            "trade_calendar",
            "fin_quarterly_pit",
            "commodity_daily",
            "company_profile_pit",
        ]:
            c.execute(f"insert into {table} select * from realdb.{table}")
        before = predict(c)
        assert len(before) == 114 and np.isfinite(before.nowcast_np).all()
        c.execute("""update fin_quarterly_pit set net_profit_parent=net_profit_parent*2 where effective_date>'2025-01-02';
        update company_profile_pit set unit_cost_base=unit_cost_base*2 where effective_date>'2025-01-02';
        update commodity_daily set close_price=close_price*2 where trade_date>='2025-01-02'""")
        after = predict(c)
        valid = before.as_of <= date(2025, 1, 2)
        pd.testing.assert_frame_equal(before[valid], after[valid])
        assert not before[~valid].equals(after[~valid])
