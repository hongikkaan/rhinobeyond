# 설계 조사

[공개 선언](../../../TOOL-DECLARATIONS-CURRENT.md#research)은 구법, 유형 서사와 상세 출처 도구의 입출력을 정의한다. 세 도구는 단독 MCP에서도 라이브러리를 읽는다.

## The problem it solves

Karamba validation (see [Karamba workflow](../analysis/validation/SPEC.md)) tells you whether a set of members *solves* — deflection, utilization, reactions. It cannot tell you whether the members correspond to anything a builder would recognize: a 15 m sawn-lumber joist can pass FEA if you make it deep enough, but it is not a thing that exists. The construction library closes that gap with curated knowledge of how structural systems are actually formed: which material, which element roles, what spans and spacings are real, and what member depth a given span implies.

## Source and honesty

Parameters are distilled and paraphrased from **Francis D.K. Ching, *Building Construction Illustrated*, 4th ed. (Wiley, 2014)** — each system entry carries `bci_ref` section numbers. They are the book's preliminary-sizing rules of thumb (e.g. steel beam depth ≈ span/20, wood joist depth ≈ span/16, open-web joist span ≤ 24 × depth), intended for design plausibility, **not** a substitute for engineering analysis or the governing code. The manifest states this in its `source` field and every `construction_check` repeats it.

## The library

`src/mcp/profiles/construction_system/manifest.json` — 23 systems across four categories:

| Category | Systems |
| --- | --- |
| floor | wood joist, wood I-joist/trussed joist, plank-and-beam, steel wide-flange, open-web steel joist, light-gauge steel joist, one-way slab, one-way joist (pan) slab, flat plate/flat slab, waffle slab, precast hollow-core, precast tees |
| wall | wood platform framing, cast-in-place bearing wall, concrete column grid, reinforced CMU, steel column frame |
| roof | steel rigid frame, steel trusses, space frame, wood rafters, wood trusses |
| foundation | concrete shallow foundation (spread footings / walls / slab on grade) |

Each system entry:

- `structural_material` — `analysis_02-validate_structure` tool's material vocabulary (`Steel`, `Concrete`, `Wood`; `S355` is normalized to Steel).
- `structure_types` — which `analysis_02-validate_structure` tool templates the system maps to.
- `render_material_ids` — Materialfiles PBR ids, so the declared construction material is *visible in Rhino* and survives GLB/Datasmith export.
- `span_range_m` — real span range (for `category: wall`, `span_axis` is `"vertical"` and the range is unsupported height).
- `depth_rules` — `depth ≈ span / span_ratio` rules per element.
- `typical_spacing_m`, `elements` (role + guidance), `construction_notes`, `bci_ref`, `tags`.

The manifest also ships `reference` tables: occupancy live loads (kPa) and material densities (kg/m³) from BCI appendix A.06–A.07, for choosing `load_kn` inputs honestly.

Every parameter is itemized with its exact BCI section title and page in the generated **[construction spec register](../profiles/construction_system/SPEC.md)** ([generator](build_spec_register.py)).

## The workflow

```
research_01-get_construction_guidance tool(material="Wood", structure_type="beam", span_m=4.5, field_groups=["rules"])
        │  pick a system; size members from depth/spacing rules
        ▼
script_02-run_rhino tool          — generate members at real sections/spacings
        ▼
model_01-assign_material tool(guids, "wood-oak",
                floor=["2F", "3F"], structural_role="beam", category="floor",
                construction_system="wood-joist-floor")
        │  applies material and the supported metadata described below
        ▼
analysis_02-validate_structure tool(guids, "beam", load_kn, "Wood")
        │  Karamba pathway as before, PLUS construction_check appended:
        │  which curated systems cover this structure_type/material,
        │  fits_span per system, suggested depths, and a warning when the
        │  span is outside every curated system's range
```

`construction_check.warnings` are also merged into the response's top-level `warnings`, so an implausible-as-drawn structure is flagged even when the solver passes it.

## Egress checking

`analysis_05-check_egress` tool turns the manifest's egress rules into one verdict pass: occupant load from plate area and occupancy, required exit count (tiers + the multi-story minimum of two), exit separation against the plate diagonal, total and per-exit egress widths, and optional measured travel distances and dead-end lengths. Each check names its requirement, the provided value, and its basis, so a failing layout says what to fix (add an exit, move a core, widen a stair). IBC-typical numeric factors are labeled as such and the response repeats the verify-governing-code note.

## 재료·구축 레이어 구현

재료 레이어와 객체 메타데이터 배정은 [모델 편집](../model/SPEC.md)을 따른다. 저장된 `construction_system`을 `research_01-get_construction_guidance` tool의 `system_id`로 전달하면 해당 시스템의 지침을 조회한다.

## Companion narration

`asset/history/Historyfiles/manifest.json` + `research_02-get_typology_narrative` tool provide historical narratives, precedents and urban roles from Ching/Jarzombek/Prakash, *A Global History of Architecture*, linked to construction-system IDs and page references (`gha_ref`). They contain no project-specific dimensions, loads or structural capacity. Page-indexed TOCs remain in [reference/](../profiles/construction_system/references) for deeper reading.


## Construction detail source discovery

`research_03-search_details` tool은 [상세 출처 목록](../../../asset/drawing/Draftingfiles/sources.json)에서 질의어에 맞는 항목을 찾는다. 결과에는 출처 제목과 일치 근거, 요청한 상세 필드가 담긴다. 전체 라이브러리의 `scope`는 필드 선택과 함께 제공한다.
