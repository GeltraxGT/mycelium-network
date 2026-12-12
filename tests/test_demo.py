"""Slice C: the self-contained in-browser simulation demo."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

REQUIRED_IDS = [
    "sim-canvas",
    "loading",
    "btn-toggle",
    "btn-step",
    "btn-kill",
    "btn-shift",
    "btn-reset",
    "stat-tick",
    "stat-success",
    "stat-success-overall",
    "stat-hyphae",
    "stat-maintenance",
    "stat-alive",
    "stat-status",
]


def read(path):
    return path.read_text(encoding="utf-8")


class TestDemoFiles(unittest.TestCase):
    def test_files_exist(self):
        for path in (
            ROOT / "index.html",
            WEB / "index.html",
            WEB / "mycelium.js",
            WEB / "style.css",
        ):
            self.assertTrue(path.is_file(), f"missing {path}")

    def test_no_external_resources(self):
        # Zero external resources: no absolute web URLs anywhere in the
        # demo, and every src/href must be a local relative reference.
        for path in (ROOT / "index.html", WEB / "index.html",
                     WEB / "mycelium.js", WEB / "style.css"):
            text = read(path)
            self.assertNotIn("http://", text, path)
            self.assertNotIn("https://", text, path)
            self.assertNotIn("//cdn", text, path)
            for ref in re.findall(r'(?:src|href)\s*=\s*"([^"]*)"', text):
                if ref.startswith("data:"):  # inline, e.g. empty favicon
                    continue
                self.assertFalse(ref.startswith(("/", "//")), (path, ref))
                self.assertNotIn(":", ref, (path, ref))

    def test_local_assets_referenced(self):
        html = read(WEB / "index.html")
        self.assertIn('src="mycelium.js"', html)
        self.assertIn('href="style.css"', html)

    def test_labelled_as_simulation(self):
        html = read(WEB / "index.html").lower()
        self.assertIn("simulation", html)
        self.assertIn("in-browser simulation", html)
        # Honest scope: mirror of the rules, not byte-identical.
        self.assertIn("not byte-identical", html)
        js = read(WEB / "mycelium.js").lower()
        self.assertIn("simulation", js)

    def test_root_redirects_to_web(self):
        html = read(ROOT / "index.html")
        self.assertIn('url=web/', html)
        self.assertIn('href="web/"', html)

    def test_key_element_ids_present(self):
        html = read(WEB / "index.html")
        for element_id in REQUIRED_IDS:
            self.assertIn(f'id="{element_id}"', html, element_id)

    def test_controls_are_real_buttons(self):
        html = read(WEB / "index.html")
        for element_id in ("btn-toggle", "btn-step", "btn-kill",
                           "btn-shift", "btn-reset"):
            self.assertRegex(
                html, rf'<button[^>]*id="{element_id}"', element_id)

    def test_accessibility_hooks(self):
        html = read(WEB / "index.html")
        self.assertIn('aria-live="polite"', html)       # event status text
        self.assertIn('tabindex="0"', html)             # focusable canvas
        self.assertIn("aria-label", html)
        self.assertIn('role="status"', html)            # loading state
        js = read(WEB / "mycelium.js")
        self.assertIn("prefers-reduced-motion", js)     # no auto-run
        self.assertIn("keydown", js)                    # keyboard control

    def test_simulation_rules_present(self):
        js = read(WEB / "mycelium.js")
        for token in ("mulberry32",        # deterministic seed
                      "N_NODES = 60",      # ~60 nodes
                      "route(",            # thickness-biased Dijkstra
                      "DECAY", "DEPOSIT", "PRUNE_THRESHOLD",
                      "killNodes", "shiftResources", "maintenance"):
            self.assertIn(token, js, token)

    def test_counters_in_words(self):
        html = read(WEB / "index.html")
        for label in ("Tick", "Routing success", "Active hyphae",
                      "Maintenance cost", "Nodes alive"):
            self.assertIn(label, html, label)


if __name__ == "__main__":
    unittest.main()
