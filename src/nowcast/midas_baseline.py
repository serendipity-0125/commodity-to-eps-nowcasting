"""Commodity-only mixed-frequency baseline. Each training observation is
frozen at the first open following its own quarter. No issuer profile used."""

import numpy as np
import pandas as pd
from sklearn.linear_model import RidgeCV, Ridge
from sklearn.preprocessing import StandardScaler


class MidasRidgeBaseline:
    def __init__(self, prices, sessions, split, alphas):
        self.split = pd.Timestamp(split)
        self.alphas = alphas
        self.prices = prices.sort_index().reindex(sessions, method="ffill").ffill()
        self.training = {}
        self.selected = {}

    def features(self, asof):
        # Lag zero is the last completed trading day, never the entry close.
        x = self.prices.loc[self.prices.index < pd.Timestamp(asof)].tail(61).iloc[::-1]
        if len(x) != 61 or x.isna().any().any():
            raise ValueError("Incomplete MIDAS history")
        buckets = np.arange(61) // 5
        return np.r_[
            x.groupby(buckets).mean().values.ravel(),
            (x.groupby(buckets).first() / x.groupby(buckets).last() - 1).values.ravel(),
        ]

    def predict(self, history, asof, end, freeze=False):
        feature = self.features(asof)
        available = history[
            (history.effective_date <= pd.Timestamp(asof))
            & (history.end_date < pd.Timestamp(end))
        ]
        y = available.pivot(
            index="end_date", columns="ts_code", values="net_profit_parent"
        ).reindex(list(self.training))
        out = {}
        # Solve together for identical disclosure calendars, with issuer-specific penalties.
        masks = {}
        for code, mask in zip(y.columns, y.notna().to_numpy().T):
            if mask.sum() >= 3:
                masks.setdefault(tuple(mask), []).append(code)
        for mask, codes in masks.items():
            labels = y.loc[list(mask), codes]
            X = np.stack([self.training[d] for d in labels.index])
            scaler = StandardScaler().fit(X)
            X = scaler.transform(X)
            if pd.Timestamp(asof) < self.split:
                model = RidgeCV(alphas=self.alphas, alpha_per_target=True).fit(
                    X, labels.values
                )
                self.selected.update(zip(codes, np.atleast_1d(model.alpha_)))
            else:
                # No OOS hyperparameter selection, even for new listings.
                model = Ridge(
                    alpha=np.array([self.selected.get(s, 1.0) for s in codes])
                ).fit(X, labels.values)
            out.update(
                zip(codes, model.predict(scaler.transform(feature[None, :])).ravel())
            )
        if freeze:
            self.training[pd.Timestamp(end)] = feature
        return pd.Series(out, dtype=float, name="midas_nowcast_np")
