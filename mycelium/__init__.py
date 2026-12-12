"""Mycelium Network: fungal routing simulation (stdlib only).

Simulation only -- see :mod:`mycelium.core` for the model and its limits.
"""

from .core import (
    MyceliumRouter,
    StaticRouter,
    World,
    make_world,
    oracle_route,
    run_scenario,
    shortest_path,
)

__all__ = [
    "World",
    "make_world",
    "shortest_path",
    "MyceliumRouter",
    "StaticRouter",
    "oracle_route",
    "run_scenario",
]
