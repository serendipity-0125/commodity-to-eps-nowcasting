from datetime import date
import duckdb
import numpy as np
import pandas as pd
import pytest
from src.warehouse.schema import init_warehouse
from src.etl.qdc_loader import BASE, config
from src.etl.profile_builder import classify, profile_frame
from src.nowcast.implied_sue import derive_implied_quarter_consensus, factors
from src.nowcast.midas_baseline import MidasRidgeBaseline
from src.backtest.cross_sectional import (
    neutral,
    buckets,
    performance,
    summarize,
    market_panel,
)
from src.backtest.event_study_pead import event_exit

D = date.fromisoformat


@pytest.fixture
def db():
    with init_warehouse(":memory:") as c:
        c.execute("""insert into consensus_raw_pit values
        ('A','2024-01-02','2024Q4','A',1,1),('A','2024-01-03','2024Q4','A',380,1),
        ('A','2024-01-03','2024Q4','B',420,2),('A','2025-01-02','2024Q4','X',1000000,3);
        insert into fin_quarterly_pit(ts_code,end_date,ann_date,effective_date,report_type,net_profit_parent) values
        ('A','2024-03-31','2024-04-29','2024-04-30','FORMAL',40),
        ('A','2024-06-30','2024-08-29','2024-08-30','FORMAL',140),
        ('A','2024-09-30','2024-10-29','2024-10-30','FORMAL',290),
        ('A','2024-12-31','2025-01-02','2025-01-03','PREANN',410),
        ('A','2024-12-31','2025-01-03','2025-01-06','EXPRESS',450)
        """)
        yield c


@pytest.mark.parametrize(
    "end,asof,want,scale",
    [
        ("2024-03-31", "2024-04-01", 100, 4),
        ("2024-06-30", "2024-07-01", 120, 3),
        ("2024-09-30", "2024-10-08", 130, 2),
        ("2024-12-31", "2025-01-02", 110, 1),
        ("2024-12-31", "2024-10-29", 100, 4),
    ],
)
def test_fy_roll_down(db, end, asof, want, scale):
    row = derive_implied_quarter_consensus(db, D(asof), ["A"], D(end), 400).iloc[0]
    assert row.consensus_q_np == want and row.consensus_source == "ANALYST_FY"
    assert row.consensus_std_scaled == pytest.approx(np.std([380, 420], ddof=1) / scale)


def test_announcement_anchor_and_history(db):
    def lookup(day):
        return derive_implied_quarter_consensus(
            db, D(day), ["A"], D("2024-12-31"), 90
        ).iloc[0]

    assert lookup("2025-01-02").consensus_source == "HIST_MEDIAN"
    assert lookup("2025-01-02").consensus_q_np == 100
    db.execute(
        "update fin_quarterly_pit set forecast_low=400,forecast_high=430 where report_type='PREANN'"
    )
    assert lookup("2025-01-03").consensus_q_np == 125
    assert lookup("2025-01-06").consensus_q_np == 160
    assert lookup("2025-01-06").consensus_source == "PREANN_EXPRESS"


def test_no_future_anchors(db):
    def lookup():
        return derive_implied_quarter_consensus(
            db, D("2024-07-01"), ["A"], D("2024-06-30"), 400
        )

    before = lookup()
    db.execute("""update fin_quarterly_pit set net_profit_parent=-1e12 where effective_date>'2024-07-01';
    update consensus_raw_pit set np_cny=0 where pub_date>='2024-07-01'""")
    pd.testing.assert_frame_equal(before, lookup())


def test_scaling_and_orthogonalization():
    df = pd.DataFrame(
        dict(
            nowcast_np=[5, 9, 3, 7],
            consensus_q_np=1,
            last_formal_single_q_np=2,
            float_mv=100,
            consensus_std_scaled=[0, 4, 1, 0],
            excess20=[1, 2, 3, 4],
            midas_nowcast_np=2,
        )
    )
    out = factors(df)
    np.testing.assert_allclose(out.implied_sue, [4, 2, 2, 6])
    np.testing.assert_allclose(out.nowcast_qoq, [0.03, 0.07, 0.01, 0.05])
    np.testing.assert_allclose(out.midas_implied_sue, [1, 0.25, 1, 1])
    assert abs(out.unpriced_nowcast_gap.sum()) < 1e-10
    assert abs(out.unpriced_nowcast_gap @ df.excess20) < 1e-10


def test_rule_boundaries():
    names = pd.Series(["铜精矿", "阴极铜", "原铝", "矿石", "化工", "铜杆", "原煤"])
    assert list(
        classify(
            names,
            pd.Series([0.15, 0.3, 0.05, 0.149, 0.12, 0.07, 0.6]),
            config("product_rules")["template_rules"],
        )
    ) == [
        "PURE_MINER",
        "SMELTER_FEE",
        "COST_SPREAD",
        "SMELTER_FEE",
        "COST_SPREAD",
        "SMELTER_FEE",
        "PURE_MINER",
    ]


