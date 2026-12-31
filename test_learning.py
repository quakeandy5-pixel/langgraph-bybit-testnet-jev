"""Synthetic-data tests for the learning layer. No orders, no paid APIs.

Run: .venv/bin/python test_learning.py
"""
import time

from learning import DecisionJournal, calibration_report, effective_threshold
from learning.calibration import BASE_THRESHOLD

T0 = 1_700_000_000.0


def test_journal_lifecycle_and_lookahead_guard():
    j = DecisionJournal()
    did = j.log_decision(symbol="BTCUSDT", side="buy", confidence=0.7,
                         price=100.0, horizon_s=3600, ts=T0)
    assert did is not None
    # duplicate rejected
    assert j.log_decision(symbol="BTCUSDT", side="buy", confidence=0.7,
                          price=100.0, horizon_s=3600, ts=T0) is None
    # cannot mature before horizon (look-ahead)
    try:
        j.mature(did, exit_price=101.0, now=T0 + 60)
        raise AssertionError("matured too early")
    except ValueError:
        pass
    out = j.mature(did, exit_price=101.0, cost_bps=10, now=T0 + 3600)
    assert out["correct"] and abs(out["net_return"] - 0.009) < 1e-9
    assert j.counts() == {"MATURED": 1}


def test_exclude_requires_reason_state():
    j = DecisionJournal()
    did = j.log_decision(symbol="ETHUSDT", side="sell", confidence=0.6,
                         price=10.0, ts=T0)
    j.exclude(did, reason="incomplete data", invalid=True)
    assert j.counts() == {"INVALID": 1}


def _synthetic(n_low=60, n_high=60):
    """Low-confidence decisions lose after costs; high-confidence win."""
    j = DecisionJournal()
    for i in range(n_low):
        did = j.log_decision(symbol="BTCUSDT", side="buy", confidence=0.55,
                             price=100.0, horizon_s=60, ts=T0 + i)
        j.mature(did, exit_price=99.0, now=T0 + i + 60)
    for i in range(n_high):
        did = j.log_decision(symbol="BTCUSDT", side="buy", confidence=0.85,
                             price=100.0, horizon_s=60, ts=T0 + 1000 + i)
        j.mature(did, exit_price=102.0, now=T0 + 1060 + i)
    return j.matured()


def test_calibration_only_tightens():
    matured = _synthetic()
    rep = calibration_report(matured, now=T0 + 2000)
    assert rep["active"] and rep["sample"] == 120
    assert rep["buckets"]["buy 0.5-0.6"]["accuracy"] == 0.0
    assert rep["buckets"]["buy 0.8-1.0"]["accuracy"] == 1.0
    thr = effective_threshold(matured, now=T0 + 2000)
    assert thr > BASE_THRESHOLD, thr  # losing bucket cut off


def test_calibrator_off_below_min_sample():
    matured = _synthetic(n_low=10, n_high=10)
    assert effective_threshold(matured, now=T0 + 2000) == BASE_THRESHOLD


if __name__ == "__main__":
    test_journal_lifecycle_and_lookahead_guard()
    test_exclude_requires_reason_state()
    test_calibration_only_tightens()
    test_calibrator_off_below_min_sample()
    print("learning tests: OK (synthetic data, paper only)")
