# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for the FileBrowser extension Salt helper."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

HELPER_PATH = (
    Path(__file__).resolve().parents[1]
    / "srv"
    / "salt"
    / "omv"
    / "deploy"
    / "filebrowserext"
    / "files"
    / "filebrowserext_apply.py"
)

spec = importlib.util.spec_from_file_location("filebrowserext_apply", HELPER_PATH)
helper = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = helper
spec.loader.exec_module(helper)

OFFICIAL_CONFIG = """\
http:
  port: 8080
  baseURL: "/"
server:
  disableUpdateCheck: true
  logging:
    - levels: "info|warning|error"
  cacheDir: "./data/tmp/"
  sources:
    - path: "/srv/"
      config:
        defaultEnabled: true
        defaultPermissions:
          view: true
          download: true
          modify: false
          create: false
          delete: false
  filesystem:
    createFilePermission: "664"
    createDirectoryPermission: "775"
userDefaults:
  preview:
    image: true
    popup: true
"""

OFFICIAL_CADDYFILE = """\
{
  admin off
  auto_https off
}
:8443 {
  tls /data/cert.crt /data/cert.key

  # Public endpoints (no authentication)
  handle /public/* {
    reverse_proxy filebrowser-app:8080 {
      header_up Host {host}
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto {scheme}
    }
  }

  # Private endpoints (with authentication)
  handle /* {
    reverse_proxy filebrowser-app:8080 {
      header_up Host {host}
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto {scheme}
    }
  }

  reverse_proxy filebrowser-app:8080 {
    header_up Connection {>Connection}
    header_up Transfer-Encoding {>Transfer-Encoding}
  }
}
"""

EXPECTED_CADDYFILE = """\
{
  admin off
  auto_https off
}
:8443 {
  tls /data/cert.crt /data/cert.key

  # Public endpoints (no authentication)
  handle /public/* {
    reverse_proxy filebrowser-app:8080 {
      header_up Host {http.request.hostport}
      header_up X-Forwarded-Host {http.request.hostport}
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto https
    }
  }

  # Private endpoints (with authentication)
  handle /* {
    reverse_proxy filebrowser-app:8080 {
      header_up Host {http.request.hostport}
      header_up X-Forwarded-Host {http.request.hostport}
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto https
    }
  }

  reverse_proxy filebrowser-app:8080 {
    header_up Connection {>Connection}
    header_up Transfer-Encoding {>Transfer-Encoding}
  }
}
"""


def settings(**overrides):
    data = {
        "enable": True,
        "externalurl": "https://homeomvnas:3670",
        "preserve_hostport": True,
        "force_https_proto": True,
        "extra_yaml": "",
    }
    data.update(overrides)
    return helper.Settings(**data)


class UrlTests(unittest.TestCase):
    def test_keeps_port_and_path(self):
        self.assertEqual(
            helper.normalize_external_url("https://homeomvnas:3670/"),
            "https://homeomvnas:3670",
        )
        self.assertEqual(
            helper.normalize_external_url("https://example.com/files/"),
            "https://example.com/files",
        )

    def test_rejects_bad_urls(self):
        for value in (
            "homeomvnas:3670",
            "ftp://homeomvnas",
            "https://",
            "https://example.com/?x=1",
            "https://example.com/#fragment",
            "https://user:pass@example.com",
            "https://example.com:99999",
        ):
            with self.subTest(value=value):
                with self.assertRaises(helper.ApplyError):
                    helper.normalize_external_url(value)

    def test_allows_empty(self):
        self.assertEqual(helper.normalize_external_url(""), "")


class ConfigTests(unittest.TestCase):
    def test_enforces_http_and_merges_extra(self):
        rendered = helper.render_config(
            OFFICIAL_CONFIG,
            settings(
                extra_yaml="""\
userDefaults:
  preview:
    image: false
  ui:
    darkMode: false
http:
  port: 9999
  baseURL: /wrong
  externalUrl: https://wrong.example
server:
  disableUpdateCheck: false
"""
            ),
        )
        data = yaml.safe_load(rendered)
        self.assertEqual(data["http"]["port"], 8080)
        self.assertEqual(data["http"]["baseURL"], "/")
        self.assertEqual(data["http"]["externalUrl"], "https://homeomvnas:3670")
        self.assertFalse(data["userDefaults"]["preview"]["image"])
        self.assertTrue(data["userDefaults"]["preview"]["popup"])
        self.assertFalse(data["userDefaults"]["ui"]["darkMode"])
        self.assertFalse(data["server"]["disableUpdateCheck"])
        self.assertEqual(data["server"]["logging"][0]["levels"], "info|warning|error")

    def test_disable_is_a_noop(self):
        source = OFFICIAL_CONFIG.replace(
            '  baseURL: "/"\n',
            '  baseURL: "/"\n  externalUrl: "https://homeomvnas:3670"\n',
        )
        rendered = helper.render_config(
            source, settings(enable=False, externalurl="")
        )
        self.assertEqual(rendered, source)

    def test_extra_yaml_must_be_a_mapping(self):
        with self.assertRaises(helper.ApplyError):
            helper.render_config(
                OFFICIAL_CONFIG,
                settings(extra_yaml="- one\n- two\n"),
            )

    def test_extra_yaml_invalid(self):
        with self.assertRaises(helper.ApplyError):
            helper.render_config(
                OFFICIAL_CONFIG,
                settings(extra_yaml="server: [unclosed\n"),
            )


