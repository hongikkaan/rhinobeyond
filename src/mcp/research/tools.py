"""Register construction, typology and detail-source guidance tools."""
import json
import re
import unicodedata
from pathlib import Path

from rhinobeyond.query_output import query_output, select_result_records, validate_field_groups
from rhinobeyond.tool_declarations import public_tool


GROUPS = {
    "rules": {"span_range_m", "span_axis", "typical_spacing_m", "depth_rules", "depth_guidance", "elements",
              "construction_notes", "render_material_ids", "construction_detail"},
    "narrative": {"narrative", "urban_role", "precedents", "related_construction_systems"},
    "source": {"source", "bci_ref", "gha_ref", "url", "urls", "license", "access", "formats", "reference"},
    "metadata": {"tags", "structure_types", "notes", "description"},
    "audit": {"created_at", "updated_at"},
}

SYSTEM_FIELDS = {"system_id", "name", "category", "structural_material", "fits_span"}
TYPOLOGY_FIELDS = {"typology_id", "name", "era", "region"}
DETAIL_FIELDS = {"source_id", "title", "scope", "matched_terms", "tags", "formats"}


# Catalogue vocabulary, not a general translation or detail-content search.
KOREAN_TERMS = {
    "목재": ("timber", "wood"), "목구조": ("timber", "wood"),
    "벽": ("wall",), "바닥": ("floor",), "지붕": ("roof",),
    "접합": ("junction", "connection"), "단면": ("section",),
    "단열": ("thermal",), "차음": ("acoustic",), "내화": ("fire",),
    "창": ("window",), "창호": ("window", "door"), "문": ("door",),
    "설비": ("fixture",), "조경": ("landscape",), "제작": ("fabrication",),
    "조립": ("assembly",), "모듈": ("modular",), "가구": ("furniture",),
    "평면": ("plan",), "블록": ("block",), "심볼": ("symbol",),
    "기둥": ("column",), "보": ("beam",), "철골": ("steel",),
    "콘크리트": ("concrete",),
}


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def search_sources(sources: list[dict], query: str) -> dict:
    query_terms = tokens(query)
    if query.strip() and not query_terms:
        return {"status": "error", "error_code": "invalid_query", "query": query,
                "message": "The query contains no searchable words. Use an empty query to list sources.",
                "query_terms": [], "expanded_terms": [], "sources": []}
    expanded = {term for word in query_terms for term in KOREAN_TERMS.get(word, ())} - query_terms
    search_terms = query_terms | expanded
    matches = []
    for source in sources:
        haystack = unicodedata.normalize("NFKC", " ".join(
            [source["title"], *source["tags"], *source["formats"]])).casefold()
        matched = sorted(term for term in search_terms if term in haystack)
        if not search_terms or matched:
            matches.append({**source, "matched_terms": matched})
    matches.sort(key=lambda source: (-len(source["matched_terms"]), source["source_id"]))
    return {"status": "success", "query": query, "query_terms": sorted(query_terms),
            "expanded_terms": sorted(expanded), "sources": matches}


def register(mcp, context):
    """Register local research tools with the selected library inputs."""
    @public_tool(mcp, "research_01-get_construction_guidance")
    @query_output
    def get_construction_guidance(
        query: str = "",
        category: str = "",
        material: str = "",
        structure_type: str = "",
        system_id: str = "",
        span_m: float = 0.0,
        include_reference_data: bool = False, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        systems = context.construction_library.list(
            category=category, query=query, material=material,
            structure_type=structure_type, system_id=system_id)
        payload: dict = {
            "total": len(systems),
            "source": context.construction_library.source,
            "systems": [],
        }
        for system in systems:
            card = dict(system)
            card["construction_detail"] = system["name"]
            if span_m > 0:
                lo, hi = system["span_range_m"]
                if hi > 0:
                    card["fits_span"] = bool(lo <= span_m <= hi)
                    depths = [
                        {"element": rule["element"],
                         "suggested_depth_mm": round(span_m * 1000 / rule["span_ratio"]),
                         "rule": f"span/{rule['span_ratio']}"}
                        for rule in system.get("depth_rules", [])
                        if rule.get("span_ratio")
                    ]
                    if depths:
                        card["depth_guidance"] = depths
            payload["systems"].append(card)
        if include_reference_data:
            payload["reference"] = context.construction_library.reference
        if not systems:
            payload["hint"] = ('No system matched. Loosen the filters, or call with no arguments to list all systems.')
        return json.dumps(select_result_records(
            payload, field_groups, record_keys=("systems",), core_keys=SYSTEM_FIELDS, group_keys=GROUPS,
        ))

    @public_tool(mcp, "research_02-get_typology_narrative")
    @query_output
    def get_typology_narrative(
        query: str = "",
        construction_system: str = "",
        structure_type: str = "",
        limit: int = 5, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        entries = context.history_library.list(query=query,
                                       construction_system=construction_system,
                                       structure_type=structure_type)
        payload = {
            "total": len(entries),
            "entries": entries[:max(1, limit)],
            "source": context.history_library.source,
        }
        return json.dumps(select_result_records(
            payload, field_groups, record_keys=("entries",), core_keys=TYPOLOGY_FIELDS, group_keys=GROUPS,
        ))

    @public_tool(mcp, "research_03-search_details", annotations={'readOnlyHint': True, 'openWorldHint': False})
    @query_output
    def search_detail_sources(query: str = "", field_groups: list[str] | None = None) -> dict:
        validate_field_groups(field_groups, GROUPS)
        data = json.loads((Path(context.DRAFTING_LIBRARY_DIR) / "sources.json").read_text(encoding="utf-8"))
        payload = {"scope": data["scope"], **search_sources(data["sources"], query)}
        return select_result_records(
            payload, field_groups, record_keys=("sources",), core_keys=DETAIL_FIELDS, group_keys=GROUPS,
        )
