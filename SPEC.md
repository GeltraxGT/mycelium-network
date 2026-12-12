# Mycelium Network — Fungal Routing Simulation

```
Document type:  Project specification (RFC-style layout only)
Status:         Experimental simulation. NOT an IETF RFC, NOT a
                standards-track document, NOT a deployed protocol.
Audience:       Contributors to this repository and readers of its
                benchmark results.
```

> **Simulation only.** Everything in this document describes a small,
> deterministic, in-process simulation. No packets are sent, no network
> is joined, and no claim is made about real fungi, real routing
> protocols, or production networks. Numbers produced by the benchmark
> harness describe this simulation, on the stated seeds, and nothing
> else. Honest losses against the baselines are published, not fudged.

## Abstract

Mycelium Network models routing the way a fungal network allocates
growth: hyphae (edges) grow toward resources, thicken on paths that
successfully deliver queries to a resource, and are pruned when they
fall out of use. The simulation is benchmarked against two baselines —
an oracle that runs Dijkstra on the full candidate graph with current
knowledge, and a static router that snapshots routes once and never
adapts — under three scenarios: a stable world, mass node failures
mid-run, and resources relocating mid-run. The interesting question is
not whether the fungal strategy beats an oracle (it should not, on path
length, by construction) but how much it pays in stretch and
maintenance cost to keep succeeding after the world changes, compared
with a static router that cannot change at all.

## 1. Terminology

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** below are
used in their ordinary engineering sense for contributors to this
repository. They carry no standards-body authority.

- **Node** — a point in the plane with a stable integer id. A node is
  either *alive* or *dead* at any tick.
- **Candidate edge** — an undirected pair `(u, v)`, `u < v`, with a
  geometric length, that the substrate *could* support. The candidate
  graph is fixed when the world is created; growth can only activate
  candidate edges, never invent new geometry.
- **Hypha / active edge** — a candidate edge currently maintained by
  the mycelium router, carrying a positive *thickness*.
- **Resource** — a node currently holding something queries want.
  Resources are a set of node ids and can relocate (scenario
  `shifting`).
- **Query** — a source node asking for a route to any current resource.
- **Tick** — one round of queries followed by one adaptation step
  (reinforce, decay, prune, grow).
- **Thickness** — a non-negative scalar per active edge summarising how
  much successful traffic the edge has recently carried.
- **Stretch** — path length divided by the oracle path length for the
  same query. Oracle stretch is 1.0 by definition.
- **Maintenance cost** — the standing cost of keeping hyphae alive,
  defined in §8.

## 2. Model

### 2.1 World

A world is created deterministically from a seed
(`make_world(seed=42, n_nodes=60, radius=28.0, n_resources=4)`):

- `positions`: `n_nodes` points in the plane.
- `candidates`: candidate edges `(u, v, length)` with `u < v`, built
  from proximity (the `radius` parameter) and guaranteed connected at
  creation time, so that failure to route later is attributable to
  failures/pruning, not to a world that started disconnected.
- `resources`: a set of `n_resources` node ids, spread out rather than
  clustered, so routing to "the nearest resource" is a real choice.
- `alive`: the set of currently alive node ids; initially all nodes.

The world is mutated by the scenario driver (nodes die, resources
move). Routers MUST read `world.alive` and `world.resources` live on
every query rather than caching them at construction; the one
deliberate exception is the static baseline (§9.2), whose whole point
is that it does not adapt.

### 2.2 Router state

The mycelium router (`MyceliumRouter`) holds, per active edge, its
thickness. Reference defaults:

| Parameter          | Default | Meaning                                   |
|--------------------|---------|-------------------------------------------|
| `decay`            | 0.02    | Fraction of thickness lost per tick       |
| `deposit`          | 1.0     | Thickness added per successful traversal  |
| `prune_threshold`  | 0.05    | Thickness below which an edge is pruned   |
| `growth_rate`      | 0.5     | Budget/rate for activating new hyphae     |
| `initial_thickness`| 1.0     | Thickness of a newly grown hypha          |

