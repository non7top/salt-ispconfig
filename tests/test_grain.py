import importlib.util
import os
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "ispconfig_grain",
    os.path.join(os.path.dirname(__file__), "..", "_grains", "ispconfig.py"),
)
grain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grain)

CONFIG = """<?php
$conf['db_host'] = 'localhost';
$conf['db_database'] = 'dbispconfig';
$conf['db_user'] = 'ispconfig';
$conf['db_password'] = 'not-a-real-password';
define('ISPC_APP_VERSION', '3.2.11p1');
"""


class TestGrain(unittest.TestCase):
    def test_reads_config_and_leaves_the_password_out(self):
        with mock.patch("os.path.exists", return_value=True):
            with mock.patch("builtins.open", mock.mock_open(read_data=CONFIG)):
                data = grain.ispconfig()["ispconfig"]
        self.assertEqual(data["version"], "3.2.11p1")
        self.assertEqual(data["database"]["name"], "dbispconfig")
        self.assertNotIn("not-a-real-password", str(data))

    def test_node_without_ispconfig(self):
        with mock.patch("os.path.exists", return_value=False):
            data = grain.ispconfig()["ispconfig"]
        self.assertEqual(data["database"], {})
        self.assertEqual(data["version"], "unknown")


if __name__ == "__main__":
    unittest.main()
