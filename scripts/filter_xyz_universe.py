#!/usr/bin/env python3
"""Filter Hyperliquid tradeXYZ (dex=xyz) HIP-3 markets for Phase 1 paper/sim.

Criteria (ALL required):
  1. growthMode == "enabled" (universe meta field; source: HL metaAndAssetCtxs)
  2. dayNtlVlm > 150_000 USD AND openInterest*markPx > 150_000 USD
  3. Cross-capable: reject marginMode in {noCross, strictIsolated} and onlyIsolated=true
  4. Mapped to RISEx per Phase 0 research (config symbol_map candidates)

Writes JSON audit + prints PASS/EXCLUDE tables. Does not invent missing fields.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from funding_arb.adapters.http_util import http_json  # noqa: E402

VOL_MIN_USD = 150_000.0
OI_MIN_USD = 150_000.0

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
    # Docs: strictIsolated / noCross = isolated-only; normal = cross allowed.
    # Live xyz liquid names often omit marginMode and onlyIsolated — treat as cross-capable
    # when not flagged isolated (same shape as HL docs non-isolated examples).
    if mode in ("noCross", "strictIsolated"):
        return False, f"marginMode={mode} (isolated-only)"
    if only_iso:
        return False, "onlyIsolated=true"
    if mode == "normal" or mode is None:
        return True, f"marginMode={mode!r}, onlyIsolated={only_iso}"
    return False, f"unknown marginMode={mode!r} [CHƯA XÁC MINH]"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/xyz_filter_audit.json")
    args = ap.parse_args()

    dexs = http_json("https://api.hyperliquid.xyz/info", method="POST", body={"type": "perpDexs"})
    xyz_meta = next((d for d in dexs if d and d.get("name") == "xyz"), None)
    data = http_json(
        "https://api.hyperliquid.xyz/info",
        method="POST",
        body={"type": "metaAndAssetCtxs", "dex": "xyz"},
    )
    universe, ctxs = data[0]["universe"], data[1]
    by_name = {a["name"]: (a, c) for a, c in zip(universe, ctxs)}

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
            "passed": not reasons,
            "reasons": reasons,
        }
        if reasons:
            excluded.append(row)
        else:
            passed.append(row)

    audit = {
        "dex": {
            "name": "xyz",
            "fullName": (xyz_meta or {}).get("fullName"),
            "note": "User tradexyz ≡ HL dex xyz (Phase 0: XYZ / tradeXYZ)",
            "source": "POST /info type=perpDexs + metaAndAssetCtxs dex=xyz",
        },
        "units": {
            "dayNtlVlm": "USD notional 24h volume (HL assetCtx field)",
            "openInterest": "base-coin units; OI_usd = openInterest * markPx",
            "thresholds": {"volume_usd_gt": VOL_MIN_USD, "oi_usd_gt": OI_MIN_USD},
        },
        "field_notes": {
            "growthMode": "Present on HIP-3 universe entries; require exact string 'enabled'. Absent/null fails.",
            "marginMode": (
                "Docs: normal=cross allowed; noCross/strictIsolated=isolated-only. "
                "Live xyz passers often omit marginMode with onlyIsolated unset/false — "
                "treated as cross-capable. Explicit normal not always populated."
            ),
            "onlyIsolated": "Deprecated companion to marginMode; true ⇒ reject.",
        },
        "passed": passed,
        "excluded": excluded,
        "qqq": "Excluded — no valid HL 1:1 map (Phase 0 §3.5)",
        "io_dex": "Not used — filter is xyz-only",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(audit, indent=2))
    print(f"PASSED ({len(passed)}):")
    for r in sorted(passed, key=lambda x: -x["dayNtlVlm_usd"]):
        print(
            f"  {r['canonical']:10} {r['hl']:16} vol={r['dayNtlVlm_usd']:.0f} "
            f"oi_usd={r['openInterest_usd']:.0f} growth={r['growthMode']}"
        )
    print(f"\nEXCLUDED ({len(excluded)}):")
    for r in excluded:
        print(f"  {r['canonical']:10} {r.get('hl','?'):16} | {'; '.join(r['reasons'])}")
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
