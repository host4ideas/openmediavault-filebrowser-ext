<?php

/**
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * This file is part of openmediavault-filebrowser-ext.
 */

namespace Engined\Module;

/**
 * Deploy the FileBrowser extension overlay.
 *
 * The module is intentionally tiny. The actual work is done by the Salt
 * state `omv.deploy.filebrowserext`, which is executed by the standard
 * OMV module deployment machinery.
 */
class FileBrowserExt extends \OMV\Engine\Module\ServiceAbstract implements \OMV\Engine\Notify\IListener
{
    /**
     * The module name. It must match the Salt state directory name and
     * the name used by `omv_module_set_dirty`.
     */
    public function getName()
    {
        return "filebrowserext";
    }

    /**
     * Text shown in the pending configuration changes list.
     */
    public function getDescription()
    {
        return gettext("File Browser (Extended)");
    }

    /**
     * The official filebrowser state regenerates config.yaml and the
     * Caddyfile. Always deploy this module afterwards so the overlay wins.
     */
    public function deployAfter(): array
    {
        return ["filebrowser"];
    }

    /**
     * Called when the extension configuration is modified in the database.
     *
     * The RPC service decides whether the official module must also be
     * scheduled (enable or extra YAML changed). This listener is the safety
     * net that guarantees the overlay itself is redeployed.
     *
     * @param type The event message type.
     * @param path The event message path.
     * @param object The configuration object.
     */
    final public function onModifyExt($type, $path, $object)
    {
        $this->setDirty();
    }

    /**
     * Bind the configuration change listeners.
     *
     * @param dispatcher The notification dispatcher.
     */
    public function bindListeners(\OMV\Engine\Notify\Dispatcher $dispatcher)
    {
        // Any change to this plugin's settings must schedule an overlay
        // deployment and a clean official deployment before it.
        $dispatcher->addListener(
            OMV_NOTIFY_MODIFY,
            "org.openmediavault.conf.service.filebrowserext",
            [$this, "onModifyExt"]
        );
        // Changes to the official File Browser settings must re-apply the
        // overlay after the official state has regenerated its files.
        $dispatcher->addListener(
            OMV_NOTIFY_MODIFY,
            "org.openmediavault.conf.service.filebrowser",
            [$this, "setDirty"]
        );
    }
}