class CaddyTests(unittest.TestCase):
    def test_patches_only_handle_blocks(self):
        rendered = helper.render_caddy(OFFICIAL_CADDYFILE, settings())
        self.assertEqual(rendered, EXPECTED_CADDYFILE)
        # The trailing fallback proxy must remain untouched.
        self.assertNotIn(
            "X-Forwarded-Host {http.request.hostport}\n"
            "      header_up Connection",
            rendered,
        )

    def test_idempotent(self):
        once = helper.render_caddy(OFFICIAL_CADDYFILE, settings())
        twice = helper.render_caddy(once, settings())
        self.assertEqual(once, twice)

    def test_disable_is_a_noop(self):
        patched = helper.render_caddy(OFFICIAL_CADDYFILE, settings())
        rendered = helper.render_caddy(patched, settings(enable=False))
        self.assertEqual(rendered, patched)
        self.assertEqual(
            helper.render_caddy(OFFICIAL_CADDYFILE, settings(enable=False)),
            OFFICIAL_CADDYFILE,
        )

    def test_partial_overrides(self):
        rendered = helper.render_caddy(
            OFFICIAL_CADDYFILE,
            settings(preserve_hostport=False, force_https_proto=False),
        )
        self.assertNotIn("X-Forwarded-Host", rendered)
        self.assertIn("header_up Host {host}", rendered)
        self.assertIn("header_up X-Forwarded-Proto {scheme}", rendered)

    def test_existing_custom_headers_are_preserved(self):
        source = OFFICIAL_CADDYFILE.replace(
            "      header_up X-Forwarded-Proto {scheme}\n",
            "      header_up X-Real-IP {remote_host}\n"
            "      header_up X-Forwarded-Proto {scheme}\n",
        )
        rendered = helper.render_caddy(source, settings())
        self.assertIn("header_up X-Real-IP {remote_host}", rendered)
        self.assertEqual(rendered.count("header_up X-Real-IP"), 2)

    def test_missing_upstream_raises_when_enabled(self):
        with self.assertRaises(helper.ApplyError):
            helper.render_caddy(
                OFFICIAL_CADDYFILE.replace("filebrowser-app:8080", "other:8080"),
                settings(),
            )


class CliTests(unittest.TestCase):
    def test_check_and_apply(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            config_path = temp / "config.yaml"
            caddy_path = temp / "Caddyfile"
            settings_path = temp / "settings.json"
            config_path.write_text(OFFICIAL_CONFIG, encoding="utf-8")
            caddy_path.write_text(OFFICIAL_CADDYFILE, encoding="utf-8")
            settings_path.write_text(
                json.dumps(
                    {
                        "enable": True,
                        "externalurl": "https://homeomvnas:3670",
                        "preserve_hostport": True,
                        "force_https_proto": True,
                        "extra_yaml": "",
                    }
                ),
                encoding="utf-8",
            )
            common = [
                "all",
                "--settings",
                str(settings_path),
                "--config-file",
                str(config_path),
                "--caddyfile",
                str(caddy_path),
            ]
            self.assertEqual(helper.main(common + ["--check"]), 1)
            self.assertEqual(helper.main(common), 0)
            self.assertEqual(helper.main(common + ["--check"]), 0)
            self.assertIn(
                "externalUrl: https://homeomvnas:3670",
                config_path.read_text(encoding="utf-8"),
            )
            self.assertEqual(
                caddy_path.read_text(encoding="utf-8"), EXPECTED_CADDYFILE
            )

    def test_missing_files_are_not_created(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            settings_path = temp / "settings.json"
            settings_path.write_text(
                json.dumps({"enable": False, "externalurl": ""}),
                encoding="utf-8",
            )
            common = [
                "all",
                "--settings",
                str(settings_path),
                "--config-file",
                str(temp / "missing-config.yaml"),
                "--caddyfile",
                str(temp / "missing-Caddyfile"),
            ]
            self.assertEqual(helper.main(common + ["--check"]), 0)
            self.assertEqual(helper.main(common), 0)


if __name__ == "__main__":
    unittest.main()
