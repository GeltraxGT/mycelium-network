"""Command-line interface for the Mycelium Network simulation.

Simulation only. This module never fabricates numbers: if the simulation
core (``mycelium/core.py``, Slice A) is absent or fails to import, every
command that needs it refuses with exit code 2 and a clear message.

Exit codes:
    0  success
    2  usage error or refusal (including absent core)
    1  runtime error

The core is imported lazily so that ``--help`` and usage errors work in a
fresh clone before Slice A is merged, and so tests can substitute a fake
``run_scenario`` without touching the real core.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCENARIOS = ("stable", "failures", "shifting")
DEFAULT_SEEDS = (42, 43, 44, 45, 46)
DEFAULT_TICKS = 200
DEFAULT_NODES = 60

# Metrics averaged by the benchmark, per router, per CONTRACT.md.
METRICS = (
    "success_rate",
    "success_pre",
    "success_post",
    "mean_length",
    "mean_stretch",
    "maintenance_cost",
    "recovery_ticks",
)
ROUTERS = ("mycelium", "static", "oracle")


class CoreAbsentError(RuntimeError):
    """The simulation core could not be imported; refuse, don't fabricate."""


def _load_run_scenario():
    """Return ``mycelium.core.run_scenario`` or raise CoreAbsentError."""
    try:
        from mycelium.core import run_scenario
    except Exception as exc:  # ImportError, or core present but broken
        raise CoreAbsentError(
            "simulation core (mycelium/core.py) is unavailable: "
            f"{type(exc).__name__}: {exc}. Refusing to run rather than "
            "fabricate numbers. Merge Slice A (core) first."
        ) from exc
    return run_scenario


def _repo_root() -> Path:
    """Repository root: the parent of the ``mycelium`` package directory."""
    return Path(__file__).resolve().parent.parent


def average_results(results):
    """Average per-router metrics over a list of run_scenario dicts.

    Pure function (no core needed) so it can be tested with fake data.
    ``None`` values are excluded from their metric's average; a metric
    that is ``None`` in every run (e.g. recovery_ticks when no seed
    recovered) averages to ``None``, never to a misleading 0.
    """
    routers = {}
    for router in ROUTERS:
        averaged = {}
        for metric in METRICS:
            values = [
                run["routers"][router][metric]
                for run in results
                if run.get("routers", {}).get(router, {}).get(metric) is not None
            ]
            averaged[metric] = (
                sum(values) / len(values) if values else None
            )
        routers[router] = averaged
    return routers


def run_bench(seeds=DEFAULT_SEEDS, ticks=DEFAULT_TICKS,
              n_nodes=DEFAULT_NODES, run_scenario_fn=None):
    """Run all three scenarios over ``seeds`` and average the metrics.

    Raises CoreAbsentError if no ``run_scenario_fn`` is supplied and the
    core cannot be imported. Returns a JSON-serialisable dict including
    the individual runs, so averages can always be audited.
    """
    if run_scenario_fn is None:
        run_scenario_fn = _load_run_scenario()
    seeds = list(seeds)
    scenarios = {}
    for name in SCENARIOS:
        runs = [
            run_scenario_fn(name, seed=seed, ticks=ticks, n_nodes=n_nodes)
            for seed in seeds
        ]
        scenarios[name] = {
            "seeds": seeds,
            "averaged": average_results(runs),
            "runs": runs,
        }
    return {
        "simulation": True,
        "note": (
            "In-process simulation only; numbers describe this model on "
            "the stated seeds, not any real network or fungus."
        ),
        "seeds": seeds,
        "ticks": ticks,
        "n_nodes": n_nodes,
        "scenarios": scenarios,
    }


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="mycelium",
        description=(
            "Mycelium Network fungal-routing simulation (simulation only). "
            "Hyphae grow toward resources, thicken on successful paths, "
            "and prune when unused."
        ),
    )
    sub = parser.add_subparsers(dest="command")

    demo = sub.add_parser(
        "demo", help="run one stable scenario and print a human summary")
    _add_run_options(demo)

    bench = sub.add_parser(
        "bench",
        help="run all 3 scenarios over >=5 seeds, print averaged JSON")
    bench.add_argument(
        "--seeds", type=int, default=len(DEFAULT_SEEDS), metavar="N",
        help="number of seeds, starting at 42 (default: %(default)s, "
             "minimum 5)")
    bench.add_argument(
        "--write", action="store_true",
        help="also write the JSON to bench/results.json")
    bench.add_argument(
        "--output", metavar="PATH", default=None,
        help="write the JSON to PATH instead of bench/results.json "
             "(implies writing)")
    bench.add_argument("--ticks", type=int, default=DEFAULT_TICKS)
    bench.add_argument("--nodes", type=int, default=DEFAULT_NODES)

    scenario = sub.add_parser(
        "scenario", help="run a single scenario, print JSON")
    scenario.add_argument(
        "name", choices=SCENARIOS,
        help="one of: " + ", ".join(SCENARIOS))
    _add_run_options(scenario)

    return parser


