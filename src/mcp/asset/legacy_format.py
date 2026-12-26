"""Read the distributed pack without changing its bytes or its attribution."""
from pathlib import Path

MATERIAL_PREFIX = "ALMOND::"
EXTRAS_KEY = "almond"
CONTRACT_SUFFIX = ".almond.json"


def check_output(directory: Path, asset_id: str) -> None:
    if (directory / (asset_id + CONTRACT_SUFFIX)).exists():
        raise ValueError("Original pack is read only. Choose a separate output directory.")


def read_identity(extras: dict) -> dict:
    current = extras.get("rhinobeyond", {})
    original = extras.get(EXTRAS_KEY, {})
    if not isinstance(current, dict) or not isinstance(original, dict):
        raise ValueError("Invalid glTF identity")
    if any(current[key] != original[key] for key in current.keys() & original.keys()):
        raise ValueError("Conflicting glTF identities")
    return {**original, **current}


def output_identity(extras: dict) -> dict:
    identity = read_identity(extras)
    extras.pop(EXTRAS_KEY, None)
    extras["rhinobeyond"] = identity
    return identity
