"""Confidence calibration from matured decisions.

Below MIN_SAMPLE matured decisions the calibrator is OFF and the fixed
0.55 threshold stands. Above it, buckets whose net result after costs
is negative are cut off -- but the effective threshold can only move
UP from 0.55, never down. Risk limits are not touched here at all.
"""
from __future__ import annotations

import time

BASE_THRESHOLD = 0.55
MIN_SAMPLE = 100
BUCKETS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01)]
HALF_LIFE_DAYS = 30.0


def _weight(ts: float, now: float) -> float:
    age_days = max(0.0, (now - ts) / 86400.0)
    return 0.5 ** (age_days / HALF_LIFE_DAYS)


def calibration_report(matured: list[dict], now: float | None = None) -> dict:
    now = time.time() if now is None else now
    report = {"sample": len(matured), "active": len(matured) >= MIN_SAMPLE,
              "buckets": {}}
    for side in ("buy", "sell"):
        rows = [r for r in matured if r["side"] == side]
        for lo, hi in BUCKETS:
            sel = [r for r in rows if lo <= r["confidence"] < hi]
            if not sel:
                continue
            w = [_weight(r["ts"], now) for r in sel]
            report["buckets"][f"{side} {lo:.1f}-{min(hi,1.0):.1f}"] = {
                "n": len(sel),
                "accuracy": sum(wi * r["correct"] for wi, r in zip(w, sel)) / sum(w),
                "mean_net_return": sum(wi * r["net_return"] for wi, r in zip(w, sel)) / sum(w),
            }
    return report


def effective_threshold(matured: list[dict], now: float | None = None) -> float:
    """Lowest confidence bucket (either side) that is not losing money.

    Returns BASE_THRESHOLD until MIN_SAMPLE, and never below it.
    """
    if len(matured) < MIN_SAMPLE:
        return BASE_THRESHOLD
    report = calibration_report(matured, now=now)
    threshold = BASE_THRESHOLD
    for lo, _hi in BUCKETS:
        losing = any(
            v["mean_net_return"] <= 0
            for k, v in report["buckets"].items()
            if k.split()[1].startswith(f"{lo:.1f}-"))
        if losing:
            threshold = max(threshold, _hi if _hi <= 1.0 else 1.0)
        else:
            break
    return min(threshold, 1.0)
