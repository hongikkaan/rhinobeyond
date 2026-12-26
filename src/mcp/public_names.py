"""Operation names compiled from feature and connection registrations."""
from rhinobeyond.output_contracts import packaged_declarations


PUBLIC_TOOL_NAMES = packaged_declarations()["operations"]
INTERNAL_TOOL_NAMES = {public: internal for internal, public in PUBLIC_TOOL_NAMES.items()}


def internal_tool_name(name: str) -> str:
    """Resolve an execution-policy key, never register a compatibility alias."""
    return INTERNAL_TOOL_NAMES.get(name, name)


def public_tool_name(name: str) -> str:
    return PUBLIC_TOOL_NAMES.get(name, name)
