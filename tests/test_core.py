"""Tests for mycelium.core (Slice A). Simulation only."""

import json
import math
import unittest

from mycelium import (
    MyceliumRouter,
    StaticRouter,
    World,
    make_world,
    oracle_route,
    run_scenario,
    shortest_path,
)


def manual_world(positions, edges, resources):
    candidates = sorted(
        (min(u, v), max(u, v), math.hypot(
            positions[u][0] - positions[v][0],
            positions[u][1] - positions[v][1],
        ))
        for u, v in edges
    )
    return World(
        positions=positions,
        candidates=candidates,
        resources=set(resources),
        alive=set(range(len(positions))),
    )


def line_world():
    # 0 - 1 - 2 - 3(resource)
    return manual_world(
        [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0), (30.0, 0.0)],
        [(0, 1), (1, 2), (2, 3)],
        resources={3},
    )


class TestMakeWorld(unittest.TestCase):
    def test_deterministic_per_seed(self):
        a, b = make_world(seed=42), make_world(seed=42)
        self.assertEqual(a.positions, b.positions)
        self.assertEqual(a.candidates, b.candidates)
        self.assertEqual(a.resources, b.resources)
        self.assertNotEqual(a.positions, make_world(seed=43).positions)

    def test_candidate_graph_connected_and_well_formed(self):
        world = make_world(seed=7, n_nodes=80)
        self.assertEqual(world.alive, set(range(80)))
        for u, v, length in world.candidates:
            self.assertLess(u, v)
            self.assertGreater(length, 0)
        adjacency = world.adjacency()
        seen, stack = {0}, [0]
        while stack:
            node = stack.pop()
            for neighbour, _ in adjacency[node]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    stack.append(neighbour)
        self.assertEqual(seen, set(range(80)))

    def test_resources_spread_out(self):
        world = make_world(seed=42, n_resources=4)
        self.assertEqual(len(world.resources), 4)
        resources = sorted(world.resources)
        for i, a in enumerate(resources):
            for b in resources[i + 1:]:
                dist = math.hypot(
                    world.positions[a][0] - world.positions[b][0],
                    world.positions[a][1] - world.positions[b][1],
                )
                self.assertGreater(dist, 25.0)

    def test_connected_even_with_tiny_radius(self):
        world = make_world(seed=3, n_nodes=30, radius=1.0)
        for node in range(30):
            self.assertIsNotNone(oracle_route(world, node))

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            make_world(n_nodes=1)
        with self.assertRaises(ValueError):
            make_world(n_nodes=10, n_resources=10)
        with self.assertRaises(ValueError):
            make_world(n_nodes=10, n_resources=0)


class TestShortestPath(unittest.TestCase):
    def test_basic_path_and_length(self):
        world = line_world()
        path, length = shortest_path(world, 0, {3})
        self.assertEqual(path, [0, 1, 2, 3])
        self.assertAlmostEqual(length, 30.0)

    def test_source_is_target(self):
        self.assertEqual(shortest_path(line_world(), 3, {3}), ([3], 0.0))

    def test_allowed_restricts_edges(self):
        world = manual_world(
            [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0)],
            [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)],
            resources={3},
        )
        path, _ = shortest_path(world, 0, {3})
        self.assertEqual(path, [0, 3])  # diagonal is shortest
        path, length = shortest_path(
            world, 0, {3}, allowed={(0, 1), (1, 3), (0, 2), (2, 3)}
        )
        self.assertEqual(len(path), 3)
        self.assertAlmostEqual(length, 20.0)
        self.assertIsNone(shortest_path(world, 0, {3}, allowed=set()))

    def test_edge_cost_overrides_but_length_stays_geometric(self):
        world = manual_world(
            [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0)],
            [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)],
            resources={3},
        )
        # Make the diagonal prohibitively expensive.
        path, length = shortest_path(
            world, 0, {3},
            edge_cost=lambda u, v, l: 1000.0 if {u, v} == {0, 3} else l,
        )
        self.assertEqual(len(path), 3)
        self.assertAlmostEqual(length, 20.0)

    def test_dead_nodes_are_not_traversed(self):
        world = line_world()
        world.alive.discard(1)
        self.assertIsNone(shortest_path(world, 0, {3}))
        self.assertIsNone(shortest_path(world, 1, {3}))  # dead source


