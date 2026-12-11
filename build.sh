#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
#
# Build helper for source trees copied from a file system that does not
# preserve Unix modes (e.g. a Windows checkout).
#
# Usage: sh ./build.sh [extra dpkg-buildpackage arguments]

set -eu

cd "$(dirname "$0")"

chmod +x \
	debian/rules \
	debian/postinst \
	debian/postrm \
	usr/share/openmediavault/confdb/create.d/conf.service.filebrowserext.sh \
	srv/salt/omv/deploy/filebrowserext/files/filebrowserext_apply.py

if ! command -v dpkg-buildpackage >/dev/null 2>&1; then
	echo "dpkg-buildpackage not found; run this on Debian/OMV." >&2
	exit 1
fi

exec dpkg-buildpackage -us -uc "$@"
