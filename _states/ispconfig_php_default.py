"""
Keep every site off the node's default PHP: pin any site that follows it to `name`.

This is how the default is "disabled" - ISPConfig has no switch for it, and its site form
always offers it. A site that picks it is moved to the named version on the next run.
"""

from salt.exceptions import CommandExecutionError

__virtualname__ = "ispconfig_php_default"


def __virtual__():
    if "ispconfig_php_default.pin" in __salt__:
        return __virtualname__
    return (False, "ispconfig_php_default execution module is unavailable")


def pinned(name, server_id=1):
    """
    Pin default-following php-fpm / fast-cgi sites to the PHP version called `name`
    (e.g. PHP_83), by the version's name on this node.
    """
    ret = {"name": name, "changes": {}, "result": True, "comment": ""}
    try:
        plan = __salt__["ispconfig_php_default.pin"](
            name, test=True, server_id=server_id
        )
    except CommandExecutionError as exc:
        ret["result"] = False
        ret["comment"] = str(exc)
        return ret
    pending = plan["changes"]
    if not pending:
        ret["comment"] = "No site follows the default PHP."
        if plan["not_pinnable"]:
            ret["comment"] += " {} site(s) in another mode cannot be pinned.".format(
                len(plan["not_pinnable"])
            )
        return ret
    ret["changes"] = {c["domain"]: "server_php_id -> {}".format(name) for c in pending}
    if __opts__["test"]:
        ret["result"] = None
        ret["comment"] = "{} site(s) would be pinned to {}.".format(len(pending), name)
        return ret
    __salt__["ispconfig_php_default.pin"](name, test=False, server_id=server_id)
    ret["comment"] = "Pinned {} site(s) to {}.".format(len(pending), name)
    return ret
