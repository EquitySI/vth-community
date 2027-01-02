"""ALG-R1: for the same order the plugin gives the plan, the child orders and the refusals of the
core's class. 1,000 saved orders; the core's class itself answers them too while the core has it."""

from __future__ import annotations

import ast
import inspect
import json
from collections import Counter
from typing import Any

import harness
import pytest
from harness import Order, answer, plan_of, read, refused
from vector_trading.services.execution import BUILTIN_ALGOS

import vth.community_equitysi.twap as package
from vth.community_equitysi.twap import TwapAlgo

NAME = "twap"
CORE = BUILTIN_ALGOS.get(NAME)
SAVED = read()
ORDERS: list[tuple[Order, Order]] = [(order, found) for order, found in SAVED["orders"]]

needs_core = pytest.mark.skipif(CORE is None, reason=f"the installed core has no {NAME}")


def differences(algo: Any) -> list[str]:
    """Each saved order that ``algo`` answers in another way than the core did."""
    found = []
    for number, (order, expected) in enumerate(ORDERS):
        got = answer(algo, order)[0]
        if got != expected:
            keys = sorted(k for k in {*got, *expected} if got.get(k) != expected.get(k))
            told = "; ".join(f"{k}: expected {expected.get(k)}, got {got.get(k)}" for k in keys)
            found.append(f"ALG-R1: order {number}, qty {order['qty']}, {told}"[:600])
    return found


def test_alg_r1_the_plugin_gives_the_saved_answers_of_the_core() -> None:
    found = differences(TwapAlgo())
    assert not found, f"{len(found)} of {len(ORDERS)} orders differ\n" + "\n".join(found[:3])


def test_alg_r1_the_plugin_writes_the_saved_file_byte_for_byte() -> None:
    """The file that the core's class once wrote is the one the plugin's answers write, as
    ``harness.main`` lays it out."""
    rows = [[order, answer(TwapAlgo(), order)[0]] for order, _ in ORDERS]
    head = json.dumps({"algorithm": NAME, "core": SAVED["core"], "seed": SAVED["seed"]})[:-1]
    body = ",\n".join(
        "\n".join(harness._lines(json.dumps(row, separators=(",", ":")))) for row in rows
    )
    written = f'{head}, "orders": [\n{body}\n]}}\n'
    assert written.encode("utf-8") == harness.SAVED.read_bytes()


@needs_core
def test_alg_r1_the_plugin_gives_the_answers_of_the_core_s_own_class() -> None:
    assert type(CORE).__module__.startswith("vector_trading.")
    ours = TwapAlgo()
    for number, (order, _) in enumerate(ORDERS):
        expected, got = answer(CORE, order), answer(ours, order)
        assert got == expected, f"ALG-R1: order {number}: expected {expected}, got {got}"


def test_alg_r1_a_rest_on_the_first_slice_is_noticed() -> None:
    """The comparison itself: a plugin that gives 4, 3, 3 where the core gives 3, 3, 4 fails."""
    plans = [found["plan"] for _, found in ORDERS if "plan" in found]
    uneven = [plan for plan in plans if plan[0][2] != plan[-1][2]]
    assert len(uneven) > 100
    assert len(differences(harness.RestFirst(TwapAlgo()))) == len(uneven)


@needs_core
def test_the_code_is_the_core_s_but_for_imports_version_alg_r14_and_next_step() -> None:
    """2.0.0 is the core's code, one more check (the one of ALG-R14, that refuses) and ``next_step``
    of contract revision 2, which is the core's even pace."""

    def body(module: Any) -> ast.Module:
        tree = ast.parse(inspect.getsource(module))
        kept = [node for node in tree.body if not isinstance(node, ast.Import | ast.ImportFrom)]
        return ast.Module(kept, [])

    ours, core = body(package), body(inspect.getmodule(type(CORE)))
    [algo] = [node for node in ours.body if isinstance(node, ast.ClassDef)]
    [version] = [node for node in ast.walk(algo) if getattr(node, "value", None) == "2.0.0"]
    version.value = "1.0.0"
    [revision] = [
        node
        for node in algo.body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "contract_revision"
    ]
    revision.value = ast.Name("EXEC_CONTRACT_REVISION", ast.Load())
    step = algo.body.pop()
    assert isinstance(step, ast.FunctionDef)
    assert (step.name, ast.unparse(step.body[-1])) == ("next_step", "return follow(view)")
    decide = algo.body[-1]
    checks = [
        node for node in decide.body if isinstance(node, ast.If) and "Refuse" in ast.dump(node)
    ]
    [check] = checks
    assert [type(node) for node in check.body] == [ast.Return]
    assert not check.orelse
    decide.body.remove(check)
    assert ast.dump(ours) == ast.dump(core)


def test_the_saved_orders_cover_what_the_issue_lists() -> None:
    assert SAVED["algorithm"] == NAME
    assert SAVED["seed"] == harness.seed_of(NAME)
    assert len(ORDERS) == 1_000
    seen: Counter[str] = Counter()
    for order, found in ORDERS:
        seen.update(set(harness.traits(order, NAME)))
        seen["refused"] += refused(found) is not None
    missing = {name: seen[name] for name in harness.TRAITS[NAME] if seen[name] < 10}
    assert not missing
    assert seen["refused"] >= 100
    slices = {len(found["plan"]) for _, found in ORDERS if "plan" in found}
    assert {1, 60} <= slices
    assert max(slices) == 60


def test_plan_of_asks_for_the_plan_as_the_run_does() -> None:
    """The harness itself: one order by hand, qty 10 on step 1 in 3 slices is 3, 3, 4."""
    order = harness.simple(qty="10", slices=3)
    assert [str(item.qty) for item in plan_of(TwapAlgo(), order)] == ["3", "3", "4"]
