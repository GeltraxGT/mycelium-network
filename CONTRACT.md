# CONTRACT — Mycelium Network (binding for all slices)

Fungal routing: hyphae grow toward resources, thicken on successful paths,
prune when unused. Benchmarked honestly against oracle Dijkstra and static
routing under node failures and shifting resources. Simulation only, labelled
everywhere. Python stdlib only. No credentials, no backdating.

## Layout
- `mycelium/__init__.py`, `mycelium/core.py` — Slice A
- `SPEC.md`, `mycelium/cli.py`, `bin/mycelium`, `bench/run_bench.py` — Slice B
- `web/index.html`, `web/mycelium.js`, `web/style.css` (or inline), root `index.html` redirect — Slice C
- `tests/test_core.py` (A), `tests/test_cli_bench.py` (B), `tests/test_demo.py` (C)
- Integration (coordinator): `bench/results.json`, `docs/screenshots/*`, `README.md`

## Core API (Slice A must provide exactly these names)
```python
# mycelium/core.py
@dataclass World:
    positions: list[tuple[float, float]]
    candidates: list[tuple[int, int, float]]   # (u, v, length), u < v
    resources: set[int]
    alive: set[int]

def make_world(seed=42, n_nodes=60, radius=28.0, n_resources=4) -> World
    # deterministic per seed; candidate graph connected; resources spread out

def shortest_path(world, source, targets, edge_cost=None, allowed=None):
    # -> (path: list[int], length: float) | None
    # allowed: optional set of (u, v) u<v restricting edges; edge_cost(u, v, length)->float
    # only alive nodes; targets iterable of node ids

class MyceliumRouter:
    def __init__(self, world, seed=42, decay=0.02, deposit=1.0,
                 prune_threshold=0.05, growth_rate=0.5, initial_thickness=1.0)
    def active_edges(self) -> list[tuple[int, int, float, float]]  # u,v,length,thickness
    def route(self, source, targets=None) -> list[int] | None      # no mutation
    def step(self, queries) -> dict   # route each source to a current resource,
                                      # reinforce successes, decay, prune, grow.
                                      # returns {total, success, mean_length}
    def maintenance_cost(self) -> float   # sum(length * thickness) over active
    def total_length(self) -> float       # sum(length) over active

class StaticRouter:
    def __init__(self, world)             # snapshot routes on initial graph
    def route(self, source, targets=None) -> list[int] | None
    # never adapts: dead nodes / moved resources break it

def oracle_route(world, source, targets=None) -> list[int] | None
    # Dijkstra on full candidate graph, current alive/resources

def run_scenario(name, seed=42, ticks=200, n_nodes=60) -> dict
    # name in {"stable", "failures", "shifting"}; event at ticks//2 for
    # failures (kill ~15% of nodes) and shifting (resources relocate far).
    # JSON-serialisable: {scenario, seed, ticks, event_tick,
    #   routers: {mycelium|static|oracle: {success_rate, success_pre,
    #     success_post, mean_length, mean_stretch, maintenance_cost,
    #     recovery_ticks}}}
    # mean_stretch = mean(path_length / oracle_length) over successes (oracle=1.0)
    # recovery_ticks: ticks after event until rolling success >= 0.9, else None
```
Routers read `world.alive` / `world.resources` live (coordinator/bench mutate
the world for events). Mycelium growth may only activate candidate edges;
pruning may disconnect — that is measured, not hidden. Deterministic per seed.

## CLI (Slice B)
`bin/mycelium demo|bench|scenario <name>` exit 0 success, 2 usage/refusal,
1 error. `bench` writes/prints JSON for all three scenarios over >=5 seeds,
averaged, and must refuse (exit 2, clear message) if core is absent — never
fabricate numbers. SPEC.md RFC-style, explicitly not IETF: growth, thickening,
pruning, failure/shift behaviour, abuse/limits, honest limits.

## Demo (Slice C)
Self-contained, zero external resources, labelled in-browser simulation
(mirror of the rules, not byte-identical to core). Canvas: nodes, resources,
hyphae thickening/pruning, failure + shift buttons, counters in words,
loading state, keyboard + prefers-reduced-motion support.

## Rules
Tests: `python -m unittest discover -s tests` green on 3.10 + 3.12.
PRs merged only after green CI. Honest losses published, not fudged.
