# SPDX-License-Identifier: GPL-3.0-only
#
# This file is part of openmediavault-filebrowser-ext.
#
# This state is deployed by the OMV module `filebrowserext`. The module
# declares `deployAfter: [filebrowser]`, and the extension module is marked
# dirty whenever the official File Browser settings are modified. As a
# result the official state always regenerates its files first and this
# state applies the overlay immediately afterwards.
#
# Manual test:
#   omv-salt deploy run filebrowserext
#   /usr/lib/openmediavault-filebrowser-ext/filebrowserext_apply.py all \
#       --settings /run/openmediavault-filebrowser-ext/settings.json --check
#   grep -n externalUrl /var/lib/filebrowser/config.yaml
#   grep -n X-Forwarded /var/lib/filebrowser/Caddyfile

{% set config = salt['omv_conf.get']('conf.service.filebrowserext') %}
{% set fbconfig = salt['omv_conf.get']('conf.service.filebrowser') %}
{% set ext_enabled = config.get('enable', False) | to_bool %}
{% set fb_enabled = fbconfig.get('enable', False) | to_bool %}
{% set externalurl = config.get('externalurl', '') %}
{% set preserve_hostport = config.get('preserve_hostport', True) | to_bool %}
{% set force_https_proto = config.get('force_https_proto', True) | to_bool %}
{% set extra_yaml = config.get('extra_yaml', '') %}

{% set config_file = '/var/lib/filebrowser/config.yaml' %}
{% set caddyfile = '/var/lib/filebrowser/Caddyfile' %}
{% set settings_file = '/run/openmediavault-filebrowser-ext/settings.json' %}
{% set helper = '/usr/lib/openmediavault-filebrowser-ext/filebrowserext_apply.py' %}
{% set has_config = salt['file.file_exists'](config_file) %}
{% set has_caddy = salt['file.file_exists'](caddyfile) %}
{% set app_service = 'filebrowser-app' if salt['file.file_exists']('/etc/containers/systemd/filebrowser-app.container') else ('container-filebrowser-app' if salt['file.file_exists']('/etc/systemd/system/container-filebrowser-app.service') else '') %}
{% set proxy_service = 'filebrowser-proxy' if salt['file.file_exists']('/etc/containers/systemd/filebrowser-proxy.container') else ('container-filebrowser-proxy' if salt['file.file_exists']('/etc/systemd/system/container-filebrowser-proxy.service') else '') %}

filebrowserext_run_dir:
  file.directory:
    - name: /run/openmediavault-filebrowser-ext
    - user: root
    - group: root
    - mode: '0700'

filebrowserext_helper:
  file.exists:
    - name: {{ helper }}

# Settings are passed as JSON instead of shell arguments. This keeps
# multi-line extra YAML, quotes and Unicode safe.
filebrowserext_settings:
  file.managed:
    - name: {{ settings_file }}
    - contents: |
        {
          "enable": {{ ext_enabled | json }},
          "externalurl": {{ externalurl | json }},
          "preserve_hostport": {{ preserve_hostport | json }},
          "force_https_proto": {{ force_https_proto | json }},
          "extra_yaml": {{ extra_yaml | json }}
        }
    - user: root
    - group: root
    - mode: '0600'
    - require:
      - file: filebrowserext_run_dir

{% if ext_enabled and has_config %}
filebrowserext_apply_config:
  cmd.run:
    - name: /usr/bin/python3 {{ helper }} config --settings {{ settings_file }}
    - unless: /usr/bin/python3 {{ helper }} config --check --settings {{ settings_file }}
    - require:
      - file: filebrowserext_helper
      - file: filebrowserext_settings
{% endif %}

{% if ext_enabled and has_caddy %}
filebrowserext_apply_caddy:
  cmd.run:
    - name: /usr/bin/python3 {{ helper }} caddy --settings {{ settings_file }}
    - unless: /usr/bin/python3 {{ helper }} caddy --check --settings {{ settings_file }}
    - require:
      - file: filebrowserext_helper
      - file: filebrowserext_settings
{% endif %}

# Restart only the service whose file changed. The cmd.run states above
# report a change only when their `unless` check detected a difference.
# `onchanges` therefore avoids unnecessary restarts and does not start a
# manually stopped service when nothing changed.

{% if ext_enabled and fb_enabled and has_config and app_service %}
filebrowserext_restart_app:
  module.run:
    - service.restart:
      - name: {{ app_service }}
    - onchanges:
      - cmd: filebrowserext_apply_config
{% endif %}

{% if ext_enabled and fb_enabled and has_caddy and proxy_service %}
filebrowserext_restart_proxy:
  module.run:
    - service.restart:
      - name: {{ proxy_service }}
    - onchanges:
      - cmd: filebrowserext_apply_caddy
{% endif %}
