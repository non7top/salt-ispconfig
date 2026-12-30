"""
Generic client for the ISPConfig REST API (non7top/ispconfig-rest) - used
instead of raw SQL because SQL bypasses sys_datalog, so nothing the panel
generates from a change actually regenerates. Deliberately generic
(GET/POST/PUT/DELETE plus a natural-key lookup) rather than one function
per resource, since the API itself is a uniform CRUD surface. Credentials
come from the on-disk key file, never pillar (masterless, none exists).
"""

import json
import os
import ssl
import urllib.error
import urllib.request

from salt.exceptions import CommandExecutionError

__virtualname__ = "ispconfig_rest"

KEY_FILE = "/root/.ispconfig_rest_api_key"
BASE_URL = "https://127.0.0.1:8080/rest/api/v1"
# The API's list default is 25 and its maximum is 100; an unpaged GET silently truncates.
_PAGE_SIZE = 100


def __virtual__():
    """Only on a node that actually has ISPConfig installed."""
    if os.path.isdir("/usr/local/ispconfig"):
        return __virtualname__
    return (False, "ispconfig_rest: /usr/local/ispconfig not present")


def _ctx():
    # TLS verification off: the cert is for the public FQDN and this never leaves loopback.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _key():
    if not os.path.isfile(KEY_FILE):
        raise CommandExecutionError(
            "{} missing - is ispconfig-rest set up on this node, "
            "and has 'salt-call --local saltutil.sync_all' run since "
            "ispconfig_rest was added?".format(KEY_FILE)
        )
    with open(KEY_FILE, encoding="utf-8") as handle:
        key = handle.read().strip()
    if not key:
        raise CommandExecutionError("{} is empty".format(KEY_FILE))
    return key


def _request(method, path, data=None):
    url = "{}/{}".format(BASE_URL, path.lstrip("/"))
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "X-API-Key": _key(),
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ctx()) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        # Surfaced verbatim, not swallowed.
        detail = exc.read().decode("utf-8", "replace")
        raise CommandExecutionError(
            "ISPConfig REST API {} {}: HTTP {} - {}".format(
                method, path, exc.code, detail
            )
        ) from exc
    except urllib.error.URLError as exc:
        raise CommandExecutionError(
            "ISPConfig REST API {} {}: {}".format(method, path, exc.reason)
        ) from exc


def get(path):
    """
    GET one ISPConfig REST API path, returning the decoded JSON body.

    CLI Example:
        salt-call --local ispconfig_rest.get servers/1
    """
    return _request("GET", path)


def post(path, data):
    """
    POST to one ISPConfig REST API path with a JSON body.

    CLI Example:
        salt-call --local ispconfig_rest.post clients '{"username": "x"}'
    """
    return _request("POST", path, data)


def put(path, data):
    """
    PUT (partial update) to one ISPConfig REST API path with a JSON body.

    CLI Example:
        salt-call --local ispconfig_rest.put servers/1 '{"web_server": 1}'
    """
    return _request("PUT", path, data)


def delete(path):
    """
    DELETE one ISPConfig REST API path.

    CLI Example:
        salt-call --local ispconfig_rest.delete sites/web-domains/5
    """
    return _request("DELETE", path)


def find(path, key, value, id_field="id"):
    """
    Look up one object by a natural key, returning its id_field or None.
    Handles both index shapes this API returns: {"data": [...]} or a bare list.

    CLI Example:
        salt-call --local ispconfig_rest.find servers server_name web1.example.com
    """
    offset = 0
    while True:
        body = get("{}?limit={}&offset={}".format(path, _PAGE_SIZE, offset))
        rows = body.get("data", body) if isinstance(body, dict) else body
        if isinstance(rows, dict):
            rows = [rows]
        rows = rows or []
        for row in rows:
            if str(row.get(key)) == str(value):
                return row.get(id_field)
        offset += _PAGE_SIZE
        if len(rows) < _PAGE_SIZE:
            return None
