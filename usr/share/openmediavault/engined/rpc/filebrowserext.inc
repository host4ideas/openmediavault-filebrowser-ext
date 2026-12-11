<?php

/**
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * This file is part of openmediavault-filebrowser-ext.
 */

namespace Engined\Rpc;

class OMVRpcServiceFileBrowserExt extends \OMV\Rpc\ServiceAbstract
{
    /**
     * Get the RPC service name.
     */
    public function getName()
    {
        return "FileBrowserExt";
    }

    /**
     * Initialize the RPC service.
     */
    public function initialize()
    {
        $this->registerMethod("getSettings");
        $this->registerMethod("setSettings");
    }

    /**
     * Get the configuration settings.
     *
     * @param params The method parameters.
     * @param context The context of the caller.
     * @return The requested configuration object.
     */
    public function getSettings($params, $context)
    {
        $this->validateMethodContext($context, [
            "role" => OMV_ROLE_ADMINISTRATOR
        ]);
        $db = \OMV\Config\Database::getInstance();
        $object = $db->get("conf.service.filebrowserext");
        return $object->getAssoc();
    }

    /**
     * Set the configuration settings.
     *
     * @param params The method parameters.
     * @param context The context of the caller.
     * @return The stored configuration object.
     */
    public function setSettings($params, $context)
    {
        $this->validateMethodContext($context, [
            "role" => OMV_ROLE_ADMINISTRATOR
        ]);
        $this->validateMethodParams($params, "rpc.filebrowserext.setsettings");

        $db = \OMV\Config\Database::getInstance();
        $object = $db->get("conf.service.filebrowserext");
        $oldEnable = filter_var(
            $object->get("enable"),
            FILTER_VALIDATE_BOOLEAN
        );
        $oldExtraYaml = trim((string) $object->get("extra_yaml"));

        $object->setAssoc($params);

        $this->validateExternalUrl($object->get("externalurl"));
        $this->validateExtraYaml($object->get("extra_yaml"));

        $externalUrl = trim((string) $object->get("externalurl"));
        if ("" === $externalUrl && $object->get("enable")) {
            throw new \OMV\ConstraintException(
                "The external URL is required when the override is enabled."
            );
        }
        if ("" !== $externalUrl) {
            $object->set("externalurl", rtrim($externalUrl, "/"));
        }

        $db->set($object);

        // Be explicit here in addition to the module listeners. This makes
        // the pending-changes banner work even if the engine daemon has not
        // been restarted after a package upgrade.
        $newEnable = filter_var(
            $object->get("enable"),
            FILTER_VALIDATE_BOOLEAN
        );
        $newExtraYaml = trim((string) $object->get("extra_yaml"));

        $moduleMngr = \OMV\Engine\Module\Manager::getInstance();
        $moduleMngr->setModuleDirty("filebrowserext");

        // Only a changed enable flag or a changed extra YAML document needs
        // a pristine official baseline. The flag change must remove stale
        // overrides; the YAML change must remove keys that were deleted from
        // the textarea. A URL or header-only change is patched directly by
        // the extension helper and does not need an extra official deploy.
        if ($oldEnable !== $newEnable ||
                $oldExtraYaml !== $newExtraYaml) {
            $moduleMngr->setModuleDirty("filebrowser");
        }

        return $object->getAssoc();
    }

    /**
     * Validate an external http(s) URL.
     *
     * @param url The URL to validate.
     * @throw \OMV\ConstraintException
     */
    private function validateExternalUrl($url)
    {
        $url = trim((string) $url);
        if ("" === $url) {
            return;
        }
        if (strlen($url) > 2048) {
            throw new \OMV\ConstraintException(
                "The external URL must not exceed 2048 characters."
            );
        }
        if (1 === preg_match('/\s/u', $url)) {
            throw new \OMV\ConstraintException(
                "The external URL must not contain whitespace."
            );
        }
        try {
            $parts = parse_url($url);
        } catch (\Throwable $e) {
            $parts = false;
        }
        if (false === $parts || !isset($parts["scheme"]) ||
                !isset($parts["host"]) || "" === $parts["host"]) {
            throw new \OMV\ConstraintException(
                "The external URL is not a valid URL."
            );
        }
        $scheme = strtolower($parts["scheme"]);
        if (!in_array($scheme, ["http", "https"], true)) {
            throw new \OMV\ConstraintException(
                "The external URL must use the http:// or https:// scheme."
            );
        }
        if (isset($parts["user"]) || isset($parts["pass"])) {
            throw new \OMV\ConstraintException(
                "The external URL must not contain user information."
            );
        }
        if (isset($parts["query"]) || isset($parts["fragment"])) {
            throw new \OMV\ConstraintException(
                "The external URL must not contain a query string or fragment."
            );
        }
        if (isset($parts["port"]) &&
                ($parts["port"] < 1 || $parts["port"] > 65535)) {
            throw new \OMV\ConstraintException(
                "The external URL contains a port outside the range 1-65535."
            );
        }
    }

    /**
     * Validate the optional extra YAML fragment. It must be a mapping so
     * it can be merged into the root of config.yaml.
     *
     * @param extra_yaml The YAML text to validate.
     * @throw \OMV\ConstraintException
     */
    private function validateExtraYaml($extra_yaml)
    {
        $extra_yaml = (string) $extra_yaml;
        if ("" === trim($extra_yaml)) {
            return;
        }
        if (!function_exists("yaml_parse")) {
            throw new \OMV\Exception(
                "The PHP YAML extension is required to validate extra YAML."
            );
        }
        try {
            $data = @yaml_parse($extra_yaml);
        } catch (\Throwable $e) {
            $data = false;
        }
        if (false === $data) {
            throw new \OMV\ConstraintException(
                "The extra YAML is not valid YAML."
            );
        }
        if (null === $data) {
            return;
        }
        if (!is_assoc_array($data)) {
            throw new \OMV\ConstraintException(
                "The extra YAML must contain a mapping at its root."
            );
        }
        foreach (array_keys($data) as $key) {
            if (!is_string($key) || "" === $key) {
                throw new \OMV\ConstraintException(
                    "The extra YAML top-level keys must be non-empty strings."
                );
            }
        }
    }
}
