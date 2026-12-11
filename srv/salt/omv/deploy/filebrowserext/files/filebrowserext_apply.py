#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
#
# This file is part of openmediavault-filebrowser-ext.
#
# OpenMediaVault FileBrowser Ext is free software: you can redistribute it
# and/or modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation, version 3 only.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY
# or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License
# for more details.

"""Apply the FileBrowser extension overrides.

The official openmediavault-filebrowser Salt state owns
``/var/lib/filebrowser/config.yaml`` and ``/var/lib/filebrowser/Caddyfile``.
It rewrites both files on every deployment. This helper is executed *after*
that state and applies a small, idempotent overlay:

* ``http.port``, ``http.baseURL`` and ``http.externalUrl`` in config.yaml.
* Optional extra YAML merged at the document root.
* Host / X-Forwarded-* headers in the two FileBrowser reverse_proxy blocks.

The helper is deliberately conservative:

* It never creates missing target files. If the official plugin has not
  deployed them yet there is nothing to patch.
* It refuses to follow symlinks and writes atomically while preserving the
  original owner and mode.
* ``--check`` exits 0 if the file is already in the desired state and 1 if
  a change is required. This is used by Salt's ``unless`` requisite so the
  services are only restarted when something really changed.
"""

from __future__ import annotations

import argparse
import copy
import errno
import json
import os
import re
import stat
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import yaml
except ImportError:  # pragma: no cover - handled with a useful error message
    yaml = None  # type: ignore[assignment]


DEFAULT_CONFIG_FILE = "/var/lib/filebrowser/config.yaml"
DEFAULT_CADDYFILE = "/var/lib/filebrowser/Caddyfile"
DEFAULT_SETTINGS_FILE = "/run/openmediavault-filebrowser-ext/settings.json"

HTTP_PORT = 8080
HTTP_BASE_URL = "/"

MANAGED_HEADER_RE = re.compile(
    r"^\s*header_up\s+"
    r"(?:Host|X-Forwarded-Host|X-Forwarded-For|X-Forwarded-Proto)"
    r"(?:\s|$)",
    re.IGNORECASE,
)
TARGET_PROXY_RE = re.compile(
    r"^reverse_proxy\s+(?:https?://)?filebrowser-app:8080(?:\s|\{|$)"
)
HANDLE_RE = re.compile(r"^handle(?:\s|$)")
PLACEHOLDER_RE = re.compile(r"\{[^{}\s]+\}")


class ApplyError(Exception):
    """A configuration or deployment error."""


@dataclass
class Settings:
    enable: bool = False
    externalurl: str = ""
    preserve_hostport: bool = True
    force_https_proto: bool = True
    extra_yaml: str = ""


@dataclass
class Block:
    start: int
    end: int
    header: str
    depth: int


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def normalize_external_url(value: str) -> str:
    """Validate and normalize an external http(s) URL.

    The URL is stored without a trailing slash because FileBrowser appends
    share paths to it. A path prefix such as ``https://host/files`` is kept.
    """

    url = (value or "").strip()
    if not url:
        return ""
    if any(ch.isspace() or ord(ch) < 0x20 for ch in url):
        raise ApplyError("externalurl must not contain whitespace or control characters")
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise ApplyError(f"externalurl is not a valid URL: {exc}") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise ApplyError("externalurl must use the http:// or https:// scheme")
    if not parts.netloc or not parts.hostname:
        raise ApplyError("externalurl must contain a host")
    if parts.query or parts.fragment:
        raise ApplyError("externalurl must not contain a query string or fragment")
    if parts.username is not None or parts.password is not None:
        raise ApplyError("externalurl must not contain user information")
    try:
        port = parts.port
    except ValueError as exc:
        raise ApplyError(f"externalurl contains an invalid port: {exc}") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ApplyError("externalurl contains a port outside the range 1-65535")
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc, path, "", ""))


