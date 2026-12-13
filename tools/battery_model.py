"""Independent mathematical reference for batteries, NOT a Rusted Warfare emulator.

Reads the production constants but does not execute INI actions, events, timers,
save-game serialization, or networking. One tick is one configured game interval;
its integer ledger proves aggregate arithmetic, not engine scheduling correctness.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


TEMPLATE = Path(__file__).resolve().parents[1] / 'config/battery.template'


def template_numbers(path: Path) -> dict[str, Fraction]:
    """Read numeric @globals and their arithmetic substitutions without eval()."""
    expressions = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        match = re.match(r'\s*@global\s+(BATTERY_\w+)\s*:\s*(.*?)\s*(?:#.*)?$', line)
        if match:
            name, expression = match.groups()
            if name in expressions:
                raise ValueError(f'Duplicate global: {name}')
            expressions[name] = expression
    result: dict[str, Fraction] = {}

    def resolve(name: str, visiting: frozenset[str] = frozenset()) -> Fraction:
        if name in result:
            return result[name]
        if name in visiting or name not in expressions:
            raise ValueError(f'Missing or cyclic numeric global: {name}')
        expression = re.sub(r'\$\{(BATTERY_\w+)\}', r'\1', expressions[name])

        def number(node: ast.AST) -> Fraction:
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return Fraction(str(node.value))
            if isinstance(node, ast.Name):
                return resolve(node.id, visiting | {name})
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
                value = number(node.operand)
                return -value if isinstance(node.op, ast.USub) else value
            if isinstance(node, ast.BinOp):
                left, right = number(node.left), number(node.right)
                if isinstance(node.op, ast.Add):
                    return left + right
                if isinstance(node.op, ast.Sub):
                    return left - right
                if isinstance(node.op, ast.Mult):
                    return left * right
                if isinstance(node.op, ast.Div):
                    return left / right
            raise ValueError(f'Unsupported numeric expression for {name}')

        result[name] = number(ast.parse(expression, mode='eval').body)
        return result[name]

    # Other BATTERY_* globals may be non-numeric UI/configuration values.
    for name in (
        'BATTERY_CAPACITY', 'BATTERY_CHARGE_TIME', 'BATTERY_DISCHARGE_TIME',
        'BATTERY_CHARGE_THRESHOLD', 'BATTERY_MAX_SYSTEM_OUTPUT',
        'BATTERY_FIXED_POINT_SCALE', 'BATTERY_INITIAL_CHARGE',
        'BATTERY_UPDATE_INTERVAL', 'BATTERY_MAIN_POWER_ROUNDING',
    ):
        resolve(name)
    return result


@dataclass(frozen=True)
class BatteryConfig:
    capacity: Fraction
    charge_time: Fraction
    discharge_time: Fraction
    threshold: Fraction
    maximum_output: Fraction
    scale: int
    initial_charge: Fraction
    interval: Fraction
    main_power_rounding: Fraction

    @classmethod
    def load(cls, path: Path = TEMPLATE) -> BatteryConfig:
        values = template_numbers(path)
        scale = values['BATTERY_FIXED_POINT_SCALE']
        if scale.denominator != 1:
            raise ValueError('Fixed-point scale must be an integer')
        config = cls(
            values['BATTERY_CAPACITY'], values['BATTERY_CHARGE_TIME'],
            values['BATTERY_DISCHARGE_TIME'], values['BATTERY_CHARGE_THRESHOLD'],
            values['BATTERY_MAX_SYSTEM_OUTPUT'], int(scale),
            values['BATTERY_INITIAL_CHARGE'], values['BATTERY_UPDATE_INTERVAL'],
            values['BATTERY_MAIN_POWER_ROUNDING'],
        )
        if min(config.capacity, config.charge_time, config.discharge_time,
               config.scale, config.interval) <= 0:
            raise ValueError('Capacity, periods, and scale must be positive')
        if config.maximum_output < 0 or not 0 <= config.initial_charge <= config.capacity:
            raise ValueError('Invalid output or initial charge')
        for value in (config.capacity_units, config.initial_units,
                      config.charge_units, config.discharge_units):
            if value.denominator != 1:
                raise ValueError('Fixed-point scale cannot represent configured rates exactly')
        return config

    @property
    def capacity_units(self) -> Fraction:
        return self.capacity * self.scale

    @property
    def initial_units(self) -> Fraction:
        return self.initial_charge * self.scale

    @property
    def charge_units(self) -> Fraction:
        return self.capacity_units * self.interval / self.charge_time

    @property
    def discharge_units(self) -> Fraction:
        return self.capacity_units * self.interval / self.discharge_time


class BatterySystem:
    """One player's completed batteries; no allied-player pooling.

    Dictionary order models one deterministic engine iteration order. Discharge
    is deliberately first-in-order: individual batteries need not drain equally.
    The aggregate budget and output are independent of that order.
    """

    def __init__(self, config: BatteryConfig):
        self.config = config
        self.batteries: dict[str, int] = {}
        self.total_units = 0
        self.epoch = 0
        self.mode = 'EMPTY'
        self.budget = 0
        self.main_power = Fraction(0)
        self.output = Fraction(0)
        self.last_node_operations = 0

    @property
    def count(self) -> int:
        return len(self.batteries)

    @property
    def total_charge(self) -> Fraction:
        return Fraction(self.total_units, self.config.scale)

    @property
    def total_capacity(self) -> Fraction:
        return self.count * self.config.capacity

    @property
    def remaining_seconds(self) -> Fraction:
        return self.total_charge * self.config.discharge_time / self.config.capacity

    def _refresh(self) -> None:
        # Native implementation rounds the base power after float subtraction;
        # this exact reference already receives the isolated base power.
        charging = int(self.main_power + self.config.main_power_rounding) >= self.config.threshold
        if charging:
            self.mode = 'CHARGED' if self.total_charge == self.total_capacity else 'CHARGING'
        else:
            self.mode = 'DISCHARGING' if self.total_units else 'EMPTY'
        self.output = (
            self.config.maximum_output * self.total_charge / self.total_capacity
            if self.mode == 'DISCHARGING' and self.count else Fraction(0)
        )

    def build(self, identifier: str) -> None:
        if identifier in self.batteries:
            raise ValueError(f'Duplicate battery: {identifier}')
        self.batteries[identifier] = int(self.config.initial_units)
        self.total_units += int(self.config.initial_units)
        self._refresh()

    def destroy(self, identifier: str) -> int:
        removed = self.batteries.pop(identifier)
        self.total_units -= removed
        self._refresh()
        return removed

    def transfer(self, identifier: str, new_owner: BatterySystem) -> None:
        if new_owner is self:
            return
        if self.config != new_owner.config:
            raise ValueError('Owners must use the same battery configuration')
        if identifier in new_owner.batteries:
            raise ValueError(f'Duplicate destination battery: {identifier}')
        charge = self.destroy(identifier)
        new_owner.batteries[identifier] = charge
        new_owner.total_units += charge
        new_owner._refresh()

    def tick(self, main_power: int | Fraction) -> None:
        """Run one ideal interval, visiting each battery exactly once (O(n))."""
        self.main_power = Fraction(main_power)
        self.epoch += 1
        self._refresh()
        charging = self.mode in ('CHARGING', 'CHARGED')
        self.budget = 0 if charging else int(self.config.discharge_units)
        self.last_node_operations = 0
        for identifier, old_charge in self.batteries.items():
            self.last_node_operations += 1
            if charging:
                delta = min(int(self.config.charge_units),
                            int(self.config.capacity_units) - old_charge)
            else:
                delta = -min(old_charge, self.budget)
                self.budget += delta
            self.batteries[identifier] += delta
            self.total_units += delta
        self._refresh()

    def snapshot(self) -> str:
        """Reference JSON roundtrip only; this does not prove native save support."""
        return json.dumps({
            'batteries': list(self.batteries.items()), 'total_units': self.total_units,
            'epoch': self.epoch, 'budget': self.budget,
            'main_power': str(self.main_power),
        }, ensure_ascii=False)

    @classmethod
    def restore(cls, config: BatteryConfig, snapshot: str) -> BatterySystem:
        saved = json.loads(snapshot)
        system = cls(config)
        system.batteries = dict(saved['batteries'])
        if (len(system.batteries) != len(saved['batteries'])
                or any(type(q) is not int or not 0 <= q <= config.capacity_units
                       for q in system.batteries.values())
                or sum(system.batteries.values()) != saved['total_units']):
            raise ValueError('Invalid saved charge ledger')
        system.total_units = saved['total_units']
        system.epoch, system.budget = saved['epoch'], saved['budget']
        system.main_power = Fraction(saved['main_power'])
        system._refresh()
        return system