class TestMyceliumRouter(unittest.TestCase):
    def test_initial_network_sparse_subset_and_connected(self):
        world = make_world(seed=42)
        router = MyceliumRouter(world, seed=42)
        candidate_keys = {(u, v) for u, v, _ in world.candidates}
        active = router.active_edges()
        self.assertLess(len(active), len(world.candidates) // 2)
        for u, v, length, thickness in active:
            self.assertIn((u, v), candidate_keys)
            self.assertAlmostEqual(thickness, 1.0)
        for node in range(len(world.positions)):
            path = router.route(node)
            self.assertIsNotNone(path)
            self.assertIn(path[-1], world.resources)
        self.assertLess(
            router.maintenance_cost(),
            sum(length for _, _, length in world.candidates),
        )

    def test_route_does_not_mutate(self):
        router = MyceliumRouter(make_world(seed=42), seed=42)
        before = router.active_edges()
        for node in range(0, 60, 7):
            router.route(node)
        self.assertEqual(router.active_edges(), before)

    def test_maintenance_and_total_length_match_active_edges(self):
        router = MyceliumRouter(make_world(seed=42), seed=42)
        router.step([0, 1, 2, 3])
        active = router.active_edges()
        self.assertAlmostEqual(
            router.maintenance_cost(),
            sum(length * t for _, _, length, t in active),
        )
        self.assertAlmostEqual(
            router.total_length(), sum(length for _, _, length, _ in active)
        )

    def test_step_reinforces_successful_path(self):
        world = line_world()
        router = MyceliumRouter(world, seed=1, growth_rate=0.0)
        before = {(u, v): t for u, v, _, t in router.active_edges()}
        result = router.step([0])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["success"], 1)
        self.assertAlmostEqual(result["mean_length"], 30.0)
        after = {(u, v): t for u, v, _, t in router.active_edges()}
        for edge in [(0, 1), (1, 2), (2, 3)]:
            # deposit/path_length added, then 2% decay: still thicker.
            self.assertGreater(after[edge], before[edge])

    def test_decay_prunes_unused_hyphae(self):
        world = line_world()
        router = MyceliumRouter(
            world, seed=1, decay=0.99, growth_rate=0.0, prune_threshold=0.05
        )
        result = router.step([])
        self.assertEqual(result, {"total": 0, "success": 0, "mean_length": 0.0})
        self.assertEqual(router.active_edges(), [])
        self.assertIsNone(router.route(0))

    def test_thickness_is_capped(self):
        world = line_world()
        router = MyceliumRouter(world, seed=1, deposit=100.0, growth_rate=0.0)
        for _ in range(20):
            router.step([0])
        for _, _, _, thickness in router.active_edges():
            self.assertLessEqual(thickness, 4.0)

    def test_growth_repairs_after_failures(self):
        # Square with a long diagonal candidate that is not initially active
        # (MST + nearest neighbours use the sides).  Killing both side nodes
        # isolates node 0; repair growth must sprout the diagonal.
        world = manual_world(
            [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0)],
            [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)],
            resources={3},
        )
        router = MyceliumRouter(world, seed=1, growth_rate=1.0)
        self.assertNotIn((0, 3), {(u, v) for u, v, _, _ in router.active_edges()})
        world.alive -= {1, 2}
        self.assertIsNone(router.route(0))
        router.step([0])
        self.assertEqual(router.route(0), [0, 3])

    def test_no_growth_when_growth_rate_zero(self):
        world = manual_world(
            [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0)],
            [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)],
            resources={3},
        )
        router = MyceliumRouter(world, seed=1, growth_rate=0.0)
        world.alive -= {1, 2}
        for _ in range(10):
            router.step([0])
        self.assertIsNone(router.route(0))

    def test_dead_source_and_resource_source(self):
        world = line_world()
        router = MyceliumRouter(world, seed=1)
        self.assertEqual(router.route(3), [3])
        world.alive.discard(0)
        self.assertIsNone(router.route(0))

    def test_deterministic_per_seed(self):
        def run():
            world = make_world(seed=42)
            router = MyceliumRouter(world, seed=42)
            for tick in range(30):
                router.step([tick % 50, (tick * 7) % 50])
            return router.active_edges()

        self.assertEqual(run(), run())


