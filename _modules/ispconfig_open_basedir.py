"""
Set the per-site php_open_basedir on every vhost, through the ISPConfig REST API.

The server plugin ignores server.config's php_open_basedir and, for an empty per-site
value, falls back to the document root; only the per-site field decides. The literal
'none' is passed through verbatim by the pool and starter templates and PHP reads it as
no restriction, so it is the default target.
"""

from salt.exceptions import CommandExecutionError

__virtualname__ = "ispconfig_open_basedir"

PAGE = 100
SITE_TYPES = ("vhost", "vhostsubdomain")
# No PHP is executed for these, so the field has no effect.
NO_PHP = ("no",)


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


def plan(value="none", server_id=1):
    """
    Per-site changes needed to make php_open_basedir equal `value`.

    Returns {"changes": [...], "unchanged": n, "not_applicable": [...]}. Each change has
    the domain, the current value's length and first path, and the target. custom_php_ini_sets_it marks sites whose own php.ini text mentions
    open_basedir, where the effect of this field is not established.

    CLI Example:
        salt-call --local ispconfig_open_basedir.plan
    """
    changes, unchanged, not_applicable = [], 0, []
    for row in _rows("sites/web-domains"):
        if row.get("type") not in SITE_TYPES:
            continue
        if int(row.get("server_id") or 0) != int(server_id):
            continue
        current = row.get("php_open_basedir") or ""
        if row.get("php") in NO_PHP:
            not_applicable.append(
                {
                    "id": row.get("id"),
                    "domain": row.get("domain"),
                    "php": row.get("php"),
                }
            )
            continue
        if current == value:
            unchanged += 1
            continue
        changes.append(
            {
                "id": row.get("id"),
                "domain": row.get("domain"),
                "php": row.get("php"),
                "active": row.get("active"),
                "current_length": len(current),
                "current_first_path": current.split(":", 1)[0],
                "target": value,
                "custom_php_ini_sets_it": "open_basedir"
                in (row.get("custom_php_ini") or ""),
            }
        )
    return {
        "changes": changes,
        "unchanged": unchanged,
        "not_applicable": not_applicable,
    }


def apply(value="none", test=True, server_id=1):
    """
    Write `value` to php_open_basedir on every site plan() lists, one PUT per site.

    Dry run unless test=False. Refuses to run while enable_sni is not 'y' on the node: a
    PUT on an SSL site then fails the SNI check (422).

    CLI Example:
        salt-call --local ispconfig_open_basedir.apply
        salt-call --local ispconfig_open_basedir.apply test=False
    """
    if not isinstance(value, str):
        raise CommandExecutionError("value must be a string")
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
    result = plan(value, server_id)
    for change in result["changes"]:
        change["applied"] = False
        if not test:
            __salt__["ispconfig_rest.put"](
                "sites/web-domains/{}".format(change["id"]), {"php_open_basedir": value}
            )
            change["applied"] = True
    result["test"] = bool(test)
    return result
