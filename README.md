# Mycelium Network

**Fungal routing:** hyphae grow toward resources, thicken on successful
paths, and prune when unused — a living, sparse network instead of a fixed
routing table. Benchmarked honestly against oracle Dijkstra and static
routing under node failures and shifting resources.

> **Simulation only.** A toy model of an idea, in Python stdlib. It makes no
> claim about real fungi or real networks. Spec: [SPEC.md](SPEC.md)
> (RFC-style, explicitly not IETF). Live demo:
> https://geltraxgt.github.io/mycelium-network/

![Demo](docs/screenshots/demo.png)
![Hyphae regrowing after node deaths](docs/screenshots/grow.gif)

## How it works

- **World:** 60 nodes on a 100×100 field; candidate hyphae connect nearby
  nodes (graph kept connected); 4 resource nodes spread far apart. Each tick
  12 nodes ask for a path to a resource.
- **Living subset:** the mycelium keeps only a sparse set of hyphae active
  (initially a spanning tree plus nearest-neighbour edges — about a fifth of
  candidates). Routes minimise `length / (1 + thickness)`, so thick trunks
  attract traffic.
- **Thicken / decay / prune:** successful paths gain thickness
  (`deposit / path_length`, capped); every hypha decays each tick; thin
  hyphae are pruned. Unused routes literally die back.
- **Grow:** components cut off from resources sprout a candidate hypha toward
  the resource gradient (gradual repair, one merge per component per tick),
  plus rarer exploratory sprouts that re-aim the network after resources
  move. Fresh hyphae start thin and prune away if not reinforced.
- **Baselines:** *oracle* = Dijkstra on the full candidate graph with current
  state (unbeatable on length by construction); *static* = routes snapshot at
  the start, never adapting.

## Benchmark (real run, `bench/results.json`, 5 seeds × 200 ticks averaged)

| scenario | router | success | post-event | mean length | stretch vs oracle | maintenance |
|---|---|---:|---:|---:|---:|---:|
| stable | **mycelium** | 1.000 | 1.000 | 36.65 | 1.296 | **597** |
| | static / oracle | 1.000 | 1.000 | 27.83 | 1.000 | 5,814 |
| failures (15% nodes die at tick 100) | **mycelium** | 0.999 | **0.998** | 37.35 | 1.311 | **561** |
| | static | 0.952 | 0.904 | 27.17 | 1.000 | 4,944 |
| | oracle | 1.000 | 1.000 | 28.14 | 1.000 | 4,944 |
| shifting (resources relocate at tick 100) | **mycelium** | 1.000 | **1.000** | 37.71 | 1.317 | **601** |
| | static | 0.500 | 0.000 | 27.90 | 1.000 | 5,814 |
| | oracle | 1.000 | 1.000 | 28.09 | 1.000 | 5,814 |

Maintenance = mean per-tick Σ(length × thickness) for mycelium vs Σ(length)
over all alive candidates for the baselines — i.e. what you pay to keep the
network alive.

### Honest reading

- **Mycelium loses on path quality, always.** Stretch 1.30–1.32: routes are
  ~30% longer than shortest-path. That is the price of a sparse living
  network plus thickness detours. If you can afford full topology knowledge
  and instant recomputation, Dijkstra is simply better.
- **It wins on upkeep and adaptation.** Maintenance is ~10× lower, and after
  failures/shifts it keeps delivering (0.998 / 1.000 post-event) where static
  routing decays (0.904) or collapses entirely (0.000 after a shift).
- **The failure scenario is arguably too easy.** With 4 spread resources and
  redundancy, 15% node death barely dents mycelium success on most seeds —
  recovery is real on harsher seeds but seed-dependent. Resources themselves
  are spared in the failure event (documented in SPEC); killing resources is
  future work.
- Parameters (decay, deposit, growth) are hand-picked for legibility, not
  fitted to anything. Geometry is given, congestion is not modelled, and
  growth only ever activates pre-existing candidate edges — real hyphae
  explore continuous space.

## Run it

```bash
git clone https://github.com/GeltraxGT/mycelium-network.git
cd mycelium-network
./bin/mycelium demo                 # stable scenario summary
./bin/mycelium scenario failures    # one scenario, seed 42
./bin/mycelium bench --write        # 3 scenarios × 5 seeds → bench/results.json
python3 -m unittest discover -s tests
```

Exit codes: 0 success, 2 usage/refusal (including refusing to fabricate
numbers if the core is absent), 1 runtime error.

## Layout

- `mycelium/core.py` — world, routers, scenarios (deterministic per seed)
- `mycelium/cli.py`, `bin/mycelium`, `bench/run_bench.py` — CLI + benchmark
- `web/` — labelled in-browser simulation mirroring the rules (not
  byte-identical to the core): kill nodes, shift resources, watch regrowth
- `SPEC.md` — protocol-style specification and honest limits
- `CONTRACT.md` — the binding slice contract this was built against

## Future work

Resource death, congestion/capacity on thick trunks, continuous-space growth
(no candidate set), adversarial resource spoofing (see SPEC abuse section —
none of it is mitigated), larger worlds, second implementation against SPEC.

MIT licence. Part of the crazy-concepts series: spec, working implementation,
honest benchmark, losses included.
