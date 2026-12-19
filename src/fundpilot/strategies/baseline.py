"""Phase 4 的四个可复现基准策略。"""

from decimal import Decimal
from typing import Literal

from fundpilot.strategies.models import Signal, StrategyContext


class CashStrategy:
    strategy_id = "S001"
    version = "1.0"

    def generate(self, context: StrategyContext) -> list[Signal]:
        return []


class BuyAndHoldStrategy:
    strategy_id = "S002"
    version = "1.0"

    def __init__(self, symbol: str):
        self.symbol = symbol
        if not symbol:
            raise ValueError("symbol is required")

    def generate(self, context: StrategyContext) -> list[Signal]:
        if self.symbol not in context.prices or context.positions.get(self.symbol, Decimal(0)):
            return []
        return (
            [
                Signal(
                    strategy_id=self.strategy_id,
                    strategy_version=self.version,
                    action="BUY",
                    symbol=self.symbol,
                    amount=context.cash,
                    reason="initial buy and hold allocation",
                )
            ]
            if context.cash
            else []
        )


class FixedDcaStrategy:
    strategy_id = "S003"
    version = "1.0"

    def __init__(self, symbol: str, amount: Decimal, interval: int = 1):
        if not symbol or amount <= 0 or interval < 1:
            raise ValueError("invalid DCA configuration")
        self.symbol, self.amount, self.interval = symbol, amount, interval
        self._decisions = 0

    def generate(self, context: StrategyContext) -> list[Signal]:
        decision = self._decisions
        self._decisions += 1
        if decision % self.interval or self.symbol not in context.prices:
            return []
        amount = min(self.amount, context.cash)
        if amount <= 0:
            return []
        return [
            Signal(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                action="BUY",
                symbol=self.symbol,
                amount=amount,
                reason=f"fixed DCA decision {decision}",
            )
        ]


class RebalanceStrategy:
    strategy_id = "S004"
    version = "1.0"

    def __init__(
        self, weights: dict[str, Decimal], interval: int = 1, tolerance: Decimal = Decimal("0")
    ):
        if not weights or any(value <= 0 for value in weights.values()):
            raise ValueError("weights must be positive")
        if sum(weights.values(), Decimal(0)) != Decimal(1):
            raise ValueError("weights must sum to one")
        if interval < 1 or tolerance < 0:
            raise ValueError("invalid rebalance configuration")
        self.weights, self.interval, self.tolerance = weights, interval, tolerance
        self._decisions = 0

    def generate(self, context: StrategyContext) -> list[Signal]:
        decision = self._decisions
        self._decisions += 1
        if decision % self.interval or any(symbol not in context.prices for symbol in self.weights):
            return []
        assets = context.cash + sum(
            context.positions.get(symbol, Decimal(0)) * context.prices[symbol].value
            for symbol in self.weights
        )
        if assets <= 0:
            return []
        signals: list[Signal] = []
        for symbol, weight in self.weights.items():
            current = context.positions.get(symbol, Decimal(0)) * context.prices[symbol].value
            target = assets * weight
            delta = target - current
            if abs(delta) <= assets * self.tolerance:
                continue
            action: Literal["BUY", "SELL"] = "BUY" if delta > 0 else "SELL"
            amount = abs(delta)
            signals.append(
                Signal(
                    strategy_id=self.strategy_id,
                    strategy_version=self.version,
                    action=action,
                    symbol=symbol,
                    amount=amount,
                    reason=f"rebalance target weight {weight}",
                )
            )
        return signals
