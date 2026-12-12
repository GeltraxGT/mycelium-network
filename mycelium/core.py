"""Fungal (mycelium) routing simulation.

Hyphae grow toward resources, thicken on successful paths, and prune when
unused.  Benchmarked honestly against oracle Dijkstra (full candidate graph,
current state) and static routing (snapshot routes, never adapts) under node
failures and shifting resources.

Simulation only: a stylised model of fungal network adaptation, not a claim
about real fungi or a production routing protocol.  Python stdlib only.
Deterministic per seed.

Model summary
-------------
* A :class:`World` is a set of nodes in a 100x100 field.  Candidate edges
  join nodes within ``radius`` of each other (plus the minimum bridging
  edges needed to keep the candidate graph connected).  A few nodes hold
  resources; the rest issue routing queries toward the nearest resource.
* :class:`MyceliumRouter` maintains a sparse subset of the candidate edges
  as living hyphae, each with a thickness.  Routing minimises
  ``length / (1 + thickness)`` so well-used highways attract traffic even
  when they are not geometrically shortest -- which is why its stretch
  against the oracle is honestly above 1.0.  Each :meth:`step` routes the
  tick's queries to the *current* resources, reinforces successful paths by
  ``deposit / path_length`` per edge, decays every hypha, prunes hyphae
  below a thickness threshold, and grows: components cut off from every
  resource sprout a candidate edge toward the resource gradient, and a few
  exploratory hyphae grow from random nodes toward resources.  Growth is
  probabilistic and budgeted, so recovery after failures or resource shifts
  takes ticks, not zero time, and may not happen at all.
* :class:`StaticRouter` snapshots one shortest path per node on the initial
  graph and replays it forever.  Dead nodes on the path or relocated
  resources break it.
* :func:`oracle_route` is Dijkstra on the full candidate graph with current
  alive/resources: the best any router restricted to candidate edges can do,
  at the price of maintaining the whole graph.

Maintenance cost is ``sum(length * thickness)`` over living hyphae for the
mycelium router, and ``sum(length)`` over the alive candidate graph (unit
thickness) for static/oracle, which rely on the full graph being there.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field

__all__ = [
    "World",
    "make_world",
    "shortest_path",
    "MyceliumRouter",
    "StaticRouter",
    "oracle_route",
    "run_scenario",
]

FIELD_SIZE = 100.0
MAX_THICKNESS = 4.0
# A freshly grown hypha starts thin: it must be reinforced by successful
# traffic or it decays below the prune threshold and disappears.
GROWTH_THICKNESS_FRACTION = 0.2
# Exploratory sprouting is much rarer than repair growth: a healthy network
# mostly maintains itself, it does not densify toward the full graph.
EXPLORATION_FACTOR = 0.2


@dataclass
class World:
    positions: list[tuple[float, float]]
    candidates: list[tuple[int, int, float]]  # (u, v, length), u < v
    resources: set[int]
    alive: set[int]
    # adjacency: node -> list of (neighbour, length); rebuilt lazily by users
    _adjacency: dict[int, list[tuple[int, float]]] = field(
        default_factory=dict, repr=False, compare=False
    )

    def adjacency(self) -> dict[int, list[tuple[int, float]]]:
        if not self._adjacency:
            adj: dict[int, list[tuple[int, float]]] = {
                i: [] for i in range(len(self.positions))
            }
            for u, v, length in self.candidates:
                adj[u].append((v, length))
                adj[v].append((u, length))
            for neighbours in adj.values():
                neighbours.sort()
            self._adjacency = adj
        return self._adjacency


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def make_world(seed=42, n_nodes=60, radius=28.0, n_resources=4) -> World:
    """Create a deterministic world.

    Nodes are placed uniformly in a 100x100 field.  Candidate edges join
    pairs within ``radius``; if that graph is disconnected, the closest
    pair of nodes across each pair of components is bridged (the minimum
    extra edges, Kruskal-style) so the candidate graph is always connected.
    Resources are chosen by farthest-point sampling so they are spread out.
    """
    if n_nodes < 2:
        raise ValueError("n_nodes must be at least 2")
    if not 1 <= n_resources < n_nodes:
        raise ValueError("n_resources must be between 1 and n_nodes - 1")
    rng = random.Random(seed)
    positions = [
        (rng.uniform(0.0, FIELD_SIZE), rng.uniform(0.0, FIELD_SIZE))
        for _ in range(n_nodes)
    ]

    pairs = []
    for u in range(n_nodes):
        for v in range(u + 1, n_nodes):
            pairs.append((_dist(positions[u], positions[v]), u, v))
    pairs.sort()

    candidates: list[tuple[int, int, float]] = []
    parent = list(range(n_nodes))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # All in-radius pairs are candidates; union-find tracks connectivity so
    # bridging edges can be added afterwards only where still needed.
    for length, u, v in pairs:
        if length <= radius:
            candidates.append((u, v, length))
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
    for length, u, v in pairs:  # shortest first: minimal bridges
        ru, rv = find(u), find(v)
        if ru != rv:
            candidates.append((u, v, length))
            parent[ru] = rv
    candidates.sort()

    # Farthest-point sampling for spread-out resources.
    resources = {rng.randrange(n_nodes)}
    while len(resources) < n_resources:
        best_node, best_key = None, None
        for node in range(n_nodes):
            if node in resources:
                continue
            nearest = min(_dist(positions[node], positions[r]) for r in resources)
            key = (nearest, -node)  # deterministic tie-break
            if best_key is None or key > best_key:
                best_node, best_key = node, key
        resources.add(best_node)

    return World(
        positions=positions,
        candidates=candidates,
        resources=resources,
        alive=set(range(n_nodes)),
    )


def shortest_path(world, source, targets, edge_cost=None, allowed=None):
    """Dijkstra from ``source`` to the nearest of ``targets``.

    Only alive nodes are traversed.  ``allowed`` optionally restricts edges
    to a set of ``(u, v)`` pairs with ``u < v``.  ``edge_cost(u, v, length)``
    optionally overrides the cost of traversing an edge (default: its
    geometric length).  Returns ``(path, length)`` where ``length`` is the
    geometric length of the path regardless of ``edge_cost``, or ``None``
    when no target is reachable.
    """
    targets = set(targets)
    if source not in world.alive:
        return None
    if source in targets:
        return ([source], 0.0)
    adjacency = world.adjacency()
    # best[node] = (cost, geometric_length, predecessor)
    best: dict[int, tuple[float, float, int]] = {source: (0.0, 0.0, -1)}
    heap: list[tuple[float, int]] = [(0.0, source)]
    settled: set[int] = set()
    found = None
    while heap:
        cost, node = heapq.heappop(heap)
        if node in settled:
            continue
        settled.add(node)
        if node in targets:
            found = node
            break
        _, geo, _ = best[node]
        for neighbour, length in adjacency[node]:
            if neighbour not in world.alive or neighbour in settled:
                continue
            if allowed is not None:
                key = (node, neighbour) if node < neighbour else (neighbour, node)
                if key not in allowed:
                    continue
            step = edge_cost(node, neighbour, length) if edge_cost else length
            new_cost = cost + step
            if neighbour not in best or new_cost < best[neighbour][0]:
                best[neighbour] = (new_cost, geo + length, node)
                heapq.heappush(heap, (new_cost, neighbour))
    if found is None:
        return None
    path = []
    node = found
    while node != -1:
        path.append(node)
        node = best[node][2]
    path.reverse()
    return (path, best[found][1])


def _path_length(world, path) -> float:
    lengths = getattr(world, "_lengths_cache", None)
    if lengths is None:
        lengths = {(u, v): length for u, v, length in world.candidates}
        world._lengths_cache = lengths
    total = 0.0
    for a, b in zip(path, path[1:]):
        total += lengths[(a, b) if a < b else (b, a)]
    return total


class MyceliumRouter:
    """Adaptive fungal router over a sparse, living subset of candidates.

    The initial network is the minimum spanning tree of the candidate graph
    plus every node's nearest-neighbour edge and each resource's two nearest
    edges, all at ``initial_thickness``: connected, but far sparser (and
    cheaper to maintain) than the full candidate graph.  From there the
    network thickens, prunes and grows per :meth:`step`.

    Reads ``world.alive`` / ``world.resources`` live, so external events
    (node deaths, resource moves) are felt on the next route/step.
    """

    def __init__(self, world, seed=42, decay=0.02, deposit=1.0,
                 prune_threshold=0.05, growth_rate=0.5, initial_thickness=1.0):
        self.world = world
        self.decay = decay
        self.deposit = deposit
        self.prune_threshold = prune_threshold
        self.growth_rate = growth_rate
        self.initial_thickness = initial_thickness
        self._rng = random.Random(seed)
        self._lengths = {(u, v): length for u, v, length in world.candidates}
        self._thickness: dict[tuple[int, int], float] = {}
        for edge in self._initial_edges():
            self._thickness[edge] = initial_thickness

    # -- initial network -------------------------------------------------
    def _initial_edges(self) -> set[tuple[int, int]]:
        world = self.world
        edges: set[tuple[int, int]] = set()
        # Minimum spanning tree (Kruskal) over candidate edges.
        parent = list(range(len(world.positions)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for u, v, _ in sorted(world.candidates, key=lambda e: (e[2], e[0], e[1])):
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
                edges.add((u, v))
        # Each node's nearest candidate neighbour; each resource's two nearest.
        adjacency = world.adjacency()
        for node, neighbours in adjacency.items():
            if neighbours:
                nearest = min(neighbours, key=lambda nb: (nb[1], nb[0]))[0]
                edges.add((min(node, nearest), max(node, nearest)))
        for resource in world.resources:
            for neighbour, _ in sorted(
                adjacency[resource], key=lambda nb: (nb[1], nb[0])
            )[:2]:
                edges.add((min(resource, neighbour), max(resource, neighbour)))
        return edges

    # -- queries ---------------------------------------------------------
    def active_edges(self) -> list[tuple[int, int, float, float]]:
        """Living hyphae as ``(u, v, length, thickness)``, sorted.

        Edges with a dead endpoint are not living hyphae and are excluded
        (they are dropped entirely on the next :meth:`step`).
        """
        alive = self.world.alive
        return sorted(
            (u, v, self._lengths[(u, v)], thickness)
            for (u, v), thickness in self._thickness.items()
            if u in alive and v in alive
        )

    def route(self, source, targets=None) -> list[int] | None:
        """Route to the nearest current resource (or ``targets``).

        Minimises ``length / (1 + thickness)`` over active hyphae, so thick
        highways attract detours.  Does not mutate any state.
        """
        if targets is None:
            targets = self.world.resources
        allowed = self._thickness  # membership test only; dead nodes filtered in Dijkstra
        thickness = self._thickness

        def cost(u, v, length):
            key = (u, v) if u < v else (v, u)
            return length / (1.0 + thickness[key])

        result = shortest_path(
            self.world, source, targets, edge_cost=cost, allowed=allowed
        )
        return result[0] if result else None

    def maintenance_cost(self) -> float:
        alive = self.world.alive
        return sum(
            self._lengths[edge] * t
            for edge, t in self._thickness.items()
            if edge[0] in alive and edge[1] in alive
        )

    def total_length(self) -> float:
        alive = self.world.alive
        return sum(
            self._lengths[edge]
            for edge in self._thickness
            if edge[0] in alive and edge[1] in alive
        )

    # -- adaptation ------------------------------------------------------
    def step(self, queries) -> dict:
        """Advance one tick.

        Routes each query source to a current resource, reinforces every
        successful path by ``deposit / path_length`` per hypha (capped at
        ``MAX_THICKNESS``), decays all hyphae by ``decay``, prunes those
        below ``prune_threshold`` (and any touching dead nodes), then grows
        new hyphae (see module docstring).  Returns
        ``{"total", "success", "mean_length"}`` with ``mean_length`` the
        mean geometric length of successful paths, 0.0 if none succeeded.
        """
        world = self.world
        queries = list(queries)
        successes = []
        for source in queries:
            path = self.route(source)
            if path is not None:
                successes.append(path)
        for path in successes:
            if len(path) < 2:
                continue
            amount = self.deposit / _path_length(world, path)
            for a, b in zip(path, path[1:]):
                key = (a, b) if a < b else (b, a)
                self._thickness[key] = min(
                    MAX_THICKNESS, self._thickness[key] + amount
                )
        # Decay and prune.
        keep = 1.0 - self.decay
        self._thickness = {
            edge: t * keep
            for edge, t in self._thickness.items()
            if t * keep >= self.prune_threshold
            and edge[0] in world.alive
            and edge[1] in world.alive
        }
        self._grow()
        lengths = [_path_length(world, p) for p in successes]
        return {
            "total": len(queries),
            "success": len(successes),
            "mean_length": sum(lengths) / len(lengths) if lengths else 0.0,
        }

    def _resource_distance(self, node: int) -> float:
        """Euclidean distance to the nearest current resource (the gradient
        hyphae can sense; deliberately not graph distance)."""
        pos = self.world.positions[node]
        return min(
            (_dist(pos, self.world.positions[r]) for r in self.world.resources),
            default=math.inf,
        )

    def _activate(self, u: int, v: int) -> None:
        key = (u, v) if u < v else (v, u)
        if key not in self._thickness:
            self._thickness[key] = max(
                self.prune_threshold * 2.0,
                self.initial_thickness * GROWTH_THICKNESS_FRACTION,
            )

    def _grow(self) -> None:
        world = self.world
        if not world.resources:
            return
        rng = self._rng
        adjacency = world.adjacency()

        # Repair: each active component cut off from every resource sprouts
        # one candidate edge toward the resource gradient, with probability
        # growth_rate.  One edge per component per tick keeps recovery
        # gradual: a fragment may need several merges to reach a resource.
        neighbours: dict[int, list[int]] = {n: [] for n in world.alive}
        for (u, v) in self._thickness:
            if u in world.alive and v in world.alive:
                neighbours[u].append(v)
                neighbours[v].append(u)
        seen: set[int] = set()
        for start in sorted(world.alive):
            if start in seen:
                continue
            component = []
            stack = [start]
            seen.add(start)
            while stack:
                node = stack.pop()
                component.append(node)
                for nb in neighbours[node]:
                    if nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
            if any(node in world.resources for node in component):
                continue
            component_set = set(component)
            best = None  # (outside resource distance, edge)
            for node in component:
                for nb, _ in adjacency[node]:
                    if nb in world.alive and nb not in component_set:
                        key = (self._resource_distance(nb), min(node, nb), max(node, nb))
                        if best is None or key < best[0]:
                            best = (key, node, nb)
            if best is not None and rng.random() < self.growth_rate:
                self._activate(best[1], best[2])

        # Exploration: a small budget of attempts to grow a shortcut from a
        # random alive node toward the resource gradient.  This is what
        # re-aims the network after resources shift; unused sprouts decay
        # and are pruned, so the network does not densify without bound.
        attempts = max(1, len(world.alive) // 30)
        alive_sorted = sorted(world.alive)
        for _ in range(attempts):
            node = alive_sorted[rng.randrange(len(alive_sorted))]
            here = self._resource_distance(node)
            options = []
            for nb, _ in adjacency[node]:
                if nb not in world.alive:
                    continue
                key = (node, nb) if node < nb else (nb, node)
                if key in self._thickness:
                    continue
                progress = here - self._resource_distance(nb)
                if progress > 1.0:
                    options.append((progress, nb))
            if options and rng.random() < self.growth_rate * EXPLORATION_FACTOR:
                options.sort(reverse=True)
                self._activate(node, options[0][1])


class StaticRouter:
    """Snapshot routing: shortest paths on the initial graph, forever.

    Never adapts.  If any node on the snapshot path has died, the route
    fails; if resources have moved, the route still ends at the old
    resource (so it no longer reaches a current resource).  Reads
    ``world.alive`` live only to notice deaths.
    """

    def __init__(self, world):
        self.world = world
        self._paths: dict[int, list[int] | None] = {}
        for node in range(len(world.positions)):
            result = shortest_path(world, node, world.resources)
            self._paths[node] = result[0] if result else None

    def route(self, source, targets=None) -> list[int] | None:
        path = self._paths.get(source)
        if path is None:
            return None
        if any(node not in self.world.alive for node in path):
            return None
        if targets is not None and path[-1] not in set(targets):
            return None
        return list(path)


def oracle_route(world, source, targets=None) -> list[int] | None:
    """Dijkstra on the full candidate graph, current alive/resources."""
    if targets is None:
        targets = world.resources
    result = shortest_path(world, source, targets)
    return result[0] if result else None


def _relocate_resources(world: World) -> None:
    """Move every resource far from the old set, spread out (deterministic)."""
    old = sorted(world.resources)
    count = len(old)
    candidates = [n for n in sorted(world.alive) if n not in world.resources]
    chosen: list[int] = []
    while len(chosen) < count and candidates:
        def key(node):
            far_from_old = min(
                _dist(world.positions[node], world.positions[o]) for o in old
            )
            far_from_chosen = min(
                (_dist(world.positions[node], world.positions[c]) for c in chosen),
                default=math.inf,
            )
            # Primarily far from the old resources, secondarily spread.
            return (min(far_from_old, far_from_chosen), far_from_old, -node)

        best = max(candidates, key=key)
        chosen.append(best)
        candidates.remove(best)
    world.resources = set(chosen)


def run_scenario(name, seed=42, ticks=200, n_nodes=60) -> dict:
    """Run one benchmark scenario and return JSON-serialisable metrics.

    ``name`` is ``"stable"`` (no event), ``"failures"`` (~15% of non-resource
    nodes die at ``ticks // 2``; resources survive so the event measures
    routing damage, not resource loss) or ``"shifting"`` (resources relocate
    far from their old positions at ``ticks // 2``).

    Each tick, 12 alive non-resource sources (deterministic per seed, the
    same sources for every router) query for a current resource.  A query
    succeeds when the router returns a path ending at a current resource.
    Mycelium metrics are measured on the network as it stands at the start
    of the tick, then :meth:`MyceliumRouter.step` adapts it.

    ``mean_stretch`` is mean(path_length / oracle_length) over successes
    (oracle is 1.0 by construction).  ``maintenance_cost`` is the mean
    per-tick cost: ``sum(length * thickness)`` for mycelium,
    ``sum(length)`` over alive candidate edges for static/oracle.
    ``recovery_ticks`` is the start of the first 5-tick post-event window
    whose rolling success rate is >= 0.9, counted from the event tick
    (0 when the first window already qualifies), else ``None``.  For
    ``"stable"`` the same definition is applied at the midpoint.
    """
    if name not in ("stable", "failures", "shifting"):
        raise ValueError(f"unknown scenario: {name!r}")
    if ticks < 2:
        raise ValueError("ticks must be at least 2")
    world = make_world(seed=seed, n_nodes=n_nodes)
    mycelium = MyceliumRouter(world, seed=seed)
    static = StaticRouter(world)
    event_tick = ticks // 2
    query_rng = random.Random(seed * 100003 + 17)
    event_rng = random.Random(seed * 9176 + 5)
    queries_per_tick = 12

    # per router: list per tick of (successes, total, [lengths], [stretches])
    history: dict[str, list[tuple[int, int, list[float], list[float]]]] = {
        "mycelium": [],
        "static": [],
        "oracle": [],
    }
    maintenance: dict[str, list[float]] = {k: [] for k in history}

    for tick in range(ticks):
        if tick == event_tick:
            if name == "failures":
                victims_pool = sorted(world.alive - world.resources)
                n_kill = max(1, round(0.15 * n_nodes))
                victims = event_rng.sample(
                    victims_pool, min(n_kill, len(victims_pool))
                )
                world.alive -= set(victims)
            elif name == "shifting":
                _relocate_resources(world)

        sources_pool = sorted(world.alive - world.resources)
        sources = query_rng.sample(
            sources_pool, min(queries_per_tick, len(sources_pool))
        )
        oracle_paths = {s: oracle_route(world, s) for s in sources}
        oracle_lengths = {
            s: _path_length(world, p) if p else None
            for s, p in oracle_paths.items()
        }
        routed = {
            "mycelium": {s: mycelium.route(s) for s in sources},
            "static": {s: static.route(s) for s in sources},
            "oracle": oracle_paths,
        }
        for router_name, paths in routed.items():
            successes, lengths, stretches = 0, [], []
            for source in sources:
                path = paths[source]
                if path is not None and path[-1] in world.resources:
                    successes += 1
                    length = _path_length(world, path)
                    lengths.append(length)
                    oracle_len = oracle_lengths[source]
                    if oracle_len:
                        stretches.append(length / oracle_len)
            history[router_name].append(
                (successes, len(sources), lengths, stretches)
            )
        full_graph_cost = sum(
            length
            for u, v, length in world.candidates
            if u in world.alive and v in world.alive
        )
        maintenance["mycelium"].append(mycelium.maintenance_cost())
        maintenance["static"].append(full_graph_cost)
        maintenance["oracle"].append(full_graph_cost)

        mycelium.step(sources)

    routers = {}
    for router_name, ticks_history in history.items():
        def rate(rows):
            total = sum(r[1] for r in rows)
            return sum(r[0] for r in rows) / total if total else 0.0

        lengths = [x for r in ticks_history for x in r[2]]
        stretches = [x for r in ticks_history for x in r[3]]
        post = ticks_history[event_tick:]
        recovery = None
        window = min(5, len(post))
        for start in range(0, len(post) - window + 1):
            if rate(post[start:start + window]) >= 0.9:
                recovery = start
                break
        costs = maintenance[router_name]
        routers[router_name] = {
            "success_rate": rate(ticks_history),
            "success_pre": rate(ticks_history[:event_tick]),
            "success_post": rate(post),
            "mean_length": sum(lengths) / len(lengths) if lengths else 0.0,
            "mean_stretch": sum(stretches) / len(stretches) if stretches else 0.0,
            "maintenance_cost": sum(costs) / len(costs) if costs else 0.0,
            "recovery_ticks": recovery,
        }

    return {
        "scenario": name,
        "seed": seed,
        "ticks": ticks,
        "event_tick": event_tick,
        "routers": routers,
    }