The router is deterministic per seed: same world, same seed, same
query sequence ⇒ same routes, same thicknesses, same metrics. There
is no wall-clock, network, or unseeded randomness anywhere in the
simulation.

### 2.3 Routing cost

Routing is a shortest-path computation over the *active* edges between
alive nodes, where the effective cost of an edge:

- MUST increase with the edge's geometric length, and
- MUST decrease as the edge's thickness increases,

so that well-trodden hyphae are preferred over geometrically shorter
but thin or unexplored ones, all else equal. The exact discount curve
is an implementation detail of `mycelium/core.py`; any change to it
MUST preserve the two monotonicity properties above, because the
thickening feedback loop (§4) is meaningless without them.

`route(source, targets=None)` is a pure query: it MUST NOT mutate
thickness, active edges, or the world. Adaptation happens only in
`step(queries)`. If `targets` is omitted, the targets are the world's
current resources. A route that would pass through a dead node is not
a route; dead nodes are excluded entirely, including as endpoints
(a dead resource node serves nothing until/unless resources move).

## 3. Growth

Growth is how the network explores:

- Growth MAY only activate candidate edges. It MUST NOT create edges
  outside the candidate graph, resurrect dead nodes, or move resources.
- Growth SHOULD be biased toward resources and toward the frontier of
  the active network — hyphae that plausibly shorten future routes —
  rather than activating candidate edges uniformly at random. The
  precise bias is defined by the reference implementation.
- A newly grown hypha starts at `initial_thickness`, so it is usable
  immediately but must earn further thickness through successful
  traffic (§4) or it will decay and be pruned (§5).
- The amount of growth per tick is bounded by `growth_rate`. Unbounded
  growth would degenerate into "activate everything", which is the
  oracle's graph at maximum maintenance cost — a valid configuration,
  but not the strategy under test.

Growth is the recovery mechanism after failures and resource shifts:
when the thick paths break or stop leading anywhere useful, thin new
hyphae are the only way back to a working route.

## 4. Thickening (reinforcement)

When a query in a tick successfully reaches a resource, every edge on
the traversed path is reinforced: its thickness increases by `deposit`
(shared or per-edge, as implemented in the reference core). Failed
queries deposit nothing. This is the positive-feedback half of the
model:

- Paths that keep working get thicker, hence cheaper to route over
  (§2.3), hence more likely to be chosen again.
- Thickening is therefore also a concentration risk: traffic can lock
  onto a path that later fails, and the thicker it was, the more
  routing preference must be unlearned. The `failures` scenario exists
  to measure exactly this.

Reinforcement MUST only reward paths that reached a *current*
resource over *alive* nodes. Rewarding a path to where a resource used
to be would teach the network a lie; see resource spoofing in §10.

## 5. Decay and pruning

Every tick, every active edge decays: thickness is multiplied by
`(1 - decay)` (or an equivalent monotone decay in the reference
implementation). An edge whose thickness falls below
`prune_threshold` is pruned — removed from the active set — and stops
incurring maintenance cost.

- Pruning is what makes the network cheap when the world is stable:
  unused detours wither instead of being maintained forever.
- Pruning MAY disconnect the active graph, and that disconnection is
  *measured, not hidden*: subsequent queries that fail count against
  the mycelium router's success rate. A router that never prunes
  would look better on success and worse on maintenance; the
  benchmark reports both so the trade-off cannot be gamed silently.
- A pruned edge is not destroyed as a candidate: growth (§3) may
  re-activate it later at `initial_thickness` if the world changes.

### 5.1 Tick order

One `step(queries)` tick proceeds in this order:

1. Route each query over the current active graph; record successes
   and path lengths.
2. Reinforce edges on successful paths (§4).
3. Decay all active edges (§5).
4. Prune edges below `prune_threshold`.
5. Grow new hyphae within the `growth_rate` budget (§3).

The order matters: reinforcing before decay means a path used this
tick is not punished for the same tick; pruning before growth means
the growth budget is spent with knowledge of what just died.
`step` returns `{total, success, mean_length}` for the tick.

## 6. Failure behaviour

