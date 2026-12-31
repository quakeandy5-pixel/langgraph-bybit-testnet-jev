"""Run: .venv/bin/python -m pytest -q  (or plain python test_risk.py)"""
from agent import risk_guard


def proposal(**over):
    p = {"symbol": "BTCUSDT", "side": "Buy", "qty": 0.001,
         "notional_usdt": 50.0, "leverage": 2, "stop_loss": 90000.0,
         "confidence": 0.7, "reason": "test"}
    p.update(over)
    return {"proposal": p}


def test_ok_proposal_passes():
    assert risk_guard(proposal())["risk"]["ok"]


def test_vetoes():
    assert not risk_guard(proposal(symbol="DOGEUSDT"))["risk"]["ok"]
    assert not risk_guard(proposal(notional_usdt=500))["risk"]["ok"]
    assert not risk_guard(proposal(leverage=20))["risk"]["ok"]
    assert not risk_guard(proposal(stop_loss=None))["risk"]["ok"]
    assert not risk_guard(proposal(confidence=0.3))["risk"]["ok"]
    assert not risk_guard({"proposal": None})["risk"]["ok"]


if __name__ == "__main__":
    test_ok_proposal_passes()
    test_vetoes()
    print("risk guard tests: OK")
