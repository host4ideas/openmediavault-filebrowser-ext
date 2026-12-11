#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Validate the static assets that make up the OMV plugin package."""

from __future__ import annotations

import glob
import json
import pathlib
import sys
import xml.etree.ElementTree as ET

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "debian/control",
    "debian/changelog",
    "debian/rules",
    "debian/install",
    "debian/postinst",
    "debian/postrm",
    "debian/triggers",
    "debian/source/format",
    "debian/copyright",
    "debian/clean",
    "LICENSE",
    "README.md",
    "docs/banner.svg",
    "usr/share/openmediavault/confdb/create.d/conf.service.filebrowserext.sh",
    "usr/share/openmediavault/datamodels/conf.service.filebrowserext.json",
    "usr/share/openmediavault/datamodels/rpc.filebrowserext.json",
    "usr/share/openmediavault/engined/module/filebrowserext.inc",
    "usr/share/openmediavault/engined/rpc/filebrowserext.inc",
    "usr/share/openmediavault/workbench/component.d/omv-services-filebrowserext-form-page.yaml",
    "usr/share/openmediavault/workbench/navigation.d/services.filebrowserext.yaml",
    "usr/share/openmediavault/workbench/route.d/services.filebrowserext.yaml",
    "srv/salt/omv/deploy/filebrowserext/default.sls",
    "srv/salt/omv/deploy/filebrowserext/init.sls",
    "srv/salt/omv/deploy/filebrowserext/files/filebrowserext_apply.py",
]


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    for relative in REQUIRED_FILES:
        path = ROOT / relative
        if not path.is_file():
            fail(f"required file is missing: {relative}")

    json_files = sorted(ROOT.glob("usr/share/openmediavault/datamodels/*.json"))
    if not json_files:
        fail("no datamodel JSON files found")
    for path in json_files:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"invalid JSON in {path.relative_to(ROOT)}: {exc}")

    yaml_files = sorted(ROOT.glob("usr/share/openmediavault/workbench/**/*.yaml"))
    if not yaml_files:
        fail("no Workbench YAML files found")
    for path in yaml_files:
        try:
            yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            fail(f"invalid YAML in {path.relative_to(ROOT)}: {exc}")

    try:
        ET.parse(ROOT / "docs" / "banner.svg")
    except ET.ParseError as exc:
        fail(f"invalid SVG banner: {exc}")

    # Ensure every debian/install source actually exists. Wildcards are
    # expanded relative to the source root, matching dh_install behavior.
    for line in (ROOT / "debian/install").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        source = line.split()[0]
        matches = glob.glob(str(ROOT / source), recursive=True)
        if not matches:
            fail(f"debian/install source does not match any file: {source}")

    format_text = (ROOT / "debian/source/format").read_text(encoding="utf-8").strip()
    if format_text != "3.0 (native)":
        fail(f"unexpected debian/source/format: {format_text}")

    print(
        f"Validated {len(REQUIRED_FILES)} required files, "
        f"{len(json_files)} JSON datamodels, {len(yaml_files)} Workbench YAML "
        "files and the SVG banner."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
