import pandas as pd
from pydantic import BaseModel, ConfigDict, Field


class HygieneConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enable_smelter_split: bool = True
    enable_hedge_drag: bool = True
    enable_byproduct: bool = True
    enable_event_mask: bool = True
    top_n: int = Field(default=3, ge=1)

    def exposure(self, hedge_ratio, history):
        if not self.enable_hedge_drag:
            return 1.0
        # Use absolute FV impact as an intensity proxy only when no ratio is disclosed.
        h = history.sort_values("end_date").tail(8)
        impact = h.fv_change_pnl.abs() / h.operate_profit.abs().replace(0, float("nan"))
        intensity = impact.dropna().clip(0, 1)
        proxy = float(intensity.median()) if len(intensity) else 0.0
        hedge = proxy if pd.isna(hedge_ratio) else float(hedge_ratio)
        if not 0 <= hedge <= 1:
            raise ValueError("hedge_ratio")
        strength = proxy if len(intensity) and pd.notna(hedge_ratio) else 1.0
        return 1 - strength * hedge

    def output_multiplier(self, mask):
        if not self.enable_event_mask:
            return 1.0
        if not 0 <= mask <= 1:
            raise ValueError("event mask")
        return mask