In the `failures` scenario, at `event_tick = ticks // 2` roughly 15%
of nodes are killed (removed from `world.alive`). Effects by router:

- **Oracle**: recomputes on the surviving candidate graph. It loses
  only what the geometry genuinely lost.
- **Static**: keeps its snapshot routes. Any route through a dead node
  simply fails, forever. This is the control group for "no
  adaptation".
- **Mycelium**: routes over surviving active edges immediately where
  possible; where pruning had already removed the detours, queries
  fail until growth re-activates candidate edges around the damage
  and thickening re-concentrates traffic on the new paths.

The headline metric is `recovery_ticks`: ticks after the event until
the rolling success rate returns to at least 0.9, or `None` if it
never does within the run. `None` is a publishable result, not an
error to be tuned away.

## 7. Resource-shift behaviour

In the `shifting` scenario, at `event_tick = ticks // 2` the resources
relocate far from their original nodes. Nothing breaks mechanically —
every node stays alive — but everything the network learned is now
pointing at the wrong places:

- Thick hyphae lead to nodes that no longer hold resources. Queries
  routed along them must continue past, or fail, until decay erodes
  the stale preference.
- Growth toward the new resource locations, plus reinforcement of the
  first successful paths there, is the only corrective signal. There
  is no explicit "resource moved" notification to the router; it
  learns from success and failure alone.
- The static router, whose snapshot routes end at the old resources,
  is expected to collapse on success rate. The oracle is unaffected
  except geometrically. The mycelium router is expected to sit between
  them, and the size of that gap — in both directions — is the result.

## 8. Maintenance cost

Keeping hyphae alive is not free:

- `maintenance_cost()` = Σ over active edges of `length × thickness`.
- `total_length()` = Σ over active edges of `length`.

Maintenance cost is the price of the adaptation strategy: a network
that keeps every candidate edge thick would route nearly as well as
the oracle and pay for all of it, every tick. Reporting success and
stretch without maintenance would let that degenerate strategy win on
paper. Conversely, aggressive pruning minimises maintenance while
risking disconnection (§5). The benchmark therefore always reports
success, stretch, and maintenance together, per router.

Note the asymmetry the reader should keep in mind: the oracle and
static baselines do not maintain a physical network in this model, so
their maintenance figures (as reported by `run_scenario`) are not
"free routing" — they are simply not the thing being priced. The
mycelium maintenance cost is the cost of *learning and remembering*
routes in the substrate itself.

## 9. Baselines and metrics

### 9.1 Oracle

`oracle_route(world, source, targets=None)` runs Dijkstra over the
full candidate graph restricted to alive nodes, targeting current
resources. It has perfect, current, global knowledge and pays no
learning cost. It is an upper bound on success and a lower bound on
path length, not a competitor: stretch is defined relative to it.

### 9.2 Static

`StaticRouter` snapshots routes on the initial graph at construction
and never adapts. Dead nodes and moved resources break it permanently.
It represents deployed configuration: cheap, predictable, and brittle.

### 9.3 Scenario metrics

`run_scenario(name, seed=42, ticks=200, n_nodes=60)` with `name` in
`{"stable", "failures", "shifting"}` returns JSON-serialisable data:

```
{scenario, seed, ticks, event_tick,
 routers: {mycelium|static|oracle: {
   success_rate,    # overall fraction of queries routed
   success_pre,     # success rate before event_tick
   success_post,    # success rate from event_tick on
   mean_length,     # mean successful path length
   mean_stretch,    # mean(path_length / oracle_length), successes only
   maintenance_cost,
   recovery_ticks}}}  # §6; None if never recovered / not applicable
```

The CLI benchmark (`bin/mycelium bench`) runs all three scenarios over
at least five seeds and averages each metric per router. Averages of
`recovery_ticks` are taken over the seeds that recovered; if no seed
recovered, the average is `null`, never zero — zero would falsely
claim instant recovery.

## 10. Abuse and adversarial considerations

This is a simulation with no adversaries in the loop, but the model
has obvious failure modes if its rules were ever lifted into a real
system. They are documented here so nobody mistakes the simulation's
clean results for robustness:

