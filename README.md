# salt-ispconfig

Salt execution modules, states and a grain for ISPConfig. Changes go through
[ispconfig-rest](https://github.com/non7top/ispconfig-rest), so ISPConfig's own
datalog applies them.

| Name | Kind | What it does |
|---|---|---|
| `ispconfig_rest` | module, state | CRUD calls and `resource_managed`: diff the named fields, write the delta, read back |
| `ispconfig_php_default` | module, state | pin sites that follow the default PHP to a named version |
| `ispconfig_open_basedir` | module | set `php_open_basedir` on every site |
| `ispconfig` | grain | version, database name/host/user (never the password), services |

## Requirements

- ispconfig-rest answering at `https://127.0.0.1:8080/rest/api/v1` on the node.
- Its API key in `/root/.ispconfig_rest_api_key`, readable by root only.

TLS verification is off for these calls, because they never leave loopback and
the panel certificate is issued for the public name.

## Install

```
deb [trusted=yes] sigstore+https://raw.githubusercontent.com/non7top/salt-ispconfig/refs/heads/apt-repo/ ./
```

This needs [apt-cosign](https://github.com/non7top/apt-cosign). Then add the
installed directory to `file_roots` and sync:

```
file_roots:
  base:
    - /srv/salt
    - /usr/share/salt-ispconfig
```

```
salt-call --local saltutil.sync_all
```

Verify a downloaded package:

```
gh attestation verify salt-ispconfig_*.deb --repo non7top/salt-ispconfig
```

## Example

```yaml
server_web_config:
  ispconfig_rest.resource_managed:
    - path: servers/{id}/configs/web
    - fk_lookups:
        id: [servers, server_name]
    - fields:
        server_name: web1.example.com
        enable_sni: y
```

## Development

```
make test
make deb VERSION=0.0.0
```

The tests mock the API, so they do not check its real response shapes.
