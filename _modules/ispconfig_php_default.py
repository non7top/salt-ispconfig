"""
Find the sites that follow a node's default PHP (server_php_id = 0) and pin them to a
named additional PHP version, through the ISPConfig REST API.

The default PHP is whatever the node's server.config php_* paths point at. Changing
those paths moves every site that follows the default, so
pin them first. server_php_id differs between nodes (PHP_74 and PHP_81 are swapped on
some), so the target is always resolved by name on the node being run.
"""

from salt.exceptions import CommandExecutionError

__virtualname__ = "ispconfig_php_default"

PAGE = 100
# resolveServerPhpId() in ispconfig-rest resets server_php_id to 0 for every other mode,
# so a site in another mode cannot be pinned.
PINNABLE_MODES = ("php-fpm", "fast-cgi")


def __virtual__():
    return __virtualname__


def _rows(path):
    rows, offset = [], 0
    while True:
        sep = "&" if "?" in path else "?"
        body = __salt__["ispconfig_rest.get"](
            "{}{}limit={}&offset={}".format(path, sep, PAGE, offset)
        )
        page = body.get("data", []) if isinstance(body, dict) else body
        rows.extend(page)
        total = (
            (body.get("meta") or {}).get("total") if isinstance(body, dict) else None
        )
        offset += PAGE
        if not page or total is None or offset >= total:
            return rows


def _row_id(row):
    return row.get("id", row.get("server_php_id"))


def _supports_fpm(version):
    """True when the version has a php-fpm backend: a pool dir plus one more fpm field.

    Additional versions often carry only a fastcgi wrapper; a php-fpm site pinned to one
    of those gets no pool and returns 503.
    """
    if not (version.get("php_fpm_pool_dir") or "").strip():
        return False
    return any(
        (version.get(field) or "").strip()
        for field in ("php_fpm_init_script", "php_fpm_ini_dir", "php_fpm_socket_dir")
    )


def sites(server_id=1):
    """
    List vhost sites on this node that follow the default PHP.

    Returns {"pinnable": [...], "other_modes": [...]}; other_modes follow the default
    but are not php-fpm or fast-cgi, so they cannot be pinned and need a decision.

    CLI Example:
        salt-call --local ispconfig_php_default.sites
    """
    result = {"pinnable": [], "other_modes": []}
    for row in _rows("sites/web-domains"):
        if row.get("type") not in ("vhost", "vhostsubdomain"):
            continue
        if int(row.get("server_id") or 0) != int(server_id):
            continue
        if int(row.get("server_php_id") or 0) != 0:
            continue
        entry = {
            "id": row.get("id"),
            "domain": row.get("domain"),
            "php": row.get("php"),
            "active": row.get("active"),
        }
        key = "pinnable" if row.get("php") in PINNABLE_MODES else "other_modes"
        result[key].append(entry)
    return result


def pin(php_name, test=True, server_id=1):
    """
    Pin every default-following php-fpm / fast-cgi site to the PHP version named
    php_name (e.g. PHP_74), by PUT sites/web-domains/{id} {"server_php_id": ...}.

    Dry run unless test=False. Refuses to run while enable_sni is not 'y' on the node:
    a PUT on an SSL site then fails the SNI check (422).

    CLI Example:
        salt-call --local ispconfig_php_default.pin PHP_74
        salt-call --local ispconfig_php_default.pin PHP_74 test=False
    """
    versions = [
        v
        for v in _rows("servers/{}/php-versions".format(server_id))
        if v.get("name") == php_name
    ]
    if len(versions) != 1:
        raise CommandExecutionError(
            "expected exactly one PHP version named {} on server {}, found {}".format(
                php_name, server_id, len(versions)
            )
        )
    target = versions[0]
    if target.get("active") not in (True, "y"):
        raise CommandExecutionError(
            "{} is not active on server {}".format(php_name, server_id)
        )
    target_id = int(_row_id(target))

    web_config = __salt__["ispconfig_rest.get"](
        "servers/{}/configs/web".format(server_id)
    )
    web_config = web_config.get("data", web_config)
    if web_config.get("enable_sni") != "y":
        raise CommandExecutionError(
            "enable_sni is {!r} on server {}; enable SNI in the server's web config first".format(
                web_config.get("enable_sni"), server_id
            )
        )

    found = sites(server_id)
    not_pinnable = list(found["other_modes"])
    changes = []
    for site in found["pinnable"]:
        if site["php"] == "php-fpm" and not _supports_fpm(target):
            not_pinnable.append(dict(site, reason="target has no php-fpm backend"))
            continue
        change = {
            "id": site["id"],
            "domain": site["domain"],
            "server_php_id": target_id,
            "applied": False,
        }
        if not test:
            __salt__["ispconfig_rest.put"](
                "sites/web-domains/{}".format(site["id"]), {"server_php_id": target_id}
            )
            change["applied"] = True
        changes.append(change)
    return {
        "test": bool(test),
        "target": php_name,
        "target_server_php_id": target_id,
        "changes": changes,
        "not_pinnable": not_pinnable,
    }
