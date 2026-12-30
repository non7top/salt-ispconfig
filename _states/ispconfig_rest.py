"""
Generic ISPConfig REST API resource state: GET, diff only the named
fields, PUT the delta, verify by re-reading. One comparison shared by
test and real mode.
"""

from salt.exceptions import CommandExecutionError

__virtualname__ = "ispconfig_rest"


def __virtual__():
    if "ispconfig_rest.get" in __salt__:
        return __virtualname__
    return (False, "ispconfig_rest execution module is unavailable")


def _normalise(value):
    """Make a value comparable regardless of which side it came from.

    ISPConfig checkboxes are 'y'/'n' strings; this lets a plain bool be
    given in an sls. csv_array fields (e.g. web_php_options) are compared
    as a set of strings, so order in the sls doesn't cause phantom drift.
    """
    if isinstance(value, bool):
        return "y" if value else "n"
    if isinstance(value, (list, tuple)):
        return frozenset(str(v) for v in value)
    if value is None:
        return None
    text = str(value)
    if text.isdigit():
        return int(text)
    return text


def _diff(desired, actual):
    """Return {field: {'old': x, 'new': y}} for fields that differ."""
    changes = {}
    for field, want in desired.items():
        have = actual.get(field) if actual else None
        if _normalise(have) != _normalise(want):
            changes[field] = {"old": have, "new": want}
    return changes


def _put_payload(path, delta, actual):
    """The PUT body for `delta`.

    ISPConfig's configs/<section> PUT backfills every omitted checkbox with 'n'
    (ServerConfigService), so a partial body silently unticks the unmanaged
    ones: send the section's current y/n values along with the change.
    """
    if "/configs/" not in path:
        return delta
    payload = {f: v for f, v in (actual or {}).items() if v in ("y", "n")}
    payload.update(delta)
    return payload


def _create(ret, list_path, fields, secret_fields):
    """POST a not-yet-existing resource, merging in any secret_fields value
    only for the request itself - never into ret['changes']."""
    reported = dict(fields)
    reported.update({f: "(redacted)" for f in (secret_fields or {})})

    if __opts__["test"]:
        ret["result"] = None
        ret["comment"] = "{} would be created".format(list_path)
        ret["changes"] = {f: {"old": None, "new": v} for f, v in reported.items()}
        return ret

    payload = dict(fields)
    for field, file_path in (secret_fields or {}).items():
        try:
            with open(file_path, encoding="utf-8") as handle:
                payload[field] = handle.read().strip()
        except OSError as exc:
            ret["comment"] = "Could not read {} for {}: {}".format(
                file_path, field, exc
            )
            return ret
        if not payload[field]:
            ret["comment"] = "{} is empty".format(file_path)
            return ret

    try:
        __salt__["ispconfig_rest.post"](list_path, payload)
    except CommandExecutionError as exc:
        ret["comment"] = "Failed to create in {}: {}".format(list_path, exc)
        return ret

    ret["result"] = True
    ret["comment"] = "Created in {}".format(list_path)
    ret["changes"] = {f: {"old": None, "new": v} for f, v in reported.items()}
    return ret


