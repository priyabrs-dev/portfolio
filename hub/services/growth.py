"""Compound growth projection with monthly compounding and contributions."""

from __future__ import annotations

from dataclasses import dataclass

# Hard bounds keep each public request cheap (a $5 VPS serves everyone).
LIMITS = {
    "principal": (0.0, 10_000_000.0),
    "monthly": (0.0, 100_000.0),
    "rate": (-10.0, 30.0),
    "years": (1, 60),
}


def clamp(name: str, value: float | None) -> float:
    lo, hi = LIMITS[name]
    if value is None:
        value = lo
    return max(lo, min(hi, value))


@dataclass(frozen=True)
class Projection:
    years: list[int]
    balance: list[float]
    contributed: list[float]

    @property
    def final_balance(self) -> float:
        return self.balance[-1]

    @property
    def total_contributed(self) -> float:
        return self.contributed[-1]

    @property
    def growth(self) -> float:
        return self.final_balance - self.total_contributed


def project(principal: float | None, monthly: float | None, rate: float | None,
            years: float | None) -> Projection:
    principal = clamp("principal", principal)
    monthly = clamp("monthly", monthly)
    monthly_rate = clamp("rate", rate) / 100 / 12
    n_years = int(clamp("years", years))

    balance, contributed = principal, principal
    out = Projection(years=[0], balance=[round(balance, 2)], contributed=[round(contributed, 2)])
    for year in range(1, n_years + 1):
        for _ in range(12):
            balance = balance * (1 + monthly_rate) + monthly
            contributed += monthly
        out.years.append(year)
        out.balance.append(round(balance, 2))
        out.contributed.append(round(contributed, 2))
    return out
