#!/usr/bin/env python3
"""Filter Hyperliquid tradeXYZ (dex=xyz) HIP-3 markets for Phase 1 paper/sim.

Criteria (ALL required):
  1. growthMode == "enabled" (universe meta field; source: HL metaAndAssetCtxs)
  2. dayNtlVlm > 150_000 USD AND openInterest*markPx > 150_000 USD
  3. Cross-capable: reject marginMode in {noCross, strictIsolated} and onlyIsolated=true
  4. Mapped to RISEx per Phase 0 research (config symbol_map candidates)
  5. HL top-of-book spread < 0.03% (3 bps)   [was 7 bps]
  6. RISEx top-of-book spread < 0.04% (4 bps) [was 7 bps]

Spread formula (both venues):
  mid = (best_bid + best_ask) / 2
  spread_frac = (best_ask - best_bid) / mid
  spread_bps = spread_frac * 10_000
  require HL spread_frac < 0.0003 ; RISEx spread_frac < 0.0004

Writes JSON audit (with snapshot UTC timestamp) + PASS/EXCLUDE tables.
Does not invent missing fields.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from funding_arb.adapters.http_util import http_json  # noqa: E402

VOL_MIN_USD = 150_000.0
OI_MIN_USD = 150_000.0
HL_SPREAD_MAX_FRAC = 0.0003  # 0.03% = 3 bps
RX_SPREAD_MAX_FRAC = 0.0004  # 0.04% = 4 bps
HL_SPREAD_MAX_BPS = HL_SPREAD_MAX_FRAC * 10_000
RX_SPREAD_MAX_BPS = RX_SPREAD_MAX_FRAC * 10_000

# Phase 0 mapped RISEx ↔ xyz: only (no io:/core). QQQ excluded.
CANDIDATES: dict[str, tuple[str, str]] = {
    "CL": ("xyz:CL", "CL/USDC"),
    "BZ": ("xyz:BRENTOIL", "BZ/USDC"),
    "XAU": ("xyz:GOLD", "XAU/USDC"),
    "XAG": ("xyz:SILVER", "XAG/USDC"),
    "SPY": ("xyz:SP500", "SPY/USDC"),
    "EWZ": ("xyz:EWZ", "EWZ/USDC"),
    "KORU": ("xyz:KORU", "KORU/USDC"),
    "DRAM": ("xyz:DRAM", "DRAM/USDC"),
    "AMD": ("xyz:AMD", "AMD/USDC"),
    "AMZN": ("xyz:AMZN", "AMZN/USDC"),
    "ANT": ("xyz:ANT", "ANT/USDC"),
    "ARM": ("xyz:ARM", "ARM/USDC"),
    "CRWV": ("xyz:CRWV", "CRWV/USDC"),
    "HIMS": ("xyz:HIMS", "HIMS/USDC"),
    "HOOD": ("xyz:HOOD", "HOOD/USDC"),
    "LLY": ("xyz:LLY", "LLY/USDC"),
    "MSFT": ("xyz:MSFT", "MSFT/USDC"),
    "MSTR": ("xyz:MSTR", "MSTR/USDC"),
    "ORCL": ("xyz:ORCL", "ORCL/USDC"),
    "PLTR": ("xyz:PLTR", "PLTR/USDC"),
    "QCOM": ("xyz:QCOM", "QCOM/USDC"),
    "SOXL": ("xyz:SOXL", "SOXL/USDC"),
    "SPCX": ("xyz:SPCX", "SPCX/USDC"),
    "TSLA": ("xyz:TSLA", "TSLA/USDC"),
    "AAPL": ("xyz:AAPL", "AAPL/USDC"),
    "CRCL": ("xyz:CRCL", "CRCL/USDC"),
    "GOOGL": ("xyz:GOOGL", "GOOGL/USDC"),
    "INTC": ("xyz:INTC", "INTC/USDC"),
    "META": ("xyz:META", "META/USDC"),
    "MU": ("xyz:MU", "MU/USDC"),
    "NBIS": ("xyz:NBIS", "NBIS/USDC"),
    "NVDA": ("xyz:NVDA", "NVDA/USDC"),
    "SNDK": ("xyz:SNDK", "SNDK/USDC"),
    "SKHYNIX": ("xyz:SKHX", "SKHYNIX/USDC"),
    "TTWO": ("xyz:TTWO", "TTWO/USDC"),
}


def cross_ok(asset: dict) -> tuple[bool, str]:
    mode = asset.get("marginMode")
    only_iso = bool(asset.get("onlyIsolated"))
    if mode in ("noCross", "strictIsolated"):
        return False, f"marginMode={mode} (isolated-only)"
    if only_iso:
        return False, "onlyIsolated=true"
    if mode == "normal" or mode is None:
        return True, f"marginMode={mode!r}, onlyIsolated={only_iso}"
    return False, f"unknown marginMode={mode!r} [CHƯA XÁC MINH]"


def tob_spread(bid: float, ask: float) -> tuple[float, float, float]:
    """Return (mid, spread_frac, spread_bps). Formula: (ask-bid)/mid."""
    mid = (bid + ask) / 2.0
    if mid <= 0:
        return mid, float("inf"), float("inf")
    frac = (ask - bid) / mid
    return mid, frac, frac * 10_000


def hl_l2_spread(coin: str) -> dict:
    book = http_json(
        "https://api.hyperliquid.xyz/info",
        method="POST",
        body={"type": "l2Book", "coin": coin},
    )
    bids, asks = book["levels"][0], book["levels"][1]
    bid, ask = float(bids[0]["px"]), float(asks[0]["px"])
    mid, frac, bps = tob_spread(bid, ask)
    return {
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread_frac": frac,
        "spread_bps": bps,
        "book_time_ms": book.get("time"),
    }


def rx_l2_spread(market_id: str) -> dict:
    payload = http_json(f"https://api.rise.trade/v1/orderbook?market_id={market_id}")
    data = payload["data"]
    bid = float(data["bids"][0]["price"])
    ask = float(data["asks"][0]["price"])
    mid, frac, bps = tob_spread(bid, ask)
    return {
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread_frac": frac,
        "spread_bps": bps,
        "market_id": market_id,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/xyz_tight_spread_filter_audit.json")
    args = ap.parse_args()

    snapshot_utc = datetime.now(timezone.utc).isoformat()

    dexs = http_json("https://api.hyperliquid.xyz/info", method="POST", body={"type": "perpDexs"})
    xyz_meta = next((d for d in dexs if d and d.get("name") == "xyz"), None)
    data = http_json(
        "https://api.hyperliquid.xyz/info",
        method="POST",
        body={"type": "metaAndAssetCtxs", "dex": "xyz"},
    )
    universe, ctxs = data[0]["universe"], data[1]
    by_name = {a["name"]: (a, c) for a, c in zip(universe, ctxs)}

    # RISEx markets name → id
    rx_markets = http_json("https://api.rise.trade/v1/markets")["data"]["markets"]
    rx_id_by_name = {m["config"]["name"]: str(m["market_id"]) for m in rx_markets if m.get("active", True)}

    passed = []
    excluded = []
    for canonical, (hl, rx) in sorted(CANDIDATES.items()):
        if hl not in by_name:
            excluded.append(
                {
                    "canonical": canonical,
                    "hl": hl,
                    "risex": rx,
                    "reasons": ["missing from xyz metaAndAssetCtxs"],
                }
            )
            continue
        asset, ctx = by_name[hl]
        growth = asset.get("growthMode")
        growth_ok = growth == "enabled"
        mark = float(ctx.get("markPx") or 0)
        oi_coins = float(ctx.get("openInterest") or 0)
        oi_usd = oi_coins * mark
        vol = float(ctx.get("dayNtlVlm") or 0)
        vol_ok = vol > VOL_MIN_USD
        oi_ok = oi_usd > OI_MIN_USD
        c_ok, c_reason = cross_ok(asset)

        reasons = []
        if not growth_ok:
            reasons.append(f"growthMode={growth!r} (need 'enabled')")
        if not vol_ok:
            reasons.append(f"dayNtlVlm={vol:.0f} USD <= {VOL_MIN_USD:.0f}")
        if not oi_ok:
            reasons.append(f"OI_usd={oi_usd:.0f} (coins*mark) <= {OI_MIN_USD:.0f}")
        if not c_ok:
            reasons.append(c_reason)

        hl_spr: dict | None = None
        rx_spr: dict | None = None
        # Fetch TOB for every mapped HL asset (audit). Spread gate only binds when prior filters pass.
        try:
            hl_spr = hl_l2_spread(hl)
        except Exception as e:
            reasons.append(f"HL l2Book error: {e}")
        try:
            mid = rx_id_by_name.get(rx)
            if mid is None:
                reasons.append(f"RISEx market missing: {rx}")
            else:
                rx_spr = rx_l2_spread(mid)
        except Exception as e:
            reasons.append(f"RISEx orderbook error: {e}")

        if hl_spr is not None:
            if hl_spr["spread_frac"] >= HL_SPREAD_MAX_FRAC:
                reasons.append(
                    f"HL spread={hl_spr['spread_bps']:.3f} bps >= {HL_SPREAD_MAX_BPS:.0f} "
                    f"((ask-bid)/mid; bid={hl_spr['bid']} ask={hl_spr['ask']})"
                )
        if rx_spr is not None:
            if rx_spr["spread_frac"] >= RX_SPREAD_MAX_FRAC:
                reasons.append(
                    f"RX spread={rx_spr['spread_bps']:.3f} bps >= {RX_SPREAD_MAX_BPS:.0f} "
                    f"((ask-bid)/mid; bid={rx_spr['bid']} ask={rx_spr['ask']})"
                )

        # Deduplicate reasons while preserving order
        seen = set()
        uniq = []
        for r in reasons:
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        reasons = uniq

        row = {
            "canonical": canonical,
            "hl": hl,
            "risex": rx,
            "growthMode": growth,
            "marginMode": asset.get("marginMode"),
            "onlyIsolated": asset.get("onlyIsolated"),
            "dayNtlVlm_usd": vol,
            "openInterest_coins": oi_coins,
            "openInterest_usd": oi_usd,
            "markPx": mark,
            "cross_reason": c_reason,
            "hl_tob": hl_spr,
            "rx_tob": rx_spr,
            "passed": not reasons,
            "reasons": reasons,
        }
        if reasons:
            excluded.append(row)
        else:
            passed.append(row)

    audit = {
        "snapshot_utc": snapshot_utc,
        "dex": {
            "name": "xyz",
            "fullName": (xyz_meta or {}).get("fullName"),
            "note": "User tradexyz ≡ HL dex xyz (Phase 0: XYZ / tradeXYZ)",
            "source": "POST /info type=perpDexs + metaAndAssetCtxs dex=xyz + l2Book; RISEx GET /v1/orderbook",
        },
        "spread_formula": {
            "definition": "spread_frac = (best_ask - best_bid) / mid; mid = (best_bid + best_ask) / 2",
            "bps": "spread_bps = spread_frac * 10000",
            "threshold_hl": f"require HL spread_frac < {HL_SPREAD_MAX_FRAC} (i.e. spread_bps < {HL_SPREAD_MAX_BPS})",
            "threshold_rx": f"require RX spread_frac < {RX_SPREAD_MAX_FRAC} (i.e. spread_bps < {RX_SPREAD_MAX_BPS})",
            "both_venues": True,
        },
        "units": {
            "dayNtlVlm": "USD notional 24h volume (HL assetCtx field)",
            "openInterest": "base-coin units; OI_usd = openInterest * markPx",
            "thresholds": {
                "volume_usd_gt": VOL_MIN_USD,
                "oi_usd_gt": OI_MIN_USD,
                "hl_spread_frac_lt": HL_SPREAD_MAX_FRAC,
                "hl_spread_bps_lt": HL_SPREAD_MAX_BPS,
                "rx_spread_frac_lt": RX_SPREAD_MAX_FRAC,
                "rx_spread_bps_lt": RX_SPREAD_MAX_BPS,
            },
        },
        "field_notes": {
            "growthMode": "Present on HIP-3 universe entries; require exact string 'enabled'. Absent/null fails.",
            "marginMode": (
                "Docs: normal=cross allowed; noCross/strictIsolated=isolated-only. "
                "Live xyz passers often omit marginMode with onlyIsolated unset/false — "
                "treated as cross-capable."
            ),
            "onlyIsolated": "Deprecated companion to marginMode; true ⇒ reject.",
            "spread": "Live top-of-book snapshot only — not time-averaged. Persistence [CHƯA XÁC MINH].",
        },
        "passed": passed,
        "excluded": excluded,
        "qqq": "Excluded — no valid HL 1:1 map (Phase 0 §3.5)",
        "io_dex": "Not used — filter is xyz-only",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(audit, indent=2))
    print(f"snapshot_utc={snapshot_utc}")
    print(f"PASSED ({len(passed)}):")
    for r in sorted(passed, key=lambda x: -x["dayNtlVlm_usd"]):
        hs = r["hl_tob"]["spread_bps"] if r.get("hl_tob") else None
        rs = r["rx_tob"]["spread_bps"] if r.get("rx_tob") else None
        print(
            f"  {r['canonical']:10} {r['hl']:16} vol={r['dayNtlVlm_usd']:.0f} "
            f"oi_usd={r['openInterest_usd']:.0f} hl_spr={hs:.3f}bps rx_spr={rs:.3f}bps"
        )
    print(f"\nEXCLUDED ({len(excluded)}):")
    for r in excluded:
        print(f"  {r['canonical']:10} {r.get('hl','?'):16} | {'; '.join(r['reasons'])}")
    spread_only = [
        r
        for r in excluded
        if r.get("reasons")
        and all(("spread" in x.lower() or x.startswith("HL spread") or x.startswith("RX spread")) for x in r["reasons"])
        or (
            r.get("hl_tob")
            and r.get("rx_tob")
            and any("spread" in x.lower() for x in r.get("reasons", []))
            and not any(
                k in " ".join(r.get("reasons", [])).lower()
                for k in ("growth", "nocross", "isolated", "dayntl", "oi_usd", "missing")
            )
        )
    ]
    # Clearer: exclusions where ONLY failure is spread (passed growth/vol/oi/cross)
    print("\nEXCLUDED for SPREAD only (passed growth/vol/OI/cross):")
    for r in excluded:
        rsns = r.get("reasons") or []
        non_spread = [x for x in rsns if "spread" not in x.lower()]
        spread_rsns = [x for x in rsns if "spread" in x.lower()]
        if spread_rsns and not non_spread:
            print(f"  {r['canonical']:10} | {'; '.join(spread_rsns)}")
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
