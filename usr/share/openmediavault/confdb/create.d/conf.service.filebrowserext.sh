#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
#
# This file is part of openmediavault-filebrowser-ext.

set -e

. /usr/share/openmediavault/scripts/helper-functions

########################################################################
# Update the configuration.
# <config>
#   <services>
#     <filebrowserext>
#       <enable>0|1</enable>
#       <externalurl></externalurl>
#       <preserve_hostport>0|1</preserve_hostport>
#       <force_https_proto>0|1</force_https_proto>
#       <extra_yaml></extra_yaml>
#     </filebrowserext>
#   </services>
# </config>
########################################################################
if ! omv_config_exists "/config/services/filebrowserext"; then
	omv_config_add_node "/config/services" "filebrowserext"
fi

# Add defaults for new keys as well. This keeps the create script useful
# for upgrades that introduce additional fields.
if ! omv_config_exists "/config/services/filebrowserext/enable"; then
	omv_config_add_key "/config/services/filebrowserext" "enable" "0"
fi
if ! omv_config_exists "/config/services/filebrowserext/externalurl"; then
	omv_config_add_key "/config/services/filebrowserext" "externalurl" ""
fi
if ! omv_config_exists "/config/services/filebrowserext/preserve_hostport"; then
	omv_config_add_key "/config/services/filebrowserext" "preserve_hostport" "1"
fi
if ! omv_config_exists "/config/services/filebrowserext/force_https_proto"; then
	omv_config_add_key "/config/services/filebrowserext" "force_https_proto" "1"
fi
if ! omv_config_exists "/config/services/filebrowserext/extra_yaml"; then
	omv_config_add_key "/config/services/filebrowserext" "extra_yaml" ""
fi

exit 0
