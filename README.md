# funding-arbitrage-bot

Exchange-agnostic **funding-rate arbitrage** bot targeting **Hyperliquid** and **RiseX (Risex)**.

Language: **TypeScript** (Node 20+) — interfaces map cleanly to exchange adapters, and Vitest runs the full suite offline with stubbed HTTP.

## Design

```
CLI / service
    ↓
ArbExecutor (scan → risk → open/close)
    ↓
Strategy (edge) + Risk guards
    ↓
ExchangeAdapter port
    ↓
HyperliquidAdapter | RiseXAdapter | MockExchangeAdapter
```

| Layer | Role |
| --- | --- |
| `src/domain` | Types + funding edge / opportunity selection |
| `src/ports` | `ExchangeAdapter` interface (funding, positions, orders, balances, symbol map) |
| `src/adapters` | Hyperliquid + RiseX (+ in-memory mock). Live I/O goes through an injectable `HttpTransport` |
| `src/execution` | Dual-leg open/close orchestration and risk limits |
| `src/config` | Defaults ← JSON file ← env (secrets only from env) |
| `src/cli` | Entrypoint: dry-run, demo, or polling service |

**Strategy:** for each symbol, long the venue with the lowest funding and short the highest. Net edge = gross funding spread − estimated round-trip taker fees. Configurable `minNetEdge`, size, and risk caps. `dryRun` records synthetic positions without placing orders.

## Setup

```bash
npm install
cp .env.example .env   # fill secrets locally — never commit .env
```

Non-secret defaults live in [`config/default.json`](config/default.json). Override with `CONFIG_PATH` or env vars listed in [`.env.example`](.env.example).

## Dry-run / demo

Offline demo with mock venues (no API keys):

```bash
npm run dry-run -- --demo --once
```

Config-driven dry-run against live *reads* would still need credentials; keep `DRY_RUN=true` so orders are not sent:

```bash
npm run dry-run -- --once
```

## Tests

All tests use mock adapters or stubbed `fetch` — **no network**.

```bash
npm test
```

Also available: `npm run typecheck`, `npm run build`.

## Project layout

```
src/
  domain/       types, strategy
  ports/        ExchangeAdapter
  adapters/     hyperliquid, risex, mock, symbol-map
  execution/    risk, executor
  config/       schema + loader
  cli/          main entrypoint
config/default.json
tests/          unit + integration (mocked exchanges)
```