def test_neutral_and_quintile():
    x = np.arange(100)
    frame = pd.DataFrame(dict(float_mv=np.exp(x / 10), sw_l2=x % 3))
    signal = pd.Series(np.sin(x) + x / 100)
    signal.iloc[0] = 1e8
    z = neutral(signal, frame)
    assert z.std() == pytest.approx(1)
    assert abs(z @ np.log(frame.float_mv)) < 1e-9
    assert z.groupby(frame.sw_l2).mean().abs().max() < 1e-10
    assert buckets(z).value_counts().eq(20).all()


def test_pit_market_lags(db):
    db.execute("""insert into trade_calendar(trade_date,is_open)
      select date '2024-01-01'+i::int,true from range(23) a(i);
      insert into mkt_daily(trade_date,ts_code,close,adj_factor,amount,float_mv,is_st,is_suspended)
      select trade_date,'A',day(trade_date),1,day(trade_date),day(trade_date)*100,false,false from trade_calendar""")
    r = market_panel(db).iloc[-1]
    assert r.ret20 == 10 and r.float_mv == 2200 and r.adv == 12.5
    db.execute(
        "update mkt_daily set close=1e6,amount=1e9,float_mv=1e12 where trade_date='2024-01-23'"
    )
    r = market_panel(db).iloc[-1]
    assert r.ret20 == 10 and r.float_mv == 2200 and not r.executable


def test_exit_and_drawdown():
    d = pd.bdate_range("2024-01-01", periods=12)
    assert event_exit(d, "2024-01-05") == pd.Timestamp("2024-01-12")
    assert event_exit(d, "2024-01-06") == pd.Timestamp("2024-01-12")
    assert pd.isna(event_exit(d, "2024-01-12"))
    assert performance([-0.2, 0.5, -0.1], 4)["max_drawdown"] == pytest.approx(-0.2)


def test_turnover_and_costs():
    w = pd.Series([1.0, -1.0])
    rows = [
        dict(
            coverage="native",
            frequency="monthly",
            model="a",
            sample="IS",
            entry=i,
            n=10,
            ic=i,
            Q1=0,
            Q2=0.01,
            Q3=0.02,
            Q4=0.03,
            Q5=0.04,
            weights=w,
            drift=w,
        )
        for i in [0, 1]
    ]
    out = summarize(rows, {"costs": [15, 30, 50]})
    assert out.annual_turnover.eq(24).all()
    np.testing.assert_allclose(out.annual_return, 0.48 - 24 * out.bps / 10000)


def test_midas_cutoff_and_frozen_penalty():
    d = pd.bdate_range("2021-01-01", periods=900)
    p = pd.DataFrame({"HG": np.arange(len(d)) + 10.0}, index=d)
    m = MidasRidgeBaseline(p, d, "2024-01-01", [0.1, 1, 10])
    dates = pd.date_range("2022-03-31", periods=6, freq="QE")
    h = pd.DataFrame(
        dict(
            ts_code="A",
            end_date=dates,
            effective_date=dates + pd.Timedelta(days=30),
            net_profit_parent=np.arange(6.0),
        )
    )
    for end in dates:
        m.predict(h, end + pd.Timedelta(days=1), end, True)
    assert "A" in m.selected
    saved = m.selected.copy()
    t = pd.Timestamp("2024-01-02")
    want = m.predict(h, t, t)
    m.prices.loc[t:] = 1e12
    h.loc[6] = ["A", pd.Timestamp("2023-12-31"), pd.Timestamp("2024-01-03"), 1e15]
    pd.testing.assert_series_equal(want, m.predict(h, t, t))
    assert m.selected == saved and np.isfinite(want["A"])


def test_real_profile_versions_coal_trade():
    root = config("universe")["root"]
    with duckdb.connect(
        str(BASE / "data/pit_warehouse_cyclicals.duckdb"), read_only=True
    ) as c:
        assert c.sql(
            """select max(n) from (select count(*) n from company_profile_pit group by ts_code,effective_date)"""
        ).fetchone() == (3,)
        assert (
            c.sql("""select count(*) from company_profile_pit p anti join fin_quarterly_pit f
        on p.ts_code=f.ts_code and p.end_date=f.end_date and p.ann_date=f.ann_date and
        p.effective_date=f.effective_date and f.report_type='FORMAL' where year(p.end_date)>2021""").fetchone()
            == (0,)
        )
        raw = profile_frame(
            c, root, BASE / "config/product_rules.yaml", exclude_trade=False
        )
        clean = profile_frame(c, root, BASE / "config/product_rules.yaml")
        assert not raw.equals(clean)
        assert all(clean.ann_date < clean.effective_date)
        val = c.sql(f"""select price*close from '{root}/cmo_commodity/prices/full/*.parquet'
            cross join '{root}/cn_fx_1d/full/*.parquet' where commodity='Coal, Australian'
            and month='2022-01-01' and date='2022-01-31' and symbol='USDCNH'""").fetchone()[
            0
        ]
        assert c.sql(
            "select close_price from commodity_daily where commodity_code='COAL_AU' and trade_date='2022-03-01'"
        ).fetchone()[0] == pytest.approx(val)
