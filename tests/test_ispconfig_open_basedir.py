"""Mocked tests for _modules/ispconfig_open_basedir.py; the real API's response shapes are not verified."""

import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from test_ispconfig_php_default import FakeRest, _stub_salt_exceptions  # noqa: E402

_stub_salt_exceptions()
REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location(
    "ispconfig_open_basedir_module",
    os.path.join(REPO_ROOT, "_modules", "ispconfig_open_basedir.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
CommandExecutionError = sys.modules["salt.exceptions"].CommandExecutionError


def site(i, domain, obd="/var/www/x:/tmp", php="php-fpm", type_="vhost", ini=""):
    return {
        "id": i,
        "domain": domain,
        "php": php,
        "type": type_,
        "server_id": 1,
        "active": "y",
        "php_open_basedir": obd,
        "custom_php_ini": ini,
    }


class TestOpenBasedir(unittest.TestCase):
    def _use(self, rest):
        mod.__salt__ = {"ispconfig_rest.get": rest.get, "ispconfig_rest.put": rest.put}

    def test_plan_lists_changes_unchanged_and_not_applicable(self):
        rest = FakeRest(
            [
                site(1, "a.example"),
                site(2, "b.example", obd="none"),
                site(3, "c.example", php="no"),
                site(4, "d.example", type_="alias"),
                site(5, "e.example", obd="", ini="open_basedir = /x"),
            ]
        )
        self._use(rest)
        out = mod.plan()
        self.assertEqual(
            [c["domain"] for c in out["changes"]], ["a.example", "e.example"]
        )
        self.assertEqual(out["unchanged"], 1)
        self.assertEqual([s["domain"] for s in out["not_applicable"]], ["c.example"])
        self.assertEqual(out["changes"][0]["current_length"], len("/var/www/x:/tmp"))
        self.assertEqual(out["changes"][0]["current_first_path"], "/var/www/x")
        self.assertTrue(out["changes"][1]["custom_php_ini_sets_it"])

    def test_target_defaults_to_none(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest)
        mod.apply(test=False)
        self.assertEqual(rest.puts[0][1], {"php_open_basedir": "none"})

    def test_apply_is_a_dry_run_by_default(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest)
        out = mod.apply("none")
        self.assertEqual(rest.puts, [])
        self.assertFalse(out["changes"][0]["applied"])

    def test_apply_puts_only_the_field(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest)
        mod.apply("none", test=False)
        self.assertEqual(
            rest.puts, [("sites/web-domains/1", {"php_open_basedir": "none"})]
        )

    def test_apply_refuses_without_sni(self):
        rest = FakeRest([site(1, "a.example")], enable_sni="n")
        self._use(rest)
        with self.assertRaises(CommandExecutionError):
            mod.apply("none", test=False)
        self.assertEqual(rest.puts, [])


if __name__ == "__main__":
    unittest.main()
