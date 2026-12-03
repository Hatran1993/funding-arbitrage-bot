"""Multi-day paper simulation engine."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from funding_arb.accounting.ledger import Ledger
from funding_arb.accounting.metrics import Metrics, build_metrics
from funding_arb.adapters.hyperliquid import HyperliquidAdapter
from funding_arb.adapters.risex import RisexAdapter
from funding_arb.execution.dual_leg import DualLegSimulator
from funding_arb.sim.replay_data import ReplayFrame, load_or_fetch
from funding_arb.strategy.edge import estimate_edge
from funding_arb.strategy.risk import RiskGuard
from funding_arb.strategy.rules import FundingArbStrategy
from funding_arb.strategy.trade_window import action_ts_ms
from funding_arb.types import IntentKind


class SimEngine:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.rng = random.Random(int(cfg["sim"]["seed"]))
        equity = float(cfg["sim"]["starting_equity_usd"]) / 2.0
        ex = cfg["execution"]
        hl_map = {c: cfg["symbol_map"][c]["hyperliquid"] for c in cfg["universe"]}
        rx_map = {c: cfg["symbol_map"][c]["risex"] for c in cfg["universe"]}
        hf = cfg["venues"]["hyperliquid"]["fees"]
        rf = cfg["venues"]["risex"]["fees"]

        def rng_float() -> float:
            return self.rng.random()

        self.hl = HyperliquidAdapter(
            info_url=cfg["venues"]["hyperliquid"]["info_url"],
            symbol_map=hl_map,
            maker_bps=hf["maker_bps"],
            taker_bps=hf["taker_bps"],
            equity_usd=equity,
            maker_fill_prob=float(ex.get("maker_fill_probability", 0.85)),
            taker_fill_prob=float(ex.get("taker_fill_probability", 1.0)),
            rng=rng_float,
            clock_ms=lambda: self._ts_ms,
        )
        self.rx = RisexAdapter(
            rest_url=cfg["venues"]["risex"]["rest_url"],
            symbol_map=rx_map,
            maker_bps=rf["maker_bps"],
            taker_bps=rf["taker_bps"],
            equity_usd=equity,
            maker_fill_prob=float(ex.get("maker_fill_probability", 0.85)),
            taker_fill_prob=float(ex.get("taker_fill_probability", 1.0)),
            rng=rng_float,
            clock_ms=lambda: self._ts_ms,
        )
        self.adapters = {"hyperliquid": self.hl, "risex": self.rx}
        pf = ex["partial_fill"]
        self.executor = DualLegSimulator(
            self.adapters,
            latency_ms=dict(ex["latency_ms"]),
            partial_enabled=bool(pf["enabled"]),
            partial_probability=float(pf["probability"]),
            min_fill_ratio=float(pf["min_fill_ratio"]),
            max_fill_ratio=float(pf["max_fill_ratio"]),
            max_skew_usd=float(ex["max_skew_usd"]),
            max_skew_seconds=float(ex["max_skew_seconds"]),
            rng=self.rng,
        )
        risk_cfg = cfg["risk"]
        equity_total = float(cfg["sim"]["starting_equity_usd"])
        max_lev = float(risk_cfg["max_leverage"])
        # MaxPortfolioNotional = capacity from margin×leverage (strategy §6.1), not current book.
        max_portfolio = float(
            risk_cfg.get("max_portfolio_notional_usd") or (equity_total * max_lev)
        )
        self.risk = RiskGuard(
            max_leverage=max_lev,
            min_margin_buffer_pct=float(risk_cfg["min_margin_buffer_pct"]),
            flatten_on_funding_flip=bool(risk_cfg["flatten_on_funding_flip"]),
            kill_switch_on_venue_down=bool(risk_cfg["kill_switch_on_venue_down"]),
            max_skew_usd=float(ex["max_skew_usd"]),
            max_portfolio_notional_usd=max_portfolio,
            concentration_cap_frac=float(risk_cfg.get("concentration_cap_frac", 0.40)),
            venue_net_dir_gross_cap_frac=float(risk_cfg.get("venue_net_dir_gross_cap_frac", 0.40)),
            venue_balance_min_positions=int(risk_cfg.get("venue_balance_min_positions", 4)),
        )
        self.strategy = FundingArbStrategy(cfg, self.risk)
        self.ledger = Ledger()
        self._ts_ms = 0
        self.oi_time = 0.0
        self.oi_time_by_sym: dict[str, float] = {}
        self.skew_by_sym: dict[str, float] = {}
        self.max_skew = 0.0
        self.skew_events = 0
        self.step_hours = float(cfg["sim"]["step_hours"])

    def run(self) -> Metrics:
        frames_by_sym = load_or_fetch(self.cfg)
        # Merge into global timeline
        timeline: list[tuple[int, str, ReplayFrame]] = []
        for canonical, frames in frames_by_sym.items():
            for fr in frames:
                timeline.append((fr.ts_ms, canonical, fr))
        timeline.sort(key=lambda x: (x[0], x[1]))

        if not timeline:
            raise RuntimeError("No replay frames — cannot run sim")

        hours = 0.0
        last_hour: dict[str, int] = {}
        diff_hist: dict[str, list[float]] = {c: [] for c in self.cfg["universe"]}
        lookback = int(self.cfg["strategy"].get("entry_lookback_hours", 24))

        for ts_ms, canonical, fr in timeline:
            self._ts_ms = ts_ms
            snaps = fr.to_snapshots()
            self.hl.set_snapshot(snaps["hyperliquid"])
            self.rx.set_snapshot(snaps["risex"])

            diff_hist[canonical].append(fr.rx_funding - fr.hl_funding)
            if len(diff_hist[canonical]) > lookback:
                diff_hist[canonical] = diff_hist[canonical][-lookback:]
            # Do not extrapolate a short window to hold_horizon — wait for full lookback.
            if len(diff_hist[canonical]) < lookback:
                mean_diff = 0.0
            else:
                mean_diff = sum(diff_hist[canonical]) / len(diff_hist[canonical])

            # Funding settle once per symbol-hour if position open
            prev = last_hour.get(canonical)
            if prev is not None and ts_ms > prev:
                self._settle_funding(canonical, snaps)
                hours += self.step_hours
                # OI-time on Risex
                rx_pos = self.rx.get_account().positions.get(canonical)
                if rx_pos and abs(rx_pos.size) > 0:
                    oi = abs(rx_pos.size) * snaps["risex"].mid * self.step_hours
                    self.oi_time += oi
                    self.oi_time_by_sym[canonical] = self.oi_time_by_sym.get(canonical, 0.0) + oi
            last_hour[canonical] = ts_ms

            intent = self.strategy.evaluate(
                canonical=canonical,
                snaps=snaps,
                adapters=self.adapters,
                ts_ms=ts_ms,
                step_hours=self.step_hours if prev is not None else 0.0,
                mean_diff_rx_minus_hl=mean_diff,
            )
            # Streaming risk observation (concentration + per-venue NetDir/Gross).
            self.risk.observe_portfolio(self.adapters, list(self.cfg["universe"]))

            if intent.kind in (IntentKind.OPEN, IntentKind.CLOSE, IntentKind.FLATTEN):
                # Stamp fills at the in-window action time (hour buckets → :30 UTC by default).
                self._ts_ms = action_ts_ms(ts_ms, self.strategy.trade_window)
                # For close/flatten, size from live account positions
                if intent.kind in (IntentKind.CLOSE, IntentKind.FLATTEN):
                    intent = self._resize_from_account(intent)

                result = self.executor.execute(intent)
                mid_by_venue = {
                    "hyperliquid": snaps["hyperliquid"].mid,
                    "risex": snaps["risex"].mid,
                }
                self.ledger.record_fills(result.fills, kind=intent.kind, mid_by_venue=mid_by_venue)
                self.max_skew = max(self.max_skew, abs(result.skew_usd))
                self.skew_by_sym[canonical] = max(self.skew_by_sym.get(canonical, 0.0), abs(result.skew_usd))
                if result.skew_usd > 0:
                    self.skew_events += 1

                if intent.kind is IntentKind.OPEN:
                    both_open = self._both_legs_open(canonical)
                    if result.hedged and not result.flattened and both_open:
                        edge = estimate_edge(
                            canonical=canonical,
                            hl=snaps["hyperliquid"],
                            rx=snaps["risex"],
                            hl_fees=self.hl.fee_schedule(),
                            rx_fees=self.rx.fee_schedule(),
                            hold_hours=float(self.cfg["strategy"]["hold_horizon_hours"]),
                            epsilon_bps=float(self.cfg["strategy"]["epsilon_bps"]),
                            basis_buffer_bps=float(self.cfg["strategy"]["basis_buffer_bps"]),
                            prefer_maker=bool(self.cfg["strategy"]["prefer_maker"]),
                            notional_usd=float(self.cfg["strategy"]["target_notional_usd"]),
                            min_edge_fallback_bps=self.cfg["strategy"]["min_edge_fallback_bps"].get(canonical),
                            mean_diff_rx_minus_hl=mean_diff,
                        )
                        rx_pos = self.rx.get_account().positions.get(canonical)
                        size = abs(rx_pos.size) if rx_pos else 0.0
                        self.strategy.on_opened(intent, edge, self._ts_ms, size)
                    else:
                        # Abort incomplete / skewed open — flatten residual; do not count as strategy cycle.
                        abort = self._resize_from_account(
                            self.strategy.risk.flatten_intent(canonical, self.adapters, False)
                        )
                        if abort.legs:
                            abort_res = self.executor.execute(abort)
                            self.ledger.record_fills(
                                abort_res.fills, kind=IntentKind.FLATTEN, mid_by_venue=mid_by_venue
                            )
                        self.ledger.discard_open_cycle(canonical)

                if intent.kind in (IntentKind.CLOSE, IntentKind.FLATTEN):
                    basis = self._realize_basis(canonical, snaps)
                    self.ledger.close_cycle(canonical, basis, ts_ms)
                    self.strategy.on_closed(canonical)

            self.ledger.mark_equity(ts_ms)

        # Force-close any leftovers at end for clean cycle accounting
        for canonical in list(self.strategy.state.open):
            fr = frames_by_sym[canonical][-1]
            snaps = fr.to_snapshots()
            self.hl.set_snapshot(snaps["hyperliquid"])
            self.rx.set_snapshot(snaps["risex"])
            self._ts_ms = fr.ts_ms
            intent = self.strategy._close_intent(self.strategy.state.open[canonical], reason="sim end flatten")
            intent = self._resize_from_account(intent)
            result = self.executor.execute(intent)
            mid_by_venue = {
                "hyperliquid": snaps["hyperliquid"].mid,
                "risex": snaps["risex"].mid,
            }
            self.ledger.record_fills(result.fills, kind=IntentKind.CLOSE, mid_by_venue=mid_by_venue)
            basis = self._realize_basis(canonical, snaps)
            self.ledger.close_cycle(canonical, basis, fr.ts_ms)
            self.strategy.on_closed(canonical)
            self.ledger.mark_equity(fr.ts_ms)

        n_syms = max(len(frames_by_sym), 1)
        metrics = build_metrics(
            self.ledger,
            oi_time_usd_hours=self.oi_time,
            max_abs_skew_usd=self.max_skew,
            skew_events=self.skew_events,
            rejected_gate=self.strategy.state.rejected_gate,
            rejected_for_points=self.strategy.state.rejected_for_points,
            hours_simulated=hours / n_syms,
            cohorts_cfg=self.cfg.get("cohorts"),
            oi_time_by_sym=self.oi_time_by_sym,
            skew_by_sym=self.skew_by_sym,
            rejected_by_sym=self.strategy.state.rejected_by_sym,
        )
        # Annotate losing cycles: none should be "for points" (gate rejected those)
        if metrics.losing_cycles > 0:
            metrics.notes.append(
                f"{metrics.losing_cycles} cycle(s) ended Net≤0 after gated entry "
                "(adverse funding/basis/fees) — not opened for points."
            )
        metrics.notes.append(f"Symbols with replay frames: {sorted(frames_by_sym)}")
        tw = self.strategy.trade_window
        if tw.enabled:
            metrics.notes.append(
                f"Trade window UTC minutes [{tw.minute_start_inclusive:02d},{tw.minute_end_inclusive:02d}] "
                f"(hourly sim action :{tw.hourly_sim_action_minute:02d}); "
                f"deferred open/close/flatten decisions={self.strategy.state.rejected_trade_window}"
            )
        eb = self.strategy.entry_basis
        if eb.enabled:
            metrics.notes.append(
                f"Entry basis gate: (short_unit-long_unit)/mid >= {eb.min_frac} "
                f"({eb.min_bps:.1f} bps); blocked OPEN count={self.strategy.state.rejected_entry_basis}"
            )
        st = self.strategy.state
        metrics.notes.append(
            f"Rotate={'ON' if self.strategy.rotate_enabled else 'OFF'}: "
            f"signaled={st.rotates_signaled} "
            f"rejected_gate={st.rotates_rejected_gate} "
            f"rejected_budget={st.rotates_rejected_budget} "
            f"(Net PnL hard — no farm-at-loss)"
        )
        rs = self.risk.snapshot_stats()
        metrics.notes.append(
            "Risk Guard §6.1–6.2: "
            f"MaxPortfolioNotional={rs['max_portfolio_notional_usd']:.0f}; "
            f"concentration_cap={rs['concentration_cap_frac']:.0%} "
            f"(max_pos={rs['max_position_notional_usd']:.0f}); "
            f"venue_|NetDir|/Gross_cap={rs['venue_net_dir_gross_cap_frac']:.0%} "
            f"(enforce iff open_positions>={rs['venue_balance_min_positions']}); "
            f"veto_concentration={rs['veto_concentration']} "
            f"veto_venue_balance={rs['veto_venue_balance']} "
            f"breach_conc_obs={rs['breach_concentration_obs']} "
            f"breach_venue_obs={rs['breach_venue_balance_obs']} "
            f"max_conc_frac={rs['max_concentration_frac']:.4f} "
            f"max_venue_|NetDir|/Gross={rs['max_venue_net_dir_gross']:.4f}"
        )
        return metrics

    def _resize_from_account(self, intent):
        from funding_arb.types import Side, TargetLeg

        legs = []
        for vid, adapter in self.adapters.items():
            pos = adapter.get_account().positions.get(intent.canonical)
            if pos is None or abs(pos.size) < 1e-12:
                continue
            legs.append(
                TargetLeg(
                    venue=vid,
                    canonical=intent.canonical,
                    side=Side.SELL if pos.size > 0 else Side.BUY,
                    size=abs(pos.size),
                    prefer_maker=False,
                )
            )
        intent.legs = legs
        return intent

    def _both_legs_open(self, canonical: str) -> bool:
        notionals = []
        signed = []
        for vid, adapter in self.adapters.items():
            pos = adapter.get_account().positions.get(canonical)
            if pos is None or abs(pos.size) < 1e-12:
                return False
            # Prefer snapshot mid if present
            mid = pos.entry_price
            snap = getattr(adapter, "_snapshot_override", {}).get(canonical)
            if snap is not None:
                mid = snap.mid
            notionals.append(abs(pos.size) * mid)
            signed.append(pos.size)
        if len(notionals) != 2:
            return False
        if signed[0] * signed[1] >= 0:
            return False
        # Equal USD notional within 15% (handles SPY 10× scale via per-venue sizing)
        return abs(notionals[0] - notionals[1]) / max(notionals[0], notionals[1]) < 0.15

    def _settle_funding(self, canonical: str, snaps: dict) -> None:
        hl_pos = self.hl.get_account().positions.get(canonical)
        rx_pos = self.rx.get_account().positions.get(canonical)
        hl_size = hl_pos.size if hl_pos else 0.0
        rx_size = rx_pos.size if rx_pos else 0.0
        if abs(hl_size) < 1e-16 and abs(rx_size) < 1e-16:
            return
        self.ledger.apply_funding(
            canonical=canonical,
            hl_rate=snaps["hyperliquid"].funding.rate_hourly,
            rx_rate=snaps["risex"].funding.rate_hourly,
            hl_size=hl_size,
            rx_size=rx_size,
            hl_index=snaps["hyperliquid"].index,
            rx_index=snaps["risex"].index,
        )

    def _realize_basis(self, canonical: str, snaps: dict) -> float:
        # Use entry from positions before close fills drain them — call before close ideally.
        # After close, positions may be flat; basis already partly in fill prices vs mid via slippage.
        # Approximate remaining mark-to-market as 0 post-close.
        return 0.0

    def _pnl_breakdown(self) -> dict[str, Any]:
        """Fill-level fee / slippage / funding attribution for post-sim reports."""
        from collections import defaultdict

        hf = self.cfg["venues"]["hyperliquid"]["fees"]
        rf = self.cfg["venues"]["risex"]["fees"]
        fee_rows: list[dict[str, Any]] = []
        by_venue: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        by_maker = {"maker_fees_usd": 0.0, "taker_fees_usd": 0.0, "maker_fills": 0, "taker_fills": 0}
        by_sym_fees: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

        for f in self.ledger.fills:
            row = {
                "venue": f.venue,
                "canonical": f.canonical,
                "side": f.side.value,
                "size": f.size,
                "price": f.price,
                "notional_usd": abs(f.size * f.price),
                "fee_usd": f.fee_usd,
                "is_maker": f.is_maker,
                "ts_ms": f.ts_ms,
            }
            fee_rows.append(row)
            key = "maker" if f.is_maker else "taker"
            by_venue[f.venue][f"{key}_fees_usd"] += f.fee_usd
            by_venue[f.venue][f"{key}_fills"] += 1
            by_venue[f.venue]["fees_usd"] += f.fee_usd
            by_venue[f.venue]["notional_usd"] += abs(f.size * f.price)
            by_maker[f"{key}_fees_usd"] += f.fee_usd
            by_maker[f"{key}_fills"] += 1
            by_sym_fees[f.canonical]["fees_usd"] += f.fee_usd
            by_sym_fees[f.canonical][f"{f.venue}_{key}_fees_usd"] += f.fee_usd

        cycles_out = []
        fund_hl = fund_rx = fees = slip = basis = net = 0.0
        by_sym: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for c in self.ledger.cycles:
            cycles_out.append(
                {
                    "canonical": c.canonical,
                    "net_usd": c.net_usd,
                    "funding_usd": c.funding_usd,
                    "hl_funding_usd": c.hl_funding_usd,
                    "rx_funding_usd": c.rx_funding_usd,
                    "fees_usd": c.fees_usd,
                    "slippage_usd": c.slippage_usd,
                    "basis_usd": c.basis_usd,
                    "opened_ts_ms": c.opened_ts_ms,
                    "closed_ts_ms": c.closed_ts_ms,
                    "hold_hours": ((c.closed_ts_ms or c.opened_ts_ms) - c.opened_ts_ms) / 3_600_000.0,
                }
            )
            fund_hl += c.hl_funding_usd
            fund_rx += c.rx_funding_usd
            fees += c.fees_usd
            slip += c.slippage_usd
            basis += c.basis_usd
            net += c.net_usd
            s = by_sym[c.canonical]
            s["net_usd"] += c.net_usd
            s["funding_usd"] += c.funding_usd
            s["hl_funding_usd"] += c.hl_funding_usd
            s["rx_funding_usd"] += c.rx_funding_usd
            s["fees_usd"] += c.fees_usd
            s["slippage_usd"] += c.slippage_usd
            s["basis_usd"] += c.basis_usd
            s["cycles"] += 1
            if c.net_usd > 0:
                s["winning_cycles"] += 1
            elif c.net_usd < 0:
                s["losing_cycles"] += 1

        aborted_fees = self.ledger.aborted_fees_usd
        aborted_slip = self.ledger.aborted_slippage_usd
        return {
            "fee_schedule": {
                "hyperliquid": {
                    "maker_bps": hf["maker_bps"],
                    "taker_bps": hf["taker_bps"],
                    "note": "HIP-3 growth mode Tier 0 (deployerFeeScale=1)",
                },
                "risex": {"maker_bps": rf["maker_bps"], "taker_bps": rf["taker_bps"]},
            },
            "totals": {
                "cash_net_pnl_usd": self.ledger.net_pnl_usd,
                "closed_cycle_net_usd": net,
                "closed_cycle_funding_usd": fund_hl + fund_rx,
                "closed_cycle_hl_funding_usd": fund_hl,
                "closed_cycle_rx_funding_usd": fund_rx,
                "closed_cycle_fees_usd": fees,
                "closed_cycle_slippage_usd": slip,
                "closed_cycle_basis_usd": basis,
                "aborted_open_count": self.ledger.aborted_open_count,
                "aborted_fees_usd": aborted_fees,
                "aborted_slippage_usd": aborted_slip,
                "identity_check_usd": net - aborted_fees - aborted_slip,
                # net - aborted = cash if basis/funding only on cycles; aborted already in cash as -fees-slip
                "cash_vs_parts_usd": self.ledger.net_pnl_usd - (net - aborted_fees - aborted_slip),
            },
            "fees_by_venue": {vid: dict(v) for vid, v in by_venue.items()},
            "fees_maker_taker": by_maker,
            "fees_by_symbol": {k: dict(v) for k, v in sorted(by_sym_fees.items())},
            "per_symbol": {k: dict(v) for k, v in sorted(by_sym.items())},
            "cycles": cycles_out,
            "fill_count": len(fee_rows),
            "fills": fee_rows,
        }

    def write_report(self, metrics: Metrics, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "sim_metrics.json"
        payload = {
            "config_path": self.cfg.get("_config_path"),
            "universe": self.cfg["universe"],
            "cohorts": self.cfg.get("cohorts"),
            "rotate_enabled": self.cfg["strategy"]["rotate"]["enabled"],
            "epsilon_bps": self.cfg["strategy"]["epsilon_bps"],
            "metrics": metrics.to_dict(),
            "cycles": [
                {
                    "canonical": c.canonical,
                    "net_usd": c.net_usd,
                    "funding_usd": c.funding_usd,
                    "hl_funding_usd": c.hl_funding_usd,
                    "rx_funding_usd": c.rx_funding_usd,
                    "fees_usd": c.fees_usd,
                    "slippage_usd": c.slippage_usd,
                    "basis_usd": c.basis_usd,
                    "opened_ts_ms": c.opened_ts_ms,
                    "closed_ts_ms": c.closed_ts_ms,
                }
                for c in self.ledger.cycles
            ],
            "pnl_breakdown": self._pnl_breakdown(),
            "risk_stats": self.risk.snapshot_stats(),
        }
        path.write_text(json.dumps(payload, indent=2))
        breakdown_path = out_dir / "pnl_breakdown.json"
        breakdown_path.write_text(json.dumps(payload["pnl_breakdown"], indent=2))
        return path