def _add_run_options(parser):
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ticks", type=int, default=DEFAULT_TICKS)
    parser.add_argument("--nodes", type=int, default=DEFAULT_NODES)


def _validate_run_args(args, parser):
    """Return an exit code if run parameters are unusable, else None."""
    if args.ticks <= 0:
        parser.error("--ticks must be positive")  # exits via SystemExit(2)
    if args.nodes <= 0:
        parser.error("--nodes must be positive")
    return None


def _cmd_demo(args):
    run_scenario = _load_run_scenario()
    result = run_scenario("stable", seed=args.seed, ticks=args.ticks,
                           n_nodes=args.nodes)
    print("Mycelium Network — fungal routing simulation (simulation only)")
    print(f"scenario=stable seed={args.seed} ticks={args.ticks} "
          f"nodes={args.nodes}")
    print(f"{'router':<10} {'success':>8} {'stretch':>8} "
          f"{'mean_len':>9} {'maintenance':>12}")
    for router in ROUTERS:
        stats = result["routers"][router]
        print(f"{router:<10} {stats['success_rate']:>8.3f} "
              f"{stats['mean_stretch']:>8.3f} "
              f"{stats['mean_length']:>9.2f} "
              f"{stats['maintenance_cost']:>12.2f}")
    print("Hyphae thicken on successful paths and prune when unused; "
          "run `mycelium bench` for failures/shifting over 5 seeds.")
    return 0


def _cmd_scenario(args):
    run_scenario = _load_run_scenario()
    result = run_scenario(args.name, seed=args.seed, ticks=args.ticks,
                           n_nodes=args.nodes)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _cmd_bench(args, parser):
    if args.seeds < 5:
        parser.error("--seeds must be at least 5 (contract: >=5 seeds)")
    seeds = [DEFAULT_SEEDS[0] + offset for offset in range(args.seeds)]
    payload = run_bench(seeds=seeds, ticks=args.ticks, n_nodes=args.nodes)
    text = json.dumps(payload, indent=2, sort_keys=True)
    print(text)
    if args.write or args.output:
        destination = (
            Path(args.output) if args.output
            else _repo_root() / "bench" / "results.json"
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {destination}", file=sys.stderr)
    return 0


def main(argv=None):
    """CLI entry point. Returns an exit code; never raises SystemExit."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
        if not args.command:
            parser.print_usage(sys.stderr)
            print("mycelium: error: a command is required "
                  "(demo, bench, or scenario <name>)", file=sys.stderr)
            return 2
        if args.command in ("demo", "scenario"):
            _validate_run_args(args, parser)
        elif args.command == "bench":
            if args.ticks <= 0 or args.nodes <= 0:
                parser.error("--ticks and --nodes must be positive")
        if args.command == "demo":
            return _cmd_demo(args)
        if args.command == "scenario":
            return _cmd_scenario(args)
        if args.command == "bench":
            return _cmd_bench(args, parser)
        parser.print_usage(sys.stderr)  # pragma: no cover - unreachable
        return 2
    except SystemExit as exc:
        # argparse --help (0) and usage errors (2) land here.
        return int(exc.code or 0)
    except CoreAbsentError as exc:
        print(f"mycelium: refusing to run: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # runtime error, distinct from refusal
        print(f"mycelium: error: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
