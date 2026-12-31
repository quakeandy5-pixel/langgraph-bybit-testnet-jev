"""Prosty program startowy — demo prototypu LangGraph + Bybit testnet z Jev.

Uruchomienie:
    python main.py

Domyślnie działa w trybie mock (symulowane dane, symulowana decyzja Jev)
i dry-run: nie wysyła żadnych zleceń, nie potrzebuje kluczy API.
"""

import subprocess
import sys


def main() -> int:
    print("LangGraph + Bybit testnet + Jev — demo (mock, dry-run)")
    print("Żadne zlecenie nie zostanie wysłane.\n")
    return subprocess.call(
        [sys.executable, "agent.py", "--symbol", "BTCUSDT",
         "--mock", "--jev", "--yes"]
    )


if __name__ == "__main__":
    sys.exit(main())
