"""Tests for Slice B: CLI exit codes, core-absent refusal, bench averaging.

These tests must pass whether or not Slice A (mycelium/core.py and
mycelium/__init__.py) has merged yet:
- usage/refusal/averaging tests use fakes or monkeypatching only;
- the one real-core smoke test skips gracefully if the core is absent.
No benchmark number is ever asserted from a fake as if it were real.
"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mycelium import cli  # noqa: E402  (namespace package pre-merge is fine)


def fake_run_scenario(name, seed=42, ticks=200, n_nodes=60):
    """Deterministic fake honouring the CONTRACT.md result shape.

    Values vary with the seed so averaging is actually exercised.
    recovery_ticks is None for one seed to exercise None handling.
    """
    offset = seed - 42
    return {
        "scenario": name,
        "seed": seed,
        "ticks": ticks,
        "event_tick": ticks // 2,
        "routers": {
            "mycelium": {
                "success_rate": 0.80 + 0.02 * offset,
                "success_pre": 0.90,
                "success_post": 0.70 + 0.02 * offset,
                "mean_length": 30.0 + offset,
                "mean_stretch": 1.20,
                "maintenance_cost": 100.0 + 10 * offset,
                "recovery_ticks": None if offset == 0 else 10 * offset,
            },
            "static": {
                "success_rate": 0.50,
                "success_pre": 0.90,
                "success_post": 0.10,
                "mean_length": 28.0,
                "mean_stretch": 1.10,
                "maintenance_cost": 0.0,
                "recovery_ticks": None,
            },
            "oracle": {
                "success_rate": 1.00,
                "success_pre": 1.00,
                "success_post": 1.00,
                "mean_length": 25.0,
                "mean_stretch": 1.00,
                "maintenance_cost": 0.0,
                "recovery_ticks": 0,
            },
        },
    }


def run_cli(argv):
    """Run cli.main capturing stdout/stderr; return (code, out, err)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class UsageExitCodeTests(unittest.TestCase):
    def test_no_command_is_usage_error(self):
        code, _, err = run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("command is required", err)

    def test_unknown_command_is_usage_error(self):
        code, _, _ = run_cli(["frobnicate"])
        self.assertEqual(code, 2)

    def test_scenario_without_name_is_usage_error(self):
        code, _, _ = run_cli(["scenario"])
        self.assertEqual(code, 2)

    def test_scenario_with_unknown_name_is_usage_error(self):
        code, _, _ = run_cli(["scenario", "earthquake"])
        self.assertEqual(code, 2)

    def test_help_is_success(self):
        code, out, _ = run_cli(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("demo", out)
        self.assertIn("bench", out)
        self.assertIn("scenario", out)

    def test_bench_with_too_few_seeds_is_usage_error(self):
        with mock.patch.object(cli, "_load_run_scenario",
                               return_value=fake_run_scenario):
            code, _, err = run_cli(["bench", "--seeds", "3"])
        self.assertEqual(code, 2)
        self.assertIn("at least 5", err)

    def test_nonpositive_ticks_is_usage_error(self):
        code, _, _ = run_cli(["scenario", "stable", "--ticks", "0"])
        self.assertEqual(code, 2)


class CoreAbsentRefusalTests(unittest.TestCase):
    """Absent core => exit 2 with a clear message, never fake numbers."""

    def _refuse(self, argv):
        absent = cli.CoreAbsentError(
            "simulation core (mycelium/core.py) is unavailable: "
            "ModuleNotFoundError: No module named 'mycelium.core'. "
            "Refusing to run rather than fabricate numbers.")
        with mock.patch.object(cli, "_load_run_scenario",
                               side_effect=absent):
            return run_cli(argv)

    def test_bench_refuses_without_core(self):
        code, out, err = self._refuse(["bench"])
        self.assertEqual(code, 2)
        self.assertIn("refusing", err.lower())
        self.assertIn("core", err.lower())
        self.assertEqual(out.strip(), "")  # no fabricated JSON

    def test_demo_refuses_without_core(self):
        code, out, err = self._refuse(["demo"])
        self.assertEqual(code, 2)
        self.assertIn("refusing", err.lower())

    def test_scenario_refuses_without_core(self):
        code, out, err = self._refuse(["scenario", "failures"])
        self.assertEqual(code, 2)
        self.assertIn("refusing", err.lower())

    def test_run_bench_raises_without_core(self):
        absent = cli.CoreAbsentError("core unavailable")
        with mock.patch.object(cli, "_load_run_scenario",
                               side_effect=absent):
            with self.assertRaises(cli.CoreAbsentError):
                cli.run_bench()

    def test_loader_raises_core_absent_for_missing_module(self):
        # Simulate the import failing, whatever state the merge is in.
        with mock.patch.dict(sys.modules, {"mycelium.core": None}):
            with self.assertRaises(cli.CoreAbsentError):
                cli._load_run_scenario()


class BenchAveragingTests(unittest.TestCase):
    def test_average_results_with_fake_data(self):
        runs = [fake_run_scenario("failures", seed=s)
                for s in (42, 43, 44)]
        averaged = cli.average_results(runs)
        mycelium = averaged["mycelium"]
        # success_rate: 0.80, 0.82, 0.84 -> 0.82
        self.assertAlmostEqual(mycelium["success_rate"], 0.82)
        # mean_length: 30, 31, 32 -> 31
        self.assertAlmostEqual(mycelium["mean_length"], 31.0)
        # recovery_ticks: None, 10, 20 -> 15 (None excluded, not 0)
        self.assertAlmostEqual(mycelium["recovery_ticks"], 15.0)
        # static never recovers -> None, never a misleading 0
        self.assertIsNone(averaged["static"]["recovery_ticks"])
        self.assertAlmostEqual(averaged["oracle"]["mean_stretch"], 1.0)

    def test_run_bench_covers_three_scenarios_five_seeds(self):
        payload = cli.run_bench(run_scenario_fn=fake_run_scenario)
        self.assertTrue(payload["simulation"])
        self.assertEqual(len(payload["seeds"]), 5)
        self.assertEqual(set(payload["scenarios"]),
                         {"stable", "failures", "shifting"})
        for scenario in payload["scenarios"].values():
            self.assertEqual(len(scenario["runs"]), 5)
            self.assertIn("mycelium", scenario["averaged"])
        json.dumps(payload)  # must be JSON-serialisable

    def test_bench_cli_prints_json_and_writes_on_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "results.json"
            with mock.patch.object(cli, "_load_run_scenario",
                                   return_value=fake_run_scenario):
                code, out, _ = run_cli(
                    ["bench", "--output", str(destination)])
            self.assertEqual(code, 0)
            printed = json.loads(out)
            written = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(printed, written)
            self.assertEqual(len(printed["seeds"]), 5)

    def test_bench_cli_without_write_creates_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cli, "_repo_root",
                                   return_value=Path(tmp)):
                with mock.patch.object(cli, "_load_run_scenario",
                                       return_value=fake_run_scenario):
                    code, out, _ = run_cli(["bench"])
            self.assertEqual(code, 0)
            self.assertFalse((Path(tmp) / "bench" / "results.json").exists())
            json.loads(out)

    def test_scenario_cli_prints_json(self):
        with mock.patch.object(cli, "_load_run_scenario",
                               return_value=fake_run_scenario):
            code, out, _ = run_cli(["scenario", "shifting", "--seed", "7"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["scenario"], "shifting")
        self.assertEqual(payload["seed"], 7)

    def test_demo_cli_prints_summary(self):
        with mock.patch.object(cli, "_load_run_scenario",
                               return_value=fake_run_scenario):
            code, out, _ = run_cli(["demo"])
        self.assertEqual(code, 0)
        self.assertIn("simulation only", out)
        for router in ("mycelium", "static", "oracle"):
            self.assertIn(router, out)

    def test_runtime_error_is_exit_1_not_refusal(self):
        def boom(name, seed=42, ticks=200, n_nodes=60):
            raise ValueError("boom")

        with mock.patch.object(cli, "_load_run_scenario",
                               return_value=boom):
            code, _, err = run_cli(["scenario", "stable"])
        self.assertEqual(code, 1)
        self.assertIn("boom", err)


class LauncherTests(unittest.TestCase):
    def test_bin_mycelium_exists_with_shebang(self):
        launcher = REPO_ROOT / "bin" / "mycelium"
        self.assertTrue(launcher.is_file())
        first_line = launcher.read_text(encoding="utf-8").splitlines()[0]
        self.assertTrue(first_line.startswith("#!"))
        self.assertIn("python3", first_line)

    def test_bin_mycelium_usage_from_repo_root(self):
        # Via sys.executable so the test does not depend on the exec bit
        # surviving transport; the exec bit itself is set locally and
        # fixed at integration if the API push drops it.
        completed = subprocess.run(
            [sys.executable, str(REPO_ROOT / "bin" / "mycelium")],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 2)

    def test_bench_wrapper_exists(self):
        self.assertTrue((REPO_ROOT / "bench" / "run_bench.py").is_file())


class RealCoreSmokeTests(unittest.TestCase):
    def test_real_scenario_if_core_present(self):
        try:
            run_scenario = cli._load_run_scenario()
        except cli.CoreAbsentError:
            self.skipTest("core (Slice A) not merged yet; refusal path "
                          "is covered by CoreAbsentRefusalTests")
        result = run_scenario("stable", seed=42, ticks=20, n_nodes=30)
        self.assertEqual(result["scenario"], "stable")
        for router in ("mycelium", "static", "oracle"):
            self.assertIn(router, result["routers"])


if __name__ == "__main__":
    unittest.main()
