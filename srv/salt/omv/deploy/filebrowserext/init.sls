# SPDX-License-Identifier: GPL-3.0-only
#
# This file is part of openmediavault-filebrowser-ext.

# Make sure custom Jinja filters are registered.
{% set _ = salt['omv_utils.register_jinja_filters']() %}

include:
  - .{{ salt['pillar.get']('deploy_filebrowserext', 'default') }}
