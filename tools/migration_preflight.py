"""Offline inventory comparison only; never changes an Odoo database."""


def preflight(snapshot, mapping):
    """Validate explicit names and return a plan requiring an offline backup.

    Inventory values are supplied by the operator; this function does not
    connect to or modify a database. A successful plan is not a migration.
    """
    required = ("module", "field", "parameter", "external_id")
    if set(mapping) != set(required):
        raise ValueError("all four explicit mappings are required")
    for kind in required:
        pair = mapping[kind]
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) and v for v in pair) or pair[0] == pair[1]:
            raise ValueError("invalid mapping")
        entries = snapshot.get(kind, {})
        if pair[0] not in entries:
            raise ValueError("legacy item missing")
        if pair[1] in entries:
            raise ValueError("destination collision or already migrated")
    if not snapshot.get("backup_verified"):
        raise ValueError("verified offline backup required")
    cron = snapshot.get("cron", {})
    if not isinstance(cron.get("active"), bool) or not isinstance(cron.get("interval_number"), int) or isinstance(cron.get("interval_number"), bool) or cron["interval_number"] <= 0 or cron.get("interval_type") not in ("minutes", "hours", "days", "weeks", "months"):
        raise ValueError("invalid cron inventory")
    if not isinstance(snapshot.get("record_count"), int) or snapshot["record_count"] < 0:
        raise ValueError("invalid record count")
    return {"operations": [(kind, *mapping[kind]) for kind in required],
            "record_count": snapshot["record_count"], "cron": dict(cron),
            "rollback": "restore verified offline database and addon backup"}
