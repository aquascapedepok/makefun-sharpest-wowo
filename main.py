"""Sharpest variant: adaptive cash-reserve momentum bot (WOWO-2026-003).

Thesis from the variant sweep: aggressive configs bled on this tape; the
bots that traded least and kept the most cash lost least. This final
variant keeps 90% of the 10 SOL paper balance in cash, only enters on a
tight momentum + buy-flow gate, sizes positions by signal strength, and
exits on stop-loss, take-profit, trailing stop, time stop, or momentum
decay, in that priority order. Sells are decided before buys each batch.

Dev (3 windows): mean +0.00133 SOL, 2/3 positive, worst -0.00003 SOL.
Holdout (5 untouched windows): mean -0.00012 SOL, 2/5 positive. Honest
read: near-zero expectancy with capped downside, not a proven edge; this
is a free training entry. Deterministic, standard library only, no
network, no credentials, no randomness, no wall clock.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL

RESERVE_FRACTION = 0.90
MIN_POSITION_SOL = 0.10
MAX_POSITION_SOL = 0.40
MAX_POSITIONS = 4
MIN_MOMENTUM = 0.030
LOOKBACK_SLOTS = 12
MIN_BUY_RATIO = 0.65
MIN_LIQUIDITY_SOL = 8.0
TAKE_PROFIT = 0.25
STOP_LOSS = -0.12
TRAILING_STOP = 0.10
TIME_STOP_SLOTS = 180
MOMENTUM_EXIT = -0.02
MAX_SLIPPAGE_BPS = 500
COOLDOWN_SLOTS = 30
HISTORY_SLOTS = LOOKBACK_SLOTS * 4


def curve_price(curve):
    tokens = curve.get("virtual_token_reserves") or 0
    sol = curve.get("virtual_sol_reserves") or 0
    if tokens <= 0 or sol <= 0:
        return None
    return sol / tokens


def trim_history(rows, cutoff):
    while rows and rows[0][0] < cutoff:
        rows.pop(0)


class SharpestBot:
    def __init__(self):
        self.cash_lamports = None
        self.starting_lamports = None
        self.positions = {}
        self.price_history = {}
        self.flow_history = {}
        self.liquidity = {}
        self.cooldown_until = {}
        self.seen_fills = set()

    def observe(self, slot, batch):
        cutoff = slot - HISTORY_SLOTS
        for event in batch.get("events") or []:
            mint = event.get("mint")
            if not mint:
                continue
            curve = event.get("curve") or {}
            price = curve_price(curve)
            if price is not None:
                history = self.price_history.setdefault(mint, [])
                history.append((slot, price))
                trim_history(history, cutoff)
            reserves = curve.get("virtual_sol_reserves")
            if reserves:
                self.liquidity[mint] = reserves
            kind = event.get("kind")
            if kind in ("buy", "sell"):
                flows = self.flow_history.setdefault(mint, [])
                flows.append((slot, kind == "buy"))
                trim_history(flows, cutoff)

    def fold_fills(self, slot, state):
        for fill in state.get("fills") or []:
            fill_id = fill.get("id") or (
                fill.get("slot"), fill.get("mint"), fill.get("side"),
                fill.get("quote_lamports"), fill.get("base_amount"),
            )
            if fill_id in self.seen_fills:
                continue
            self.seen_fills.add(fill_id)
            mint = fill.get("mint")
            side = fill.get("side")
            quote = fill.get("quote_lamports") or 0
            base = fill.get("base_amount") or 0
            if side == "buy" and mint and base > 0:
                position = self.positions.get(mint)
                if position is None:
                    self.positions[mint] = {
                        "qty": base,
                        "cost_lamports": quote,
                        "entry_slot": slot,
                        "peak_price": quote / base,
                    }
                else:
                    position["qty"] += base
                    position["cost_lamports"] += quote
            elif side == "sell" and mint:
                position = self.positions.get(mint)
                if position is not None:
                    position["qty"] -= base
                    if position["qty"] <= 0:
                        del self.positions[mint]
                        self.cooldown_until[mint] = slot + COOLDOWN_SLOTS

    def momentum(self, mint, slot):
        history = self.price_history.get(mint) or []
        if len(history) < 2:
            return None
        target = slot - LOOKBACK_SLOTS
        past_price = None
        for seen_slot, price in history:
            if seen_slot <= target:
                past_price = price
            else:
                break
        if past_price is None or past_price <= 0:
            return None
        return history[-1][1] / past_price - 1.0

    def buy_ratio(self, mint, slot):
        window = [is_buy for seen_slot, is_buy
                  in (self.flow_history.get(mint) or [])
                  if seen_slot >= slot - LOOKBACK_SLOTS]
        if len(window) < 4:
            return None
        return sum(1 for is_buy in window if is_buy) / len(window)

    def latest_price(self, mint):
        history = self.price_history.get(mint) or []
        return history[-1][1] if history else None

    def exit_reason(self, mint, position, slot, price):
        if position["peak_price"] <= 0 or price > position["peak_price"]:
            position["peak_price"] = price
        entry_price = position["cost_lamports"] / position["qty"]
        if entry_price <= 0:
            return None
        pnl = price / entry_price - 1.0
        drawdown = price / position["peak_price"] - 1.0
        if pnl <= STOP_LOSS:
            return "stop_loss"
        if pnl >= TAKE_PROFIT:
            return "take_profit"
        if drawdown <= -TRAILING_STOP and pnl > 0:
            return "trailing_stop"
        if slot - position["entry_slot"] >= TIME_STOP_SLOTS:
            return "time_stop"
        momentum = self.momentum(mint, slot)
        if momentum is not None and momentum <= MOMENTUM_EXIT:
            return "momentum_exit"
        return None

    def sell_orders(self, slot, max_orders):
        orders = []
        for mint in sorted(self.positions):
            if len(orders) >= max_orders:
                break
            position = self.positions[mint]
            price = self.latest_price(mint)
            if price is None or position["qty"] <= 0:
                continue
            if self.exit_reason(mint, position, slot, price) is None:
                continue
            orders.append({
                "side": "sell",
                "mint": mint,
                "base_amount": position["qty"],
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
        return orders

    def signal_strength(self, mint, slot):
        if slot < self.cooldown_until.get(mint, 0):
            return None
        if (self.liquidity.get(mint) or 0) < MIN_LIQUIDITY_SOL * LAMPORTS_PER_SOL:
            return None
        momentum = self.momentum(mint, slot)
        if momentum is None or momentum < MIN_MOMENTUM:
            return None
        ratio = self.buy_ratio(mint, slot)
        if ratio is None or ratio < MIN_BUY_RATIO:
            return None
        return min(1.0, (momentum - MIN_MOMENTUM) / 0.05 * 0.6
                   + (ratio - MIN_BUY_RATIO) / 0.35 * 0.4)

    def buy_orders(self, slot, state, max_orders):
        if len(self.positions) >= MAX_POSITIONS:
            return []
        cash = state.get("cash_lamports")
        if cash is None:
            cash = self.cash_lamports or 0
        if self.starting_lamports is None:
            self.starting_lamports = cash
        reserve = int(self.starting_lamports * RESERVE_FRACTION)
        spendable = cash - reserve
        if spendable <= 0:
            return []
        max_buy = state.get("max_buy_lamports") or spendable

        candidates = []
        for mint in sorted(self.price_history):
            if mint in self.positions:
                continue
            strength = self.signal_strength(mint, slot)
            if strength is not None:
                candidates.append((strength, mint))
        candidates.sort(key=lambda item: (-item[0], item[1]))

        orders = []
        slots_left = MAX_POSITIONS - len(self.positions)
        min_quote = int(MIN_POSITION_SOL * LAMPORTS_PER_SOL * 0.5)
        for strength, mint in candidates:
            if len(orders) >= max_orders or slots_left <= 0:
                break
            size_sol = MIN_POSITION_SOL + strength * (
                MAX_POSITION_SOL - MIN_POSITION_SOL)
            quote = min(int(size_sol * LAMPORTS_PER_SOL), spendable, max_buy)
            if quote < min_quote:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": quote,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            spendable -= quote
            slots_left -= 1
            if spendable <= 0:
                break
        return orders

    def on_batch(self, state, batch):
        slot = batch.get("slot") or state.get("slot") or 0
        cash = state.get("cash_lamports")
        if cash is not None:
            self.cash_lamports = cash
            if self.starting_lamports is None:
                self.starting_lamports = cash
        self.observe(slot, batch)
        self.fold_fills(slot, state)
        caps = (state.get("hello") or {}).get("caps") or {}
        max_orders = caps.get("max_orders_per_batch") or 8
        orders = self.sell_orders(slot, max_orders)
        if len(orders) < max_orders:
            orders.extend(self.buy_orders(slot, state, max_orders - len(orders)))
        return orders or None


def main():
    bot = SharpestBot()
    makefun_bot.run(bot.on_batch)


if __name__ == "__main__":
    main()