def load_settings(path: str) -> Settings:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError as exc:
        raise ApplyError(f"settings file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ApplyError(f"invalid JSON in settings file {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ApplyError(f"settings file {path} must contain a JSON object")

    settings = Settings(
        enable=_as_bool(raw.get("enable"), False),
        externalurl=str(raw.get("externalurl") or "").strip(),
        preserve_hostport=_as_bool(raw.get("preserve_hostport"), True),
        force_https_proto=_as_bool(raw.get("force_https_proto"), True),
        extra_yaml=str(raw.get("extra_yaml") or ""),
    )
    if settings.enable:
        settings.externalurl = normalize_external_url(settings.externalurl)
        if not settings.externalurl:
            raise ApplyError("enable is true but externalurl is empty")
    return settings


def _require_yaml() -> None:
    if yaml is None:
        raise ApplyError(
            "PyYAML is not installed; install the python3-yaml package"
        )


def deep_merge(base: Dict[str, Any], overlay: Dict[str, Any]) -> None:
    """Recursively merge *overlay* into *base*.

    Mappings are merged, all other values (including lists) are replaced.
    """

    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)


def _yaml_dumper() -> Any:
    _require_yaml()

    class IndentDumper(yaml.SafeDumper):
        def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
            # Indent sequences below their parent key instead of using the
            # "indentless" style produced by PyYAML by default.
            return super().increase_indent(flow, False)

        def ignore_aliases(self, data: Any) -> bool:
            return True

    return IndentDumper


def render_config(text: str, settings: Settings) -> str:
    """Return config.yaml with the extension overlay applied.

    When the override is disabled the official file is left byte-for-byte
    untouched. Toggling the feature off schedules the official Salt state,
    which regenerates the pristine file, so no destructive cleanup is needed
    here. This also avoids undoing a manual fix on the first package install
    while the feature still has its default ``enable=false`` value.
    """

    if not settings.enable:
        return text

    _require_yaml()
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ApplyError(f"config.yaml contains invalid YAML: {exc}") from exc
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise ApplyError("config.yaml must contain a YAML mapping at its root")

    if settings.extra_yaml.strip():
        try:
            extra = yaml.safe_load(settings.extra_yaml)
        except yaml.YAMLError as exc:
            raise ApplyError(f"extra_yaml contains invalid YAML: {exc}") from exc
        if extra is None:
            extra = {}
        if not isinstance(extra, dict):
            raise ApplyError("extra_yaml must contain a YAML mapping at its root")
        for key in extra:
            if not isinstance(key, str) or not key:
                raise ApplyError("extra_yaml top-level keys must be non-empty strings")
        deep_merge(config, extra)

    http = config.get("http")
    if http is None:
        http = {}
        config["http"] = http
    if not isinstance(http, dict):
        raise ApplyError("config.yaml key 'http' must be a mapping")
    http["port"] = HTTP_PORT
    http["baseURL"] = HTTP_BASE_URL
    http["externalUrl"] = settings.externalurl

    try:
        dumped = yaml.dump(
            config,
            Dumper=_yaml_dumper(),
            default_flow_style=False,
            sort_keys=False,
            allow_unicode=True,
            width=4096,
            indent=2,
        )
    except yaml.YAMLError as exc:
        raise ApplyError(f"failed to serialize config.yaml: {exc}") from exc
    if not dumped.endswith("\n"):
        dumped += "\n"
    return dumped


def _structural_line(line: str) -> str:
    """Return a line suitable for counting block braces.

    Caddy placeholders such as ``{http.request.hostport}`` look like braces
    but are not block delimiters. Comments are ignored as well.
    """

    output: List[str] = []
    quote: Optional[str] = None
    escaped = False
    for ch in line:
        if escaped:
            output.append(ch)
            escaped = False
            continue
        if ch == "\\" and quote is not None:
            output.append(ch)
            escaped = True
            continue
        if quote is not None:
            if ch == quote:
                quote = None
            output.append(ch)
            continue
        if ch in ("'", '"'):
            quote = ch
            output.append(ch)
            continue
        if ch == "#":
            break
        output.append(ch)
    structural = "".join(output)
    return PLACEHOLDER_RE.sub("", structural)


def parse_blocks(lines: Sequence[str]) -> List[Block]:
    """Find Caddyfile blocks using structural brace depth."""

    stack: List[Tuple[int, str, int]] = []
    blocks: List[Block] = []
    for index, line in enumerate(lines):
        structural = _structural_line(line)
        closes = structural.count("}")
        opens = structural.count("{")
        for _ in range(closes):
            if not stack:
                continue
            start, header, depth = stack.pop()
            blocks.append(Block(start, index, header, depth))
        for _ in range(opens):
            stack.append((index, line.strip(), len(stack)))
    for start, header, depth in stack:
        blocks.append(Block(start, len(lines) - 1, header, depth))
    return blocks


def _inside(index: int, ranges: Sequence[Tuple[int, int]]) -> bool:
    return any(start < index < end for start, end in ranges)


def _patch_block(lines: Sequence[str], block: Block, settings: Settings) -> List[str]:
    opener = lines[block.start]
    closer = lines[block.end]
    if "{" not in opener:
        raise ApplyError(
            f"unable to parse Caddyfile block starting at line {block.start + 1}"
        )
    if not closer.strip().startswith("}"):
        raise ApplyError(
            f"unexpected Caddyfile block ending at line {block.end + 1}"
        )

    body = list(lines[block.start + 1:block.end])
    body_indent: Optional[str] = None
    for line in body:
        if line.strip():
            body_indent = line[:len(line) - len(line.lstrip())]
            break
    if body_indent is None:
        opener_indent = opener[:len(opener) - len(opener.lstrip())]
        body_indent = opener_indent + "  "

    kept = [line for line in body if not MANAGED_HEADER_RE.match(line)]
    while kept and not kept[0].strip():
        kept.pop(0)

    headers: List[str] = []
    if settings.preserve_hostport:
        headers.append(f"{body_indent}header_up Host {{http.request.hostport}}")
        headers.append(f"{body_indent}header_up X-Forwarded-Host {{http.request.hostport}}")
    else:
        headers.append(f"{body_indent}header_up Host {{host}}")
    headers.append(f"{body_indent}header_up X-Forwarded-For {{remote_host}}")
    proto = "https" if settings.force_https_proto else "{scheme}"
    headers.append(f"{body_indent}header_up X-Forwarded-Proto {proto}")

    return [opener] + headers + kept + [closer]


def render_caddy(text: str, settings: Settings) -> str:
    """Return the Caddyfile with FileBrowser proxy headers patched.

    Like render_config(), this is a no-op when the override is disabled.
    """

    if not settings.enable:
        return text

    newline = "\r\n" if "\r\n" in text else "\n"
    had_final_newline = text.endswith(newline)
    lines = text.split(newline)
    if had_final_newline:
        lines = lines[:-1]
    if not lines:
        raise ApplyError("Caddyfile is empty")

    blocks = parse_blocks(lines)
    handle_blocks = [block for block in blocks if HANDLE_RE.match(block.header)]
    handle_ranges = [(block.start, block.end) for block in handle_blocks]

    targets = [
        block
        for block in blocks
        if TARGET_PROXY_RE.match(block.header)
        and _inside(block.start, handle_ranges)
    ]
    # If the upstream template changes and no longer uses handle blocks,
    # fall back to every FileBrowser reverse_proxy block.
    if not targets:
        targets = [
            block for block in blocks if TARGET_PROXY_RE.match(block.header)
        ]
    if not targets:
        raise ApplyError(
            "Caddyfile does not contain a "
            "reverse_proxy filebrowser-app:8080 block"
        )

    for block in sorted(targets, key=lambda item: item.start, reverse=True):
        replacement = _patch_block(lines, block, settings)
        lines[block.start:block.end + 1] = replacement

    rendered = newline.join(lines)
    if had_final_newline:
        rendered += newline
    return rendered


def read_regular_file(path: str) -> Tuple[Optional[str], Optional[os.stat_result]]:
    """Read a regular file without following a symlink.

    Returns (None, None) if the file does not exist. Raises ApplyError for
    symlinks or non-regular files.
    """

    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ApplyError(f"{path} is a symbolic link; refusing to modify it")
        raise

    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ApplyError(f"{path} is not a regular file")
        with os.fdopen(fd, "r", encoding="utf-8", newline="") as handle:
            fd = -1
            return handle.read(), st
    finally:
        if fd >= 0:
            os.close(fd)


def write_regular_file(path: str, content: str, st: os.stat_result) -> None:
    """Atomically replace *path* while preserving owner and mode."""

    directory = os.path.dirname(path) or "."
    fd, temp_path = tempfile.mkstemp(prefix=".filebrowserext.", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, stat.S_IMODE(st.st_mode))
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(temp_path, st.st_uid, st.st_gid)
        os.replace(temp_path, path)
        temp_path = ""
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass


def process_target(
    target: str,
    settings: Settings,
    config_file: str,
    caddyfile: str,
    check: bool,
) -> bool:
    if not settings.enable:
        return False
    path = config_file if target == "config" else caddyfile
    text, st = read_regular_file(path)
    if text is None:
        return False
    if target == "config":
        rendered = render_config(text, settings)
    elif target == "caddy":
        rendered = render_caddy(text, settings)
    else:  # pragma: no cover - argparse restricts this
        raise ApplyError(f"unknown target: {target}")

    changed = rendered != text
    if changed and not check:
        if st is None:  # pragma: no cover - read_regular_file guarantees this
            raise ApplyError(f"cannot stat {path}")
        write_regular_file(path, rendered, st)
    return changed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply FileBrowser extension overrides."
    )
    parser.add_argument(
        "target",
        choices=("config", "caddy", "all"),
        help="file to patch",
    )
    parser.add_argument(
        "--settings",
        default=DEFAULT_SETTINGS_FILE,
        help="path to the JSON settings file",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 if a change is required",
    )
    parser.add_argument(
        "--config-file",
        default=DEFAULT_CONFIG_FILE,
        help="path to config.yaml",
    )
    parser.add_argument(
        "--caddyfile",
        default=DEFAULT_CADDYFILE,
        help="path to the Caddyfile",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress informational output",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(args.settings)
        targets = ("config", "caddy") if args.target == "all" else (args.target,)
        changed = False
        for target in targets:
            target_changed = process_target(
                target,
                settings,
                args.config_file,
                args.caddyfile,
                args.check,
            )
            changed = changed or target_changed
            if not args.check and not args.quiet:
                state = "updated" if target_changed else "unchanged"
                print(f"filebrowserext: {target} {state}")
        if args.check:
            return 1 if changed else 0
        return 0
    except (ApplyError, OSError, UnicodeError) as exc:
        print(f"filebrowserext: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
