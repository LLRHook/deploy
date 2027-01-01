"""Temporary, synthetic project trees only. No provider, network or build required."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import root_plan as plan


class RootPlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, value=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        return path

    def roots(self, **options):
        return {item["path"]: item for item in plan.inspect(self.root, **options)["roots"]}

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "root_plan.py"), str(self.root), *args],
                              capture_output=True, encoding="utf-8", timeout=12)

    def test_nested_workspace_and_nearest_lockfile(self):
        self.write("pnpm-workspace.yaml")
        self.write("pnpm-lock.yaml")
        self.write("apps/ui/package.json", {"dependencies": {"next": "fixture", "react": "fixture"}})
        self.write("apps/api/package.json", {"dependencies": {"express": "fixture"}})
        self.write("apps/api/package-lock.json")
        self.write("apps/api/yarn.lock")
        self.write("packages/sub/package.json", {"devDependencies": {"react": "*"}})
        items = self.roots()
        self.assertEqual(list(items), [".", "apps/api", "apps/ui", "packages/sub"])
        self.assertEqual(items["."]["role"], "Workspace")
        self.assertEqual(items["apps/ui"]["stack"], ["Next.js"])
        self.assertEqual(items["apps/ui"]["lockfiles"], ["pnpm-lock.yaml"])
        self.assertEqual(items["apps/api"]["lockfiles"], ["apps/api/package-lock.json", "apps/api/yarn.lock"])
        self.assertEqual(items["apps/api"]["role"], "Service")
        self.assertTrue(any("Multiple" in note for note in items["apps/api"]["notes"]))
        self.assertEqual(items["packages/sub"]["role"], "Package")

    def test_device_framework_beats_react(self):
        self.write("package.json", {"dependencies": {"expo": "fixture", "react": "fixture"}})
        self.assertEqual(self.roots()["."]["role"], "Device app")

    def test_multiple_runtime_signals_keep_both(self):
        self.write("go.mod")
        self.write("main.go")
        self.write("Dockerfile")
        self.write("next.config.mjs")
        entry = self.roots()["."]
        self.assertEqual(entry["role"], "Mixed")
        self.assertEqual(entry["stack"], ["Next.js", "Go", "Docker"])

    def test_runtime_markers_are_not_claims_about_deployability(self):
        cases = [("rust", "Cargo.toml"), ("python", "pyproject.toml"), ("jvm", "pom.xml"),
                 ("dotnet", "Sample.csproj"), ("ios", "Package.swift")]
        for folder, marker in cases:
            self.write(f"{folder}/{marker}")
        self.write("container/compose.yaml")
        self.write("static/index.html")
        items = self.roots()
        for folder, _ in cases:
            self.assertEqual(items[folder]["role"], "Review")
        self.assertEqual(items["container"]["role"], "Container")
        self.assertEqual(items["static"]["role"], "Static")

    def test_only_open_one_package_manifest_never_print_its_contents(self):
        self.write("package.json", {
            "scripts": {"build": "DO_NOT_PRINT", "dev": False, "other": "NEVER_RUN"},
            "dependencies": {"react": "HIDDEN_VERSION", "UNRELATED": "fixture"},
        })
        self.write("Dockerfile", "DO_NOT_READ")
        self.write(".env.example", "SYNTHETIC_ONLY=DO_NOT_READ")
        self.write(".deploy.json", "DO_NOT_READ")
        opened = []
        original = Path.open

        def track(path, *args, **kwargs):
            opened.append(path.name)
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", track):
            report = plan.inspect(self.root)
        self.assertEqual(opened, ["package.json"])
        self.assertEqual(report["roots"][0]["scripts"], ["build"])
        self.assertEqual(report["roots"][0]["role"], "Web")
        for data in [json.dumps(report), plan.render_text(report), plan.render_html(report)]:
            for value in ("DO_NOT_PRINT", "NEVER_RUN", "UNRELATED", "HIDDEN_VERSION", "SYNTHETIC_ONLY", "DO_NOT_READ"):
                self.assertNotIn(value, data)
            self.assertNotIn(str(self.root), data)

    def test_invalid_package_does_not_hide_independent_marker(self):
        for value in ("not-json", "[]", "[" * 3000, " " * (plan.MANIFEST_LIMIT + 1)):
            self.write("package.json", value)
            self.write("next.config.ts")
            item = self.roots()["."]
            self.assertIn("Next.js", item["stack"])
            self.assertIn("package.json", item["notes"][0])

    def test_nonobject_fields_and_dev_server_do_not_invent_a_service(self):
        self.write("package.json", {"dependencies": True, "scripts": ["start"],
                                    "devDependencies": {"fastify": "only-dev"}})
        item = self.roots()["."]
        self.assertEqual(item["role"], "Package")
        self.assertEqual(item["scripts"], [])

    def test_empty_project(self):
        self.assertEqual(self.roots(), {})

    def test_hidden_and_generated_children_are_skipped(self):
        for directory in ("node_modules", ".cache", ".git", "venv", "target", "build", "dist"):
            self.write(directory + "/package.json", {})
        self.write("true app/index.html")
        self.assertEqual(list(self.roots()), ["true app"])

    def test_depth_and_limits_are_reported(self):
        self.write("apps/web/package.json", {})
        self.write("apps/api/requirements.txt")
        self.assertEqual(plan.inspect(self.root, depth=1)["belowDepth"], 2)
        self.assertEqual(len(self.roots(depth=2)), 2)
        with self.assertRaises(ValueError):
            self.roots(depth=9)
        for cap in ("MAX_ENTRIES", "MAX_FOLDERS"):
            with patch.object(plan, cap, 1):
                self.assertTrue(plan.inspect(self.root)["issues"])

    def test_inaccessible_child_is_reported_and_sibling_survives(self):
        self.write("apps/broken/package.json", {})
        self.write("apps/good/index.html")
        scan = plan.os.scandir

        def fail_one(path):
            if path.name == "broken":
                raise PermissionError()
            return scan(path)
        with patch.object(plan.os, "scandir", fail_one):
            report = plan.inspect(self.root)
        self.assertEqual(report["roots"][0]["path"], "apps/good")
        self.assertIn("apps/broken", report["issues"][0])

    def test_links_are_never_followed(self):
        target = self.write("target/source.txt", {"dependencies": {"next": "fixture"}})
        try:
            (self.root / "package.json").symlink_to(target)
            (self.root / "other").symlink_to(target.parent, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        report = plan.inspect(self.root)
        self.assertFalse(report["roots"])
        self.assertEqual(report["linksSkipped"], 2)
        with self.assertRaises(ValueError):
            plan.inspect(self.root / "other")

    def test_template_escapes_literal_markup_and_handles_unicode(self):
        report = plan.inspect(self.root)
        report["issues"] = ["<bad> / 東京 </script>"]
        html = plan.render_html(report)
        self.assertNotIn("<bad>", html)
        self.assertEqual(html.count("</script>"), 2)
        data = html.split('id="data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(data), report)

    def test_cli_outputs_and_non_clobbering(self):
        self.write("app with space/東京/package.json", {"scripts": {"dev": "placeholder"}})
        report = plan.inspect(self.root)
        for fmt, expected in (("text", plan.render_text(report)), ("html", plan.render_html(report))):
            result = self.cli("--format", fmt)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.rstrip(), expected.rstrip())
        self.assertEqual(json.loads(self.cli("--format", "json").stdout), report)
        dest = self.root / "plan.txt"
        self.assertEqual(self.cli("--output", dest).returncode, 0)
        original = dest.read_bytes()
        self.assertNotEqual(self.cli("--format", "json", "--output", dest).returncode, 0)
        self.assertEqual(dest.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