- **Resource spoofing.** Reinforcement trusts that a reached node
  really holds a resource. A node falsely advertising a resource would
  attract thick hyphae and concentrated traffic — the fungal
  equivalent of a routing blackhole. The simulation has no
  authentication of resources, no proof of delivery, and no penalty
  for lying. Any real adaptation would need all three.
- **Growth storms.** Growth is budgeted by `growth_rate`, but a
  stimulus that makes growth look perpetually profitable (e.g. rapidly
  oscillating resource locations, or forged failure signals) could
  keep the network churning: constant activation, decay, and
  re-activation, paying maintenance for exploration that never
  converges. The model has no damping, hysteresis, or churn budget
  beyond the per-tick growth cap.
- **Sybil nodes.** Nothing in the model prices identity. An actor who
  could inject many cheap nodes near a resource would capture
  thickness and routing preference proportional to their node count,
  not their usefulness. Candidate-graph construction (proximity) is
  likewise unauthenticated: fake positions mean fake shortcuts.
- **Thickness farming.** Because deposits follow successful traversals,
  colluding sources could pump queries along a chosen path to thicken
  it beyond its merit, then exploit the routing preference. The model
  has no per-source accounting or deposit caps.
- **Pruning attacks.** Conversely, suppressing traffic on a victim's
  paths (or flooding alternatives) lets decay prune their connectivity
  without ever touching their nodes.

None of these are mitigated. That is acceptable for a labelled
simulation and would be disqualifying for a deployed protocol.

## 11. Honest limits

- **Scale.** Worlds are tens of nodes (`n_nodes=60` by default). Nothing
  here demonstrates behaviour at thousands or millions of nodes, and
  the feedback dynamics (lock-in, recovery time) may change
  qualitatively with scale.
- **Geometry is given.** Candidate edges come from positions and a
  radius; the mycelium never discovers topology beyond that menu, and
  edge length is Euclidean and static. Real substrates have asymmetric,
  congested, and time-varying costs; this model has none of those.
- **No congestion.** Thickness only ever helps routing cost. Real
  hyphae — and real links — saturate. A model where popularity is
  purely attractive will over-concentrate traffic relative to reality.
- **Queries are uniform and benign.** Sources are drawn without
  locality, bursts, or malice (see §10). Real demand is none of those.
- **Parameters are hand-picked.** `decay`, `deposit`,
  `prune_threshold`, `growth_rate`, and `initial_thickness` defaults
  are plausible, not optimised, and results will move if they move.
  Benchmark output records seeds and scenario parameters so runs are
  reproducible, but reproducibility is not generality.
- **The oracle is unbeatable on length by construction**, and the
  static baseline is unbeatable on simplicity. The mycelium strategy
  can only win on the combined ledger of post-change success versus
  maintenance — and on some seeds/scenarios it may not win even there.
  Those results stand as published.
- **Biology is inspiration, not evidence.** Real fungal networks solve
  nutrient transport under physical constraints this simulation does
  not model. No biological claim is made or should be inferred.

## 12. CLI and reproducibility

```
bin/mycelium demo                    # one stable run, human-readable
bin/mycelium scenario <name>         # one scenario, JSON on stdout
bin/mycelium bench [--write]         # 3 scenarios x >=5 seeds, averaged JSON
```

Exit codes: `0` success, `2` usage error or refusal, `1` runtime
error. If the simulation core (`mycelium/core.py`) is absent or fails
to import, every command that needs it MUST refuse with exit code `2`
and a clear message. The harness MUST NOT fabricate, estimate, or
hard-code benchmark numbers under any circumstances; absent core means
absent numbers. `bench --write` additionally writes the same JSON to
`bench/results.json`.

Given the same code, seeds, tick count, and node count, benchmark
output is deterministic and byte-stable up to JSON formatting.

## 13. Non-goals

- Not a routing protocol; no wire format, no interoperability.
- Not a biological model; no claim about real mycelium.
- Not a performance claim about any real network, fungus, or product.
- No credentials, no network access, no third-party dependencies:
  Python standard library only.
