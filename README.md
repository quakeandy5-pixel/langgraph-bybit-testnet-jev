# LangGraph + Bybit testnet — prototyp

Agent handlowy jako graf LangGraph, tylko **testnet**, domyślnie **dry-run**.

## Przepływ
`fetch_market → analyze → risk_guard → human_confirm → execute`

- **fetch_market** — publiczne dane z Bybit testnet (bez kluczy).
- **analyze** — prosta strategia momentum (placeholder pod LLM).
- **risk_guard** — deterministyczny kod z prawem weta: whitelist symboli,
  maks. 100 USDT, maks. dźwignia 3x, obowiązkowy stop-loss, min. pewność.
- **human_confirm** — pauza grafu (interrupt), człowiek zatwierdza.
- **execute** — symulacja, chyba że podasz klucze testnet i `--execute`.
  Mainnet jest twardo odrzucany.

## Uruchomienie
```bash
cd ~/workspace/langgraph-bybit-testnet
.venv/bin/python agent.py --symbol BTCUSDT          # pyta o zgodę
.venv/bin/python agent.py --symbol ETHUSDT --yes    # demo bez pytania
.venv/bin/python test_risk.py                       # testy strażnika ryzyka
```

## Prawdziwe zlecenie na testnecie (opcjonalnie)
1. Załóż konto na testnet.bybit.com i klucz API (tylko Trade, bez Withdraw).
2. `export BYBIT_TESTNET_API_KEY=... BYBIT_TESTNET_API_SECRET=...`
3. `.venv/bin/python agent.py --execute`

## Warstwa uczenia (`learning/`, dodana 2026-12-31)
- `learning/journal.py` — dziennik decyzji SQLite: prognoza zapisywana
  przed wynikiem, stany PENDING/MATURED/INVALID/EXCLUDED, deduplikacja,
  wynik netto po kosztach; dojrzenie przed horyzontem jest odrzucane
  (ochrona przed look-ahead).
- `learning/calibration.py` — trafność w przedziałach confidence osobno
  dla buy/sell, decay 30 dni. Poniżej 100 dojrzałych decyzji kalibrator
  jest wyłączony (próg 0.55); powyżej może próg tylko podnieść, nigdy
  obniżyć. Limitów ryzyka nie rusza.
- Testy na danych syntetycznych: `.venv/bin/python test_learning.py`

## Następne kroki
- Podpiąć `log_decision`/`mature` pod węzły grafu i raport kalibracji.
- Dodać węzły: pozycje/saldo, zamknięcie pozycji.
- Backtest strategii przed jakimkolwiek mainnetem.

## Szybki start
```bash
pip install -r requirements.txt
python main.py   # demo mock + Jev, dry-run, bez kluczy
```