class TestStaticAndOracle(unittest.TestCase):
    def test_static_breaks_on_death_and_shift(self):
        world = line_world()
        static = StaticRouter(world)
        self.assertEqual(static.route(0), [0, 1, 2, 3])
        world.alive.discard(2)
        self.assertIsNone(static.route(0))

        world = line_world()
        static = StaticRouter(world)
        world.resources = {0}  # resource relocates to the source itself
        path = static.route(1)
        self.assertEqual(path[-1], 3)  # still ends at the old resource
        self.assertNotIn(path[-1], world.resources)
        self.assertIsNone(static.route(1, targets={0}))

    def test_oracle_adapts_to_current_state(self):
        world = manual_world(
            [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0), (10.0, 10.0)],
            [(0, 1), (1, 3), (0, 2), (2, 3), (0, 3)],
            resources={3},
        )
        self.assertEqual(oracle_route(world, 0), [0, 3])
        world.alive.discard(3)
        world.resources = {1}
        self.assertEqual(oracle_route(world, 0), [0, 1])


class TestRunScenario(unittest.TestCase):
    def test_structure_and_json_serialisable(self):
        result = run_scenario("stable", seed=42, ticks=40)
        self.assertEqual(result["scenario"], "stable")
        self.assertEqual(result["seed"], 42)
        self.assertEqual(result["ticks"], 40)
        self.assertEqual(result["event_tick"], 20)
        self.assertEqual(set(result["routers"]), {"mycelium", "static", "oracle"})
        for metrics in result["routers"].values():
            self.assertEqual(
                set(metrics),
                {"success_rate", "success_pre", "success_post", "mean_length",
                 "mean_stretch", "maintenance_cost", "recovery_ticks"},
            )
            for key in ("success_rate", "success_pre", "success_post"):
                self.assertGreaterEqual(metrics[key], 0.0)
                self.assertLessEqual(metrics[key], 1.0)
        json.dumps(result)  # must not raise

    def test_invalid_scenario(self):
        with self.assertRaises(ValueError):
            run_scenario("earthquake")
        with self.assertRaises(ValueError):
            run_scenario("stable", ticks=1)

    def test_deterministic_per_seed(self):
        self.assertEqual(
            run_scenario("failures", seed=9, ticks=60),
            run_scenario("failures", seed=9, ticks=60),
        )

    def test_honest_tradeoffs_seed_42(self):
        stable = run_scenario("stable", seed=42)["routers"]
        # Mycelium loses to the oracle on stretch, wins on maintenance.
        self.assertGreater(stable["mycelium"]["mean_stretch"], 1.05)
        self.assertAlmostEqual(stable["oracle"]["mean_stretch"], 1.0)
        self.assertLess(
            stable["mycelium"]["maintenance_cost"],
            stable["oracle"]["maintenance_cost"] / 3,
        )
        self.assertEqual(stable["mycelium"]["success_rate"], 1.0)

        failures = run_scenario("failures", seed=42)["routers"]
        self.assertGreater(
            failures["mycelium"]["success_post"],
            failures["static"]["success_post"],
        )
        self.assertLess(failures["static"]["success_post"], 1.0)

        shifting = run_scenario("shifting", seed=42)["routers"]
        self.assertEqual(shifting["static"]["success_post"], 0.0)
        self.assertIsNone(shifting["static"]["recovery_ticks"])
        self.assertGreater(shifting["mycelium"]["success_post"], 0.9)
        self.assertGreater(
            shifting["mycelium"]["mean_stretch"],
            shifting["oracle"]["mean_stretch"],
        )


if __name__ == "__main__":
    unittest.main()