def resource_managed(
    name,
    fields,
    path=None,
    fk_lookups=None,
    secret_fields=None,
    create_if_missing=False,
    create_only=None,
    computed_fields=None,
):
    """
    Ensure one ISPConfig REST resource exists and holds the given field
    values - POSTed if the 'id' lookup finds nothing and create_if_missing
    is set, GET/diff/PUT otherwise.

    name: state ID.
    fields: dict of field: desired_value. Fields not listed are untouched;
        also the create payload. A field also named in `fk_lookups`
        supplies that lookup's search value (single source of truth -
        never repeated in the lookup itself, see fk_lookups) and, for
        anything other than the 'id' entry, gets REPLACED with the
        resolved id before anything is sent.
    path: optional resource path, e.g. 'servers/1/configs/web'; may
        contain '{id}', filled from fk_lookups['id'] if given. Only
        needed when the real path has segments beyond "<list_path>/{id}"
        (a nested sub-resource, e.g. configs/web under a server) - when
        it doesn't, omit path entirely and it defaults to
        "<fk_lookups['id']'s list_path>/{id}", since that list_path is
        the same string either way and repeating it as `path` too was
        pure duplication in every simple caller so far. A path with no
        '{id}' and no fk_lookups at all is a fixed singleton resource
        (e.g. 'system/config/sites') - nothing to look up, just
        GET/diff/PUT the literal path; path is required in that case,
        since there is nothing to derive it from.
    fk_lookups: optional {field: [list_path, key, id_field='id']}, two
        distinct roles sharing one shape:
          - key 'id': resolves THIS resource's own '{id}' in `path` (a
            missing match is a clean failure unless create_if_missing).
            Its search value is fields[key] (e.g. id: [sites/ftp-users,
            username] reads fields['username']) - never diffed, never
            part of any request payload, regardless of whether this
            resource's own GET response happens to echo that field back.
            Not because it can't be trusted there, but because diffing
            it is a tautology for every resource, not just some: find()
            only ever returns a match where key already equals value, so
            GET is guaranteed to show that same value back - there is
            nothing left to verify. For a nested sub-resource
            (servers/{id}/configs/web) that tautology-shaped assumption
            actually mattered: that sub-resource's own GET response has
            no server_name field at all (it belongs to the parent
            servers/{id}, not this sub-resource), so briefly diffing it
            anyway reported a permanent, phantom "would be updated:
            server_name".
          - any other field name: resolves a FOREIGN key (e.g.
            client_id) and keeps it enforced on every run, not just
            creation. Its search value is fields[field] itself (e.g.
            fields['parent_domain_id'], authored as the human-meaningful
            domain name), and REPLACES it with the resolved id before
            anything is sent, since the field genuinely is part of this
            resource's own request/response and the API wants the id,
            not the name.
    secret_fields: optional {field: file_path}, read at run time and used
        only in the create payload - never diffed or reported, since a
        password can't be read back from the API.
    create_only: optional list of field names (from `fields` or
        `fk_lookups`) that the API accepts on creation but never reflects
        back on GET - e.g. web-domains' client_id, which the controller
        translates into sys_groupid and never returns. Included in the
        create payload, excluded from the ongoing diff. Without this, a
        field the API can't echo back reads as permanently missing on
        every apply after creation - `old` compares against `None`
        forever, `Result` is reported False forever, and the PUT it
        keeps sending has no effect since the API's update endpoint may
        not even accept the field (checked for client_id: it doesn't).

    computed_fields: optional {field: format_string}, evaluated with
        `.format(**resolved_fields)` after `fields`/`fk_lookups` are
        resolved - for verifying something create_only can't, by deriving
        a field the API DOES return from one that it doesn't. E.g.
        web-domains' client_id is create_only (see above), but the API
        does return system_group, and it is deterministically
        "client{client_id}". So
        `{"system_group": "client{client_id}"}` gets the actual ownership
        check create_only gives up on, without needing client_id itself
        to be readable.
    """
    ret = {"name": name, "changes": {}, "result": False, "comment": ""}

    resolved_fields = dict(fields)
    resolved_path = path
    creating = False
    id_list_path = None
    id_key = None

    for field, fk in (fk_lookups or {}).items():
        fk_list_path, fk_key = fk[0], fk[1]
        fk_id_field = fk[2] if len(fk) > 2 else "id"
        # Both roles read their search value from `fields` - single
        # source of truth, never duplicated into the lookup tuple. The
        # 'id' entry searches by fields[fk_key] (its own natural key,
        # e.g. fields['username']); every other entry searches by
        # fields[field] itself (e.g. fields['parent_domain_id'],
        # authored as the human-meaningful domain name pre-resolution).
        fk_value = resolved_fields.get(fk_key if field == "id" else field)
        try:
            resolved = __salt__["ispconfig_rest.find"](
                fk_list_path, fk_key, fk_value, fk_id_field
            )
        except CommandExecutionError as exc:
            ret["comment"] = str(exc)
            return ret

        if field == "id":
            id_list_path = fk_list_path
            # Excluded from the diff unconditionally below (id_key), not
            # just for nested sub-resources - diffing it is a tautology
            # for any resource: find() only ever returns a match where
            # fk_key already equals fk_value, so GET is guaranteed to
            # show that same value back. It never carries real
            # verification value, and for a nested sub-resource
            # (servers/{id}/configs/web, whose own GET response has no
            # server_name field at all - it belongs to the parent
            # servers/{id}, not this sub-resource) treating it as a
            # normal diffed field produced a permanent phantom diff.
            id_key = fk_key
            effective_path = path or (fk_list_path + "/{id}")
            if resolved is None:
                if not create_if_missing:
                    ret["comment"] = "No object in {} with {}={!r}".format(
                        fk_list_path, fk_key, fk_value
                    )
                    return ret
                creating = True
            else:
                resolved_path = effective_path.format(id=resolved)
            continue

        if resolved is None:
            ret["comment"] = "No object in {} with {}={!r} (needed for {})".format(
                fk_list_path, fk_key, fk_value, field
            )
            return ret
        # Replaces the human-authored search value (e.g. a domain name)
        # with the resolved id - the field is a foreign key, so the id is
        # what the API actually wants sent.
        resolved_fields[field] = resolved

    for field, template in (computed_fields or {}).items():
        resolved_fields[field] = template.format(**resolved_fields)

    if creating:
        return _create(ret, id_list_path, resolved_fields, secret_fields)

    if resolved_path is None:
        ret["comment"] = (
            "path not given and no fk_lookups['id'] to derive it from - "
            "a singleton resource (no 'id' lookup) needs an explicit path"
        )
        return ret

    try:
        actual = __salt__["ispconfig_rest.get"](resolved_path)
    except CommandExecutionError as exc:
        ret["comment"] = str(exc)
        return ret

    diffed_fields = {
        f: v
        for f, v in resolved_fields.items()
        if f not in (create_only or []) and f != id_key
    }
    changes = _diff(diffed_fields, actual)

    if not changes:
        ret["result"] = True
        ret["comment"] = "{} is already correct".format(resolved_path)
        return ret

    if __opts__["test"]:
        ret["result"] = None
        ret["comment"] = "{} would be updated: {}".format(
            resolved_path, ", ".join(sorted(changes))
        )
        ret["changes"] = changes
        return ret

    delta = {field: changes[field]["new"] for field in changes}
    try:
        __salt__["ispconfig_rest.put"](
            resolved_path, _put_payload(resolved_path, delta, actual)
        )
    except CommandExecutionError as exc:
        ret["comment"] = "Failed to update {}: {}".format(resolved_path, exc)
        return ret

    # Read back rather than trust the write - a 200 is not proof the value changed.
    try:
        verify = __salt__["ispconfig_rest.get"](resolved_path)
    except CommandExecutionError as exc:
        ret["comment"] = "Updated {} but could not verify: {}".format(
            resolved_path, exc
        )
        ret["changes"] = changes
        return ret

    remaining = _diff(diffed_fields, verify)
    if remaining:
        ret["comment"] = "{} was written but still differs in: {}".format(
            resolved_path, ", ".join(sorted(remaining))
        )
        ret["changes"] = changes
        return ret

    ret["result"] = True
    ret["comment"] = "{} updated: {}".format(resolved_path, ", ".join(sorted(changes)))
    ret["changes"] = changes
    return ret
