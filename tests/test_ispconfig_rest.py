#!/usr/bin/env python3
"""
Unit tests for _modules/ispconfig_rest.py and _states/ispconfig_rest.py.
Mocked throughout (no live salt package here - see Makefile); does not
verify the real API's response shapes or validation rules.
"""

import importlib.util
import json
import os
import sys
import types
import unittest
from unittest import mock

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


def _load(relpath, modname):
    spec = importlib.util.spec_from_file_location(
        modname, os.path.join(REPO_ROOT, relpath)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_stub_salt_exceptions()
rest_module = _load("_modules/ispconfig_rest.py", "ispconfig_rest_module")
rest_state = _load("_states/ispconfig_rest.py", "ispconfig_rest_state")
CommandExecutionError = sys.modules["salt.exceptions"].CommandExecutionError


class TestExecutionModule(unittest.TestCase):
    def setUp(self):
        self._key_patch = mock.patch.object(
            rest_module, "_key", return_value="isp_testkey"
        )
        self._key_patch.start()
        self.addCleanup(self._key_patch.stop)

    def test_key_missing_file_raises_clear_error(self):
        self._key_patch.stop()
        try:
            with mock.patch("os.path.isfile", return_value=False):
                with self.assertRaises(CommandExecutionError) as ctx:
                    rest_module._key()
            self.assertIn("saltutil.sync_all", str(ctx.exception))
        finally:
            self._key_patch.start()

    def _mock_response(self, body):
        resp = mock.MagicMock()
        resp.read.return_value = json.dumps(body).encode("utf-8")
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_get_returns_decoded_json(self):
        with mock.patch.object(
            rest_module.urllib.request,
            "urlopen",
            return_value=self._mock_response({"id": 1, "server_name": "web1"}),
        ) as urlopen:
            result = rest_module.get("servers/1")
        self.assertEqual(result, {"id": 1, "server_name": "web1"})
        request = urlopen.call_args[0][0]
        self.assertEqual(
            request.full_url, "https://127.0.0.1:8080/rest/api/v1/servers/1"
        )
        self.assertEqual(request.get_header("X-api-key"), "isp_testkey")

    def test_http_error_surfaces_api_body_not_swallowed(self):
        import urllib.error

        err = urllib.error.HTTPError(
            url="https://127.0.0.1:8080/rest/api/v1/servers/1",
            code=422,
            msg="Unprocessable",
            hdrs=None,
            fp=mock.MagicMock(read=lambda: b'{"detail":"web_server must be 0 or 1"}'),
        )
        with mock.patch.object(rest_module.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(CommandExecutionError) as ctx:
                rest_module.put("servers/1", {"web_server": 9})
        self.assertIn("422", str(ctx.exception))
        self.assertIn("web_server must be 0 or 1", str(ctx.exception))

    def test_find_handles_wrapped_data_shape(self):
        with mock.patch.object(
            rest_module,
            "get",
            return_value={
                "data": [
                    {"id": 3, "server_name": "web1"},
                    {"id": 4, "server_name": "web24"},
                ]
            },
        ):
            self.assertEqual(rest_module.find("servers", "server_name", "web24"), 4)

    def test_find_handles_bare_list_shape(self):
        with mock.patch.object(
            rest_module, "get", return_value=[{"id": 3, "server_name": "web1"}]
        ):
            self.assertEqual(rest_module.find("servers", "server_name", "web1"), 3)

    def test_find_pages_past_the_first_hundred_rows(self):
        pages = {
            0: {"data": [{"id": i, "domain": "d{}".format(i)} for i in range(100)]},
            100: {"data": [{"id": 100, "domain": "late.example"}]},
        }
        paths = []

        def fake_get(path):
            paths.append(path)
            return pages[int(path.rsplit("offset=", 1)[1])]

        with mock.patch.object(rest_module, "get", side_effect=fake_get):
            self.assertEqual(
                rest_module.find("sites/web-domains", "domain", "late.example"), 100
            )
        self.assertEqual(
            paths,
            [
                "sites/web-domains?limit=100&offset=0",
                "sites/web-domains?limit=100&offset=100",
            ],
        )

    def test_find_returns_none_when_absent(self):
        with mock.patch.object(rest_module, "get", return_value={"data": []}):
            self.assertIsNone(rest_module.find("servers", "server_name", "nope"))


class TestNormaliseAndDiff(unittest.TestCase):
    def test_bool_normalises_to_y_n(self):
        self.assertEqual(rest_state._normalise(True), "y")
        self.assertEqual(rest_state._normalise(False), "n")

    def test_list_normalises_as_unordered_set(self):
        a = rest_state._normalise(["no", "fast-cgi", "php-fpm"])
        b = rest_state._normalise(["php-fpm", "no", "fast-cgi"])
        self.assertEqual(a, b)

    def test_diff_reports_only_differing_fields(self):
        desired = {"web_server": 1, "file_server": 1, "db_server": 1}
        actual = {"web_server": 1, "file_server": 0, "db_server": 1}
        self.assertEqual(
            rest_state._diff(desired, actual),
            {"file_server": {"old": 0, "new": 1}},
        )

    def test_diff_empty_when_nothing_differs(self):
        desired = {"loglevel": "0"}
        actual = {"loglevel": 0}  # server returns it int-typed
        self.assertEqual(rest_state._diff(desired, actual), {})


class TestResourceManaged(unittest.TestCase):
    def setUp(self):
        self.calls = {"put": [], "get": [], "post": []}

        def fake_get(path):
            self.calls["get"].append(path)
            return self.get_return

        def fake_put(path, data):
            self.calls["put"].append((path, data))
            return {"ok": True}

        def fake_post(path, data):
            self.calls["post"].append((path, data))
            return {"id": 99}

        def fake_find(path, key, value, id_field="id"):
            return self.find_return

        rest_state.__salt__ = {
            "ispconfig_rest.get": fake_get,
            "ispconfig_rest.put": fake_put,
            "ispconfig_rest.post": fake_post,
            "ispconfig_rest.find": fake_find,
        }
        rest_state.__opts__ = {"test": False}
        # server_name included, matching a real GET response for servers/{id}
        # itself - a flat resource where its own natural key really is one
        # of its returned fields.
        self.get_return = {
            "server_name": "web1.example.com",
            "web_server": 1,
            "file_server": 1,
            "db_server": 1,
        }
        self.find_return = 1

    def test_no_changes_needed_makes_no_write(self):
        ret = rest_state.resource_managed(
            "roles",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertTrue(ret["result"])
        self.assertEqual(ret["changes"], {})
        self.assertEqual(self.calls["put"], [])

    def test_path_derived_from_id_lookup_when_not_given(self):
        # No `path` at all - just fk_lookups['id']. list_path "servers" +
        # "/{id}" should be exactly what gets GET'd, same as if path=
        # 'servers/{id}' had been given explicitly (the old, duplicated way).
        rest_state.resource_managed(
            "roles",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertEqual(self.calls["get"][0], "servers/1")

    def test_explicit_path_overrides_derivation_for_nested_resources(self):
        # servers/{id}/configs/web has segments beyond "<list_path>/{id}" -
        # list_path is still "servers", but the real path is not
        # "servers/{id}" alone, so an explicit path must win over derivation.
        rest_state.resource_managed(
            "web_folder_protection",
            path="servers/{id}/configs/web",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertEqual(self.calls["get"][0], "servers/1/configs/web")

    def test_id_lookup_key_never_diffed_even_when_get_lacks_it(self):
        # Reproduces the real bug found on a live server: servers/{id}/configs/web
        # (a sub-resource of the server, not the server itself) has no
        # server_name field of its own at all, but the id lookup's key
        # used to get diffed like any other field anyway, reporting
        # "would be updated: server_name" forever. fields['server_name']
        # is still needed to supply the lookup's search value (single
        # source of truth, not repeated in the lookup tuple) - the fix
        # is that it's unconditionally excluded from the diff, whether
        # or not this specific resource's GET response happens to
        # contain it.
        self.get_return = {"web_folder_protection": "n"}  # no server_name key
        ret = rest_state.resource_managed(
            "web_folder_protection",
            path="servers/{id}/configs/web",
            fields={"server_name": "web1.example.com", "web_folder_protection": "n"},
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertTrue(ret["result"])
        self.assertEqual(ret["changes"], {})
        self.assertEqual(self.calls["put"], [])

    def test_test_mode_reports_without_writing(self):
        rest_state.__opts__ = {"test": True}
        self.get_return = {
            "server_name": "web1.example.com",
            "web_server": 0,
            "file_server": 1,
            "db_server": 1,
        }
        ret = rest_state.resource_managed(
            "roles",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertIsNone(ret["result"])
        self.assertIn("web_server", ret["changes"])
        self.assertEqual(self.calls["put"], [])

    def test_real_apply_writes_only_the_delta_and_verifies(self):
        responses = iter(
            [
                {
                    "server_name": "web1.example.com",
                    "web_server": 0,
                    "file_server": 1,
                    "db_server": 1,
                },  # initial GET
                {
                    "server_name": "web1.example.com",
                    "web_server": 1,
                    "file_server": 1,
                    "db_server": 1,
                },  # verify GET
            ]
        )

        def fake_get(path):
            self.calls["get"].append(path)
            return next(responses)

        rest_state.__salt__["ispconfig_rest.get"] = fake_get

        ret = rest_state.resource_managed(
            "roles",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertTrue(ret["result"])
        self.assertEqual(self.calls["put"], [("servers/1", {"web_server": 1})])
        self.assertEqual(len(self.calls["get"]), 2)

    def test_a_configs_write_carries_the_sections_current_checkboxes(self):
        before = {
            "enable_sni": "n",
            "website_symlinks_rel": "y",
            "check_apache_config": "y",
            "php_fpm_reload_mode": "restart",
            "le_auto_cleanup_denylist": "[server_name]",
        }
        responses = iter([before, dict(before, enable_sni="y")])

        def fake_get(path):
            self.calls["get"].append(path)
            return next(responses)

        rest_state.__salt__["ispconfig_rest.get"] = fake_get

        ret = rest_state.resource_managed(
            "web",
            path="servers/{id}/configs/web",
            fk_lookups={"id": ["servers", "server_name"]},
            fields={
                "server_name": "web1.example.com",
                "website_symlinks_rel": "y",
                "enable_sni": "y",
            },
        )

        self.assertTrue(ret["result"])
        self.assertEqual(
            self.calls["put"],
            [
                (
                    "servers/1/configs/web",
                    {
                        "enable_sni": "y",
                        "website_symlinks_rel": "y",
                        "check_apache_config": "y",
                    },
                )
            ],
        )

    def test_write_that_does_not_stick_is_reported_not_hidden(self):
        responses = iter(
            [
                {"web_server": 0, "file_server": 1, "db_server": 1},
                {
                    "web_server": 0,
                    "file_server": 1,
                    "db_server": 1,
                },  # PUT had no effect
            ]
        )
        rest_state.__salt__["ispconfig_rest.get"] = lambda path: next(responses)

        ret = rest_state.resource_managed(
            "roles",
            fields={
                "server_name": "web1.example.com",
                "web_server": 1,
                "file_server": 1,
                "db_server": 1,
            },
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertFalse(ret["result"])
        self.assertIn("still differs", ret["comment"])

    def test_unresolved_lookup_fails_clearly_without_any_get(self):
        self.find_return = None
        ret = rest_state.resource_managed(
            "roles",
            fields={"server_name": "ghost.example", "web_server": 1},
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertFalse(ret["result"])
        self.assertIn("ghost.example", ret["comment"])
        self.assertEqual(self.calls["get"], [])
        # create_if_missing defaults False - a missing lookup must never
        # fall back to creating a resource this state didn't ask to.
        self.assertEqual(self.calls["post"], [])

    def test_create_only_field_not_diffed_after_creation(self):
        # Reproduces the real bug found on a live server: client_id is accepted
        # by web-domains' create endpoint but never returned by GET (the
        # DB has no such column - it's translated into sys_groupid), so
        # without create_only this field reads as differing forever and
        # the state fails Result: False on every single apply.
        # domain (the id lookup's own key) and type match; client_id is
        # simply absent, same as the real API - not "wrong", just unreturned.
        self.get_return = {"domain": "00000-defaultsite.tld", "type": "vhost"}
        ret = rest_state.resource_managed(
            "default_site",
            fields={
                "domain": "00000-defaultsite.tld",
                "type": "vhost",
                "client_id": 1,
            },
            fk_lookups={"id": ["sites/web-domains", "domain"]},
            create_only=["client_id"],
        )
        self.assertTrue(ret["result"])
        self.assertEqual(ret["changes"], {})
        self.assertEqual(self.calls["put"], [])

    def test_computed_field_derived_from_fk_lookup_is_diffed(self):
        # Real shape: client_id can't be diffed (create_only), but
        # system_group can - and is deterministically "client<client_id>"
        # (confirmed against real clients). A mismatch here
        # is a genuine ownership problem create_only alone would miss.
        self.find_return = 1  # both the id lookup and client_id resolve to 1
        self.get_return = {"domain": "00000-defaultsite.tld", "system_group": "client9"}
        ret = rest_state.resource_managed(
            "default_site",
            fields={
                "domain": "00000-defaultsite.tld",
                "type": "vhost",
                "client_id": "default",  # pre-resolution: the client's username
            },
            fk_lookups={
                "id": ["sites/web-domains", "domain"],
                "client_id": ["clients", "username"],
            },
            computed_fields={"system_group": "client{client_id}"},
            create_only=["client_id"],
        )
        self.assertFalse(ret["result"])
        self.assertIn("system_group", ret["comment"])
        self.assertNotIn("client_id", ret["comment"])

    def test_api_error_on_get_is_surfaced_not_swallowed(self):
        def raising_get(path):
            raise CommandExecutionError(
                "ISPConfig REST API GET servers/1: HTTP 500 - boom"
            )

        rest_state.__salt__["ispconfig_rest.get"] = raising_get
        ret = rest_state.resource_managed(
            "roles",
            fields={"server_name": "web1.example.com", "web_server": 1},
            fk_lookups={"id": ["servers", "server_name"]},
        )
        self.assertFalse(ret["result"])
        self.assertIn("HTTP 500", ret["comment"])


class TestResourceManagedCreate(unittest.TestCase):
    def setUp(self):
        self.calls = {"post": [], "get": []}

        def fake_post(path, data):
            self.calls["post"].append((path, data))
            return {"id": 99}

        def fake_get(path):
            self.calls["get"].append(path)
            return self.get_return

        def fake_find(path, key, value, id_field="id"):
            return self.finds.get(path)

        rest_state.__salt__ = {
            "ispconfig_rest.post": fake_post,
            "ispconfig_rest.get": fake_get,
            "ispconfig_rest.find": fake_find,
        }
        rest_state.__opts__ = {"test": False}
        self.finds = {"clients": None}  # not found -> create
        self.get_return = {}

    def test_missing_with_create_if_missing_posts_the_collection(self):
        ret = rest_state.resource_managed(
            "default_client",
            fields={"username": "default", "email": "admin@example.com"},
            fk_lookups={"id": ["clients", "username"]},
            create_if_missing=True,
        )
        self.assertTrue(ret["result"])
        self.assertEqual(
            self.calls["post"],
            [("clients", {"username": "default", "email": "admin@example.com"})],
        )

    def test_test_mode_reports_create_without_posting(self):
        rest_state.__opts__ = {"test": True}
        ret = rest_state.resource_managed(
            "default_client",
            fields={"username": "default"},
            fk_lookups={"id": ["clients", "username"]},
            create_if_missing=True,
        )
        self.assertIsNone(ret["result"])
        self.assertEqual(ret["changes"]["username"]["new"], "default")
        self.assertEqual(self.calls["post"], [])

    def test_secret_field_used_in_payload_but_redacted_in_changes(self):
        with mock.patch("builtins.open", mock.mock_open(read_data="s3cr3t\n")):
            ret = rest_state.resource_managed(
                "default_client",
                fields={"username": "default"},
                fk_lookups={"id": ["clients", "username"]},
                secret_fields={"password": "/root/.ispconfig_default_client_password"},
                create_if_missing=True,
            )
        self.assertTrue(ret["result"])
        ((path, payload),) = self.calls["post"]
        self.assertEqual(payload["password"], "s3cr3t")
        self.assertEqual(ret["changes"]["password"]["new"], "(redacted)")

    def test_fk_lookup_resolves_and_is_included_in_create_payload(self):
        self.finds = {"sites/web-domains": None, "servers": 3}
        ret = rest_state.resource_managed(
            "default_site",
            fields={"domain": "00000-defaultsite.tld", "server_id": 1},
            fk_lookups={
                "id": ["sites/web-domains", "domain"],
                "server_id": ["servers", "web_server"],
            },
            create_if_missing=True,
        )
        self.assertTrue(ret["result"])
        ((path, payload),) = self.calls["post"]
        self.assertEqual(path, "sites/web-domains")
        self.assertEqual(payload["server_id"], 3)

    def test_unresolved_fk_lookup_fails_clearly_without_posting(self):
        self.finds = {"sites/web-domains": None, "servers": None}
        ret = rest_state.resource_managed(
            "default_site",
            fields={"domain": "00000-defaultsite.tld", "server_id": 1},
            fk_lookups={
                "id": ["sites/web-domains", "domain"],
                "server_id": ["servers", "web_server"],
            },
            create_if_missing=True,
        )
        self.assertFalse(ret["result"])
        self.assertIn("server_id", ret["comment"])
        self.assertEqual(self.calls["post"], [])


if __name__ == "__main__":
    unittest.main()
