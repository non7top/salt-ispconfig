"""Mocked tests for _modules/ispconfig_php_default.py; the real API's response shapes are not verified."""

import importlib.util
import os
import sys
import types
import unittest

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")


def _stub_salt_exceptions():
    if "salt" in sys.modules:
        return
    salt_pkg = types.ModuleType("salt")
    exceptions_mod = types.ModuleType("salt.exceptions")

    class CommandExecutionError(Exception):
        pass

    exceptions_mod.CommandExecutionError = CommandExecutionError
    salt_pkg.exceptions = exceptions_mod
    sys.modules["salt"] = salt_pkg
    sys.modules["salt.exceptions"] = exceptions_mod


_stub_salt_exceptions()
spec = importlib.util.spec_from_file_location(
    "ispconfig_php_default_module",
    os.path.join(REPO_ROOT, "_modules", "ispconfig_php_default.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
CommandExecutionError = sys.modules["salt.exceptions"].CommandExecutionError

VERSIONS = [
    {"id": 1, "name": "PHP_56", "active": True},
    {"id": 2, "name": "PHP_81", "active": True},
    {"id": 3, "name": "PHP_74", "active": True},
]


def site(i, domain, php="fast-cgi", spid=0, type_="vhost", server_id=1):
    return {
        "id": i,
        "domain": domain,
        "php": php,
        "server_php_id": spid,
        "type": type_,
        "server_id": server_id,
        "active": "y",
    }


class FakeRest:
    def __init__(self, web_domains, versions=VERSIONS, enable_sni="y"):
        self.web_domains = web_domains
        self.versions = versions
        self.enable_sni = enable_sni
        self.puts = []
        self.gets = []

    def get(self, path):
        self.gets.append(path)
        base, _, query = path.partition("?")
        params = dict(p.split("=") for p in query.split("&")) if query else {}
        rows = {
            "sites/web-domains": self.web_domains,
            "servers/1/php-versions": self.versions,
        }.get(base)
        if rows is not None:
            off, lim = int(params["offset"]), int(params["limit"])
            end = off + lim
            return {
                "data": rows[off:end],
                "meta": {"total": len(rows), "limit": lim, "offset": off},
            }
        if base == "servers/1/configs/web":
            return {"enable_sni": self.enable_sni}
        raise AssertionError(path)

    def put(self, path, data):
        self.puts.append((path, data))


class TestPhpDefault(unittest.TestCase):
    def _use(self, rest):
        mod.__salt__ = {"ispconfig_rest.get": rest.get, "ispconfig_rest.put": rest.put}

    def test_sites_selects_only_default_following_vhosts_on_this_server(self):
        rest = FakeRest(
            [
                site(1, "a.example"),
                site(2, "b.example", spid=3),
                site(3, "c.example", php="mod"),
                site(4, "d.example", type_="alias"),
                site(5, "e.example", server_id=2),
                site(6, "f.example", php="fast-cgi", type_="vhostsubdomain"),
            ]
        )
        self._use(rest)
        found = mod.sites()
        self.assertEqual(
            [s["domain"] for s in found["pinnable"]], ["a.example", "f.example"]
        )
        self.assertEqual([s["domain"] for s in found["other_modes"]], ["c.example"])

    def test_sites_reads_every_page(self):
        rest = FakeRest([site(i, "s%d.example" % i) for i in range(1, 251)])
        self._use(rest)
        self.assertEqual(len(mod.sites()["pinnable"]), 250)

    def test_pin_is_a_dry_run_by_default(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest)
        out = mod.pin("PHP_74")
        self.assertTrue(out["test"])
        self.assertEqual(rest.puts, [])
        self.assertEqual(out["changes"][0]["server_php_id"], 3)
        self.assertFalse(out["changes"][0]["applied"])

    def test_pin_resolves_the_id_by_name_and_puts_only_that_field(self):
        rest = FakeRest([site(1, "a.example"), site(2, "b.example", spid=2)])
        self._use(rest)
        out = mod.pin("PHP_74", test=False)
        self.assertEqual(rest.puts, [("sites/web-domains/1", {"server_php_id": 3})])
        self.assertTrue(out["changes"][0]["applied"])

    def test_pin_reports_sites_it_cannot_pin(self):
        rest = FakeRest([site(1, "a.example", php="mod")])
        self._use(rest)
        out = mod.pin("PHP_74", test=False)
        self.assertEqual(rest.puts, [])
        self.assertEqual(out["not_pinnable"][0]["domain"], "a.example")

    def test_pin_leaves_fpm_sites_alone_when_target_has_no_fpm(self):
        rest = FakeRest(
            [site(1, "a.example", php="php-fpm"), site(2, "b.example", php="fast-cgi")]
        )
        self._use(rest)
        out = mod.pin("PHP_74", test=False)
        self.assertEqual(rest.puts, [("sites/web-domains/2", {"server_php_id": 3})])
        self.assertEqual(out["not_pinnable"][0]["domain"], "a.example")

    def test_pin_pins_fpm_sites_when_target_has_fpm(self):
        versions = [
            dict(
                VERSIONS[2],
                php_fpm_pool_dir="/etc/php/7.4/fpm/pool.d",
                php_fpm_init_script="php7.4-fpm",
            )
        ]
        rest = FakeRest([site(1, "a.example", php="php-fpm")], versions=versions)
        self._use(rest)
        mod.pin("PHP_74", test=False)
        self.assertEqual(rest.puts, [("sites/web-domains/1", {"server_php_id": 3})])

    def test_pin_refuses_without_sni(self):
        rest = FakeRest([site(1, "a.example")], enable_sni="n")
        self._use(rest)
        with self.assertRaises(CommandExecutionError):
            mod.pin("PHP_74", test=False)
        self.assertEqual(rest.puts, [])

    def test_pin_refuses_unknown_or_inactive_version(self):
        self._use(FakeRest([site(1, "a.example")]))
        with self.assertRaises(CommandExecutionError):
            mod.pin("PHP_99")
        inactive = [{"id": 3, "name": "PHP_74", "active": False}]
        self._use(FakeRest([site(1, "a.example")], versions=inactive))
        with self.assertRaises(CommandExecutionError):
            mod.pin("PHP_74")


state_spec = importlib.util.spec_from_file_location(
    "ispconfig_php_default_state",
    os.path.join(REPO_ROOT, "_states", "ispconfig_php_default.py"),
)
state = importlib.util.module_from_spec(state_spec)
state_spec.loader.exec_module(state)


class TestPinnedState(unittest.TestCase):
    def _use(self, rest, test):
        mod.__salt__ = {"ispconfig_rest.get": rest.get, "ispconfig_rest.put": rest.put}
        state.__salt__ = {
            "ispconfig_php_default.pin": mod.pin,
        }
        state.__opts__ = {"test": test}

    def test_nothing_to_do(self):
        rest = FakeRest([site(1, "a.example", spid=3)])
        self._use(rest, test=False)
        ret = state.pinned("PHP_74")
        self.assertTrue(ret["result"])
        self.assertEqual(ret["changes"], {})

    def test_test_mode_reports_without_putting(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest, test=True)
        ret = state.pinned("PHP_74")
        self.assertIsNone(ret["result"])
        self.assertIn("a.example", ret["changes"])
        self.assertEqual(rest.puts, [])

    def test_real_run_pins(self):
        rest = FakeRest([site(1, "a.example")])
        self._use(rest, test=False)
        ret = state.pinned("PHP_74")
        self.assertTrue(ret["result"])
        self.assertEqual(rest.puts, [("sites/web-domains/1", {"server_php_id": 3})])

    def test_failure_is_a_failed_state_not_a_traceback(self):
        rest = FakeRest([site(1, "a.example")], enable_sni="n")
        self._use(rest, test=False)
        ret = state.pinned("PHP_74")
        self.assertFalse(ret["result"])
        self.assertEqual(rest.puts, [])


if __name__ == "__main__":
    unittest.main()
