from abc import ABC, abstractmethod
from datetime import date
import pandas as pd
from src.cleaning.pit_aligner import get_pit_commodity_qtd, get_pit_company_profile
from src.cleaning.domain_hygiene import HygieneConfig


class BaseProfitTemplate(ABC):
    def __init__(self, qp_lag_days: int = 0):
        if qp_lag_days < 0:
            raise ValueError("negative QP")
        self.qp_lag_days = qp_lag_days

    @abstractmethod
    def margin(self, price, cost, linked=0.0, beta=0.0, share=1.0, reference=0.0):
        """CNY per tonne or gram."""

    def estimate(self, conn, row, as_of, start, history, config, mask):
        codes = [row.product_code]
        if pd.notna(row.cost_linked_commodity):
            codes.append(row.cost_linked_commodity)
        prices = (
            get_pit_commodity_qtd(conn, as_of, codes, start, self.qp_lag_days)
            .set_index("commodity_code")
            .avg_price
        )
        if prices.reindex(codes).isna().any():
            raise ValueError(f"Missing price {codes} {as_of}")
        price = prices.at[codes[0]]
        linked = prices.at[codes[1]] if len(codes) > 1 else 0.0
        beta = 0.0 if pd.isna(row.cost_beta) else row.cost_beta
        if beta and len(codes) == 1:
            raise ValueError("Missing input commodity")
        equity = 1.0 if pd.isna(row.equity_ratio) else row.equity_ratio
        share = row.self_sufficiency_ratio
        share = 0.0 if pd.isna(share) else share
        if not 0 <= share <= 1:
            raise ValueError("self_sufficiency_ratio")
        # Apply hedges to price changes around the disclosed base year.
        year = row.end_date.year
        ref = conn.execute(
            """select avg(close_price) from commodity_daily where commodity_code=?
            and trade_date between ? and ? and trade_date<?""",
            [codes[0], date(year, 1, 1), row.end_date.date(), as_of],
        ).fetchone()[0]
        if ref is None and isinstance(self, SmelterFeeTemplate) and share:
            raise ValueError("Missing smelter reference")
        if ref is None:
            ref = 0.0
        effective = ref + (price - ref) * config.exposure(row.hedge_ratio, history)
        if isinstance(self, SmelterFeeTemplate) and not config.enable_smelter_split:
            share = 1.0
        margin = self.margin(effective, row.unit_cost_base, linked, beta, share, ref)
        volume = row.annual_output_est / 4 * equity * config.output_multiplier(mask)
        return volume * margin, volume * price


class PureMinerTemplate(BaseProfitTemplate):
    def margin(self, price, cost, linked=0.0, beta=0.0, share=1.0, reference=0.0):
        return price - cost


class CostSpreadTemplate(BaseProfitTemplate):
    def margin(self, price, cost, linked=0.0, beta=0.0, share=1.0, reference=0.0):
        return price - cost - beta * linked


class SmelterFeeTemplate(BaseProfitTemplate):
    def margin(self, price, cost, linked=0.0, beta=0.0, share=0.0, reference=0.0):
        # Optional fee quote; otherwise signed base cost includes prior net fee.
        return beta * linked - cost + share * (price - reference)


def estimate_gm(
    conn,
    ts_code,
    as_of,
    start,
    history,
    qp_lag_days: int = 0,
    config=None,
    event_masks=None,
):
    cfg = config or HygieneConfig()
    profiles = get_pit_company_profile(conn, as_of, [ts_code])
    if profiles.empty:
        raise ValueError(f"No profile {ts_code} {as_of}")
    templates = {
        "PURE_MINER": PureMinerTemplate,
        "COST_SPREAD": CostSpreadTemplate,
        "SMELTER_FEE": SmelterFeeTemplate,
    }
    results = []
    history = history[
        (history.effective_date <= pd.Timestamp(as_of))
        & (history.ts_code == ts_code)
        & (history.end_date < pd.Timestamp(start))
    ]
    for row in profiles.itertuples():
        kind = row.template_type
        if (
            cfg.enable_smelter_split
            and kind == "PURE_MINER"
            and row.self_sufficiency_ratio == 0
        ):
            kind = "SMELTER_FEE"
        mask = (event_masks or {}).get(row.product_code, 1.0)
        results.append(
            templates[kind](qp_lag_days).estimate(
                conn, row, as_of, start, history, cfg, mask
            )
        )
    # Rank by estimated sales, including loss-making products.
    results.sort(key=lambda item: item[1], reverse=True)
    return sum(gm for gm, _ in results[: cfg.top_n if cfg.enable_byproduct else 1])


def panel_gm(profiles, prices, history, asof, period, cfg):
    """Vectorized form of the three templates for segment-implied quantities.
    Use the most recent complete snapshot, never revive a superseded product.
    """
    rows = profiles[profiles.effective_date <= asof]
    rows = rows[
        rows.effective_date == rows.groupby("ts_code").effective_date.transform("max")
    ].copy()
    if rows.empty:
        return pd.Series(dtype=float)
    qtd = prices.loc[(prices.index >= period.start_time) & (prices.index < asof)].mean()
    rows["price"] = rows.product_code.map(qtd)
    ref = rows.reference
    delta = rows.price - ref
    if cfg.enable_hedge_drag:
        h = history.groupby("ts_code").tail(8)
        ratio = (
            h.fv_change_pnl.abs() / h.operate_profit.abs().replace(0, float("nan"))
        ).clip(0, 1)
        proxy = rows.ts_code.map(ratio.groupby(h.ts_code).median())
        delta *= 1 - rows.hedge_ratio.fillna(proxy.fillna(0)) * proxy.where(
            rows.hedge_ratio.notna(), 1
        ).fillna(1)
    smelt = rows.template_type == "SMELTER_FEE"
    if cfg.enable_smelter_split:
        delta = delta.where(~smelt, delta * rows.self_sufficiency_ratio.fillna(0))
    linked = rows.cost_linked_commodity.map(qtd) * rows.cost_beta
    margin = ref.where(~smelt, 0) - rows.unit_cost_base + delta - linked.fillna(0)
    qty = rows.annual_output_est * rows.equity_ratio.fillna(1) / 4
    rows["gm"] = qty * margin
    rows["sales"] = qty * ref
    selected = (
        rows.sort_values("sales", ascending=False)
        .groupby("ts_code")
        .head(cfg.top_n if cfg.enable_byproduct else 1)
    )
    return selected.groupby("ts_code").gm.sum(min_count=1)
