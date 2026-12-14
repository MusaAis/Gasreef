"""Package metadata, the CI gate and the agent skill match the code."""

import importlib
import pathlib
import unittest

from gasreef.mcp_server import TOOLS

ROOT = pathlib.Path(__file__).resolve().parents[1]


def project():
    try:
        import tomllib
    except ImportError:  # Python 3.10
        raise unittest.SkipTest("tomllib needs Python 3.11") from None
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


class Packaging(unittest.TestCase):
    def test_scripts_resolve(self):
        for target in project()["project"]["scripts"].values():
            module, name = target.split(":")
            self.assertTrue(callable(getattr(importlib.import_module(module), name)), target)

    def test_packages_and_files_exist(self):
        data = project()
        for package in data["tool"]["setuptools"]["packages"]:
            self.assertTrue((ROOT / package / "__init__.py").is_file(), package)
        self.assertTrue((ROOT / data["project"]["readme"]).is_file())
        self.assertTrue((ROOT / "LICENSE").is_file())

    def test_release_workflow_stores_no_token(self):
        text = (ROOT / ".github" / "workflows" / "publish.yml").read_text()
        self.assertIn("id-token: write", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("password", text)


class Integrations(unittest.TestCase):
    def test_ci_example_is_keyless_and_fails_closed(self):
        text = (ROOT / "examples" / "ci" / "gasreef-preflight.yml").read_text()
        self.assertIn('--from "$SENDER"', text)
        self.assertIn('.outcome == "SPONSORED_OK"', text)
        for unwanted in ("--key", "secrets.", "continue-on-error", "|| true"):
            self.assertNotIn(unwanted, text)

    def test_skill_lists_every_mcp_tool(self):
        text = (ROOT / "skills" / "gasreef" / "SKILL.md").read_text()
        for tool in TOOLS:
            self.assertIn(f"| `{tool['name']}` |", text)


if __name__ == "__main__":
    unittest.main()
