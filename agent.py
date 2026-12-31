"""LangGraph + Bybit TESTNET prototype.

Flow: fetch_market -> analyze -> risk_guard -> human_confirm -> execute
Safety:
- Testnet only. Mainnet is hard-refused.
- Default is dry-run (simulated order). Real testnet order needs
  BYBIT_TESTNET_API_KEY / BYBIT_TESTNET_API_SECRET env vars AND --execute.
- Risk guard is deterministic code, not an LLM. It can veto any proposal.
- Human confirmation via LangGraph interrupt (skip only with --yes).
"""
import argparse
import json
import os
import sys
import urllib.request
from typing import Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

TESTNET_BASE = "https://api-testnet.bybit.com"

# --- Risk limits (deterministic, edit consciously) ---
ALLOWED_SYMBOLS = {"BTCUSDT", "ETHUSDT"}
MAX_NOTIONAL_USDT = 100.0      # max order value on testnet
MAX_LEVERAGE = 3
REQUIRE_STOP_LOSS = True
MIN_CONFIDENCE = 0.55


class State(TypedDict, total=False):
    symbol: str
    market: dict
    proposal: Optional[dict]
    risk: dict
    approved: bool
    result: dict


def fetch_market(state: State) -> State:
    symbol = state["symbol"]
    if os.environ.get("MOCK") == "1":
        market = {"symbol": symbol, "last_price": 97000.0,
                  "change_24h_pct": 2.4, "funding_rate": 0.0001,
                  "volume_24h": 12345.0, "source": "MOCK (simulated)"}
        print(f"[fetch] MOCK {symbol} price={market['last_price']} 24h=+2.40%")
        return {"market": market}
    url = f"{TESTNET_BASE}/v5/market/tickers?category=linear&symbol={symbol}"
    req = urllib.request.Request(url, headers={"User-Agent": "langgraph-bybit-prototype/0.1"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())
    if data.get("retCode") != 0:
        raise RuntimeError(f"Bybit testnet error: {data.get('retMsg')}")
    t = data["result"]["list"][0]
    market = {
        "symbol": symbol,
        "last_price": float(t["lastPrice"]),
        "change_24h_pct": float(t["price24hPcnt"]) * 100,
        "funding_rate": float(t["fundingRate"]),
        "volume_24h": float(t["volume24h"]),
    }
    print(f"[fetch] {symbol} price={market['last_price']} "
          f"24h={market['change_24h_pct']:+.2f}% funding={market['funding_rate']:.5f}")
    return {"market": market}


def analyze(state: State) -> State:
    """Placeholder strategy. Replace with an LLM node later if wanted.

    Simple momentum rule so the prototype is deterministic and testable:
    strong 24h move -> propose a small position in that direction.
    """
    m = state["market"]
    change = m["change_24h_pct"]
    if abs(change) < 1.0:
        print("[analyze] no signal (|24h| < 1%) -> hold")
        return {"proposal": None}
    side = "Buy" if change > 0 else "Sell"
    price = m["last_price"]
    qty = round(50.0 / price, 6)  # ~50 USDT notional
    sl = round(price * (0.98 if side == "Buy" else 1.02), 2)
    proposal = {
        "symbol": m["symbol"],
        "side": side,
        "qty": qty,
        "notional_usdt": round(qty * price, 2),
        "leverage": 2,
        "stop_loss": sl,
        "confidence": min(0.5 + abs(change) / 20, 0.9),
        "reason": f"momentum 24h {change:+.2f}%",
    }
    print(f"[analyze] proposal: {json.dumps(proposal)}")
    return {"proposal": proposal}


def jev_analyze(state: State) -> State:
    """Jev (TypeSafe System One) decision node.

    Jev does not write text: it answers a typed Choice question
    (buy / sell / hold) with probabilities + confidence, in ~70-500 ms.
    Code still owns sizing, stop-loss and every hard limit (risk_guard).
    Fail-closed: any error or missing key in real mode -> hold.
    """
    m = state["market"]
    if os.environ.get("MOCK") == "1":
        choice = "buy" if m["change_24h_pct"] > 1 else \
                 "sell" if m["change_24h_pct"] < -1 else "hold"
        confidence = 0.62
        print(f"[jev] MOCK choice={choice} confidence={confidence}")
    elif not os.environ.get("TYPESAFE_API_KEY"):
        print("[jev] no TYPESAFE_API_KEY -> hold (fail-closed)")
        return {"proposal": None}
    else:
        try:
            from typesafe_sdk import Choice, TypeSafeClient
            with TypeSafeClient() as client:
                response = client.system_one(
                    state={"symbol": m["symbol"], "last_price": m["last_price"],
                           "change_24h_pct": m["change_24h_pct"],
                           "funding_rate": m["funding_rate"]},
                    questions={"action": Choice(
                        instructions="Given this crypto market state, what is "
                                     "the best action for the next hours?",
                        criteria={"buy": "open a long position",
                                  "sell": "open a short position",
                                  "hold": "do nothing, no clear edge"})},
                )
            answer = response.choices["action"]
            choice, confidence = answer.choice, float(answer.confidence)
            print(f"[jev] choice={choice} confidence={confidence:.2f}")
        except Exception as exc:  # fail-closed, never trade on an error
            print(f"[jev] error {exc!r} -> hold")
            return {"proposal": None}
    if choice == "hold":
        return {"proposal": None}
    side = "Buy" if choice == "buy" else "Sell"
    price = m["last_price"]
    qty = round(50.0 / price, 6)  # sizing stays in code, not in the model
    proposal = {
        "symbol": m["symbol"], "side": side, "qty": qty,
        "notional_usdt": round(qty * price, 2), "leverage": 2,
        "stop_loss": round(price * (0.98 if side == "Buy" else 1.02), 2),
        "confidence": confidence,
        "reason": f"Jev choice={choice}",
    }
    print(f"[jev] proposal: {json.dumps(proposal)}")
    return {"proposal": proposal}


def risk_guard(state: State) -> State:
    """Deterministic veto. The LLM/strategy can never bypass this."""
    p = state.get("proposal")
    if not p:
        return {"risk": {"ok": False, "reasons": ["no proposal"]}}
    reasons = []
    if p["symbol"] not in ALLOWED_SYMBOLS:
        reasons.append(f"symbol {p['symbol']} not whitelisted")
    if p["notional_usdt"] > MAX_NOTIONAL_USDT:
        reasons.append(f"notional {p['notional_usdt']} > {MAX_NOTIONAL_USDT} USDT")
    if p["leverage"] > MAX_LEVERAGE:
        reasons.append(f"leverage {p['leverage']} > {MAX_LEVERAGE}")
    if REQUIRE_STOP_LOSS and not p.get("stop_loss"):
        reasons.append("stop-loss required")
    if p["confidence"] < MIN_CONFIDENCE:
        reasons.append(f"confidence {p['confidence']:.2f} < {MIN_CONFIDENCE}")
    ok = not reasons
    print(f"[risk] {'OK' if ok else 'VETO: ' + '; '.join(reasons)}")
    return {"risk": {"ok": ok, "reasons": reasons}}


def human_confirm(state: State) -> State:
    answer = interrupt({
        "question": "Approve this TESTNET order?",
        "proposal": state["proposal"],
    })
    approved = str(answer).strip().lower() in {"y", "yes", "tak", "t"}
    print(f"[human] {'approved' if approved else 'rejected'}")
    return {"approved": approved}


def execute(state: State) -> State:
    p = state["proposal"]
    if os.environ.get("BYBIT_ENV", "testnet").lower() == "mainnet":
        raise RuntimeError("Mainnet is refused by this prototype.")
    key = os.environ.get("BYBIT_TESTNET_API_KEY")
    secret = os.environ.get("BYBIT_TESTNET_API_SECRET")
    if not (key and secret and os.environ.get("EXECUTE") == "1"):
        result = {"mode": "dry-run", "simulated_order": p}
        print(f"[execute] DRY-RUN, no order sent: {json.dumps(p)}")
        return {"result": result}
    from pybit.unified_trading import HTTP
    session = HTTP(testnet=True, api_key=key, api_secret=secret)
    resp = session.place_order(
        category="linear", symbol=p["symbol"], side=p["side"],
        orderType="Market", qty=str(p["qty"]), stopLoss=str(p["stop_loss"]),
    )
    print(f"[execute] testnet response: {json.dumps(resp)[:300]}")
    return {"result": {"mode": "testnet", "response": resp}}


def route_after_risk(state: State) -> str:
    return "human_confirm" if state["risk"]["ok"] else END


def route_after_human(state: State) -> str:
    return "execute" if state.get("approved") else END


def build_graph():
    g = StateGraph(State)
    g.add_node("fetch_market", fetch_market)
    g.add_node("analyze", jev_analyze if os.environ.get("USE_JEV") == "1" else analyze)
    g.add_node("risk_guard", risk_guard)
    g.add_node("human_confirm", human_confirm)
    g.add_node("execute", execute)
    g.add_edge(START, "fetch_market")
    g.add_edge("fetch_market", "analyze")
    g.add_edge("analyze", "risk_guard")
    g.add_conditional_edges("risk_guard", route_after_risk)
    g.add_conditional_edges("human_confirm", route_after_human)
    g.add_edge("execute", END)
    return g.compile(checkpointer=MemorySaver())


def main() -> int:
    ap = argparse.ArgumentParser(description="LangGraph + Bybit testnet prototype")
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--yes", action="store_true", help="auto-approve (demo only)")
    ap.add_argument("--execute", action="store_true",
                    help="send real TESTNET order (needs API keys in env)")
    ap.add_argument("--mock", action="store_true",
                    help="simulated market data (offline demo)")
    ap.add_argument("--jev", action="store_true",
                    help="use Jev (TypeSafe) as the analyze node; "
                         "needs TYPESAFE_API_KEY unless --mock")
    args = ap.parse_args()
    if args.mock:
        os.environ["MOCK"] = "1"
    if args.jev:
        os.environ["USE_JEV"] = "1"
    if args.execute:
        os.environ["EXECUTE"] = "1"

    graph = build_graph()
    config = {"configurable": {"thread_id": "demo-1"}}
    out = graph.invoke({"symbol": args.symbol}, config)

    # Human-in-the-loop: graph pauses at interrupt until we resume it.
    while "__interrupt__" in out:
        payload = out["__interrupt__"][0].value
        print(f"\n{payload['question']}\n{json.dumps(payload['proposal'], indent=2)}")
        answer = "yes" if args.yes else input("Approve? [y/N] ")
        out = graph.invoke(Command(resume=answer), config)

    print("\nFinal state:")
    print(json.dumps({k: out.get(k) for k in ("market", "proposal", "risk", "result")},
                     indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
