"""Read pre-rename evidence without granting authority to run a command."""

from pathlib import Path


def retained_schema(record, name):
    """Only named receipt readers opt in. Live dispatch and binding stay strict."""
    return record.get("schema") in ("rhinobeyond-" + name, "almond-" + name)


def session_environment(environment):
    """Do not pass the parent's session credentials to an independent process."""
    return {key: value for key, value in environment.items()
            if not (key.upper().startswith(("RHINOBEYOND_", "ALMOND_", "ALMONDRHINO_"))
                    and key.upper().endswith(("_SESSION_TOKEN", "_SESSION_FOLDER", "_CATALOG_ID",
                                              "_ISOLATED_RUN", "_V2_RUN", "_V3_SESSION")))}


def recovery_locations(binding, locations):
    """Validate the recorded paths before mapping an already moved storage tree."""
    from storage_cleanup import plain_descendant

    root = Path(locations["storage"])
    fields = ("storage", "temp", "session_dir", "ready_path", "call_root")
    legacy = root.with_name(".almond")
    origin = root
    if binding["schema"] == "almond-project" and Path(binding["storage"]) == legacy:
        origin = legacy
    for field in fields:
        expected = origin / Path(locations[field]).relative_to(root)
        if Path(binding.get(field, "")) != expected:
            raise ValueError("Retained execution binding has an invalid " + field + ".")

    if origin == legacy:
        plain_descendant(legacy, root.parent)
        if legacy.exists():
            if root.exists():
                raise ValueError("Conflicting project roots. Resolve the migration before recovery.")
            locations = dict(locations)
            for field in (*fields, "state_db"):
                locations[field] = str(legacy / Path(locations[field]).relative_to(root))
    for field in fields:
        plain_descendant(Path(locations[field]), root.parent)
    return locations
