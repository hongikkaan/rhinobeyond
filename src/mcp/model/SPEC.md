# 모델 편집

## 재료·구축 레이어 구현

재료 선택과 배정은 `model_04-list_materials` tool과 `model_01-assign_material` tool을 사용한다. 입력과 결과는 [모델링 도구 구현](tools.py), 과업별 구축 상세화 판단은 [구축 지침 구현](../research/tools.py)에 있다.

`model_04-list_materials` tool의 `next_step_guide`는 결과가 0건이어도 현재 MCP가 사용하는 `manifest.json`의 경로와 `materials[]` 등록 방법을 보여준다. 파일이 없으면 그 경로에 `{"materials": []}`을 담은 UTF-8 JSON 파일 생성부터 안내한다. 조회 도구는 폴더나 파일을 만들지 않는다. 재질 목록은 MCP 서버가 시작할 때 읽으므로 저장 후 beyond는 같은 문서에 다시 연결하고 RhinoTerminal에서도 연결을 정상 해제하고 같은 문서에 다시 연결한 뒤 재조회한다.

기본 재질은 처음 배정할 때 재질 레이어의 화면색과 출력색을 해당 재질의 `base_color`로 설정한다. 기본 재질은 선폭과 선종을 지정하지 않는다. 이전 문서에서 `ALMOND::<id>`라는 이름으로 등록한 렌더 재질도 해당 ID를 배정할 때 재사용한다.

`model_01-assign_material` tool places objects on the material layer (default `M::<category>::<material_id>`) and assigns the render material ByLayer. Only newly created layers receive recipe settings. The required `floor` accepts a list of floor labels or a single string and stores the value in the object attributes UserDictionary (`Floor`). Both `[]` and `""` preserve an existing Floor value or create a blank string when the key is missing. For material-only changes, pass `floor=[]` and the required `structural_role="preserve_existing"`. Each object keeps its own role in attributes User Text, including custom roles; a missing role key is initialized to an empty value. The MCP translates this instruction to the native blank role, not a literal role name. Existing lowercase `floor` User Text is preserved.

Assignment sets the specified objects' display color source to ByMaterial, including existing object color overrides. A display-only change is included in `changed_guids`. Plot settings are preserved, so ByDisplay plots follow the new display color. For a block instance the assignment updates the instance attributes. Geometry inside the shared definition retains its own color and material sources, which can affect its appearance.

Rhino can drop a zero-length string entry from the attributes UserDictionary when reopening a saved 3DM. A newly initialized, unassigned `Floor` may therefore be absent after reopening. Readers should handle both representations of an unknown floor. Existing floor names and multi-floor arrays retain their values.

Assignment records `material_id` in object attribute User Text. Omitting `construction_detail` preserves an existing value and leaves a missing key absent. An explicit `""` writes a zero-length value. `construction_system` stores the library `system_id`. Omitting it or passing `""` preserves the prior state. `category` stores the chosen library category and omission preserves the prior state. For `structural_role`, select a construction category or `column`, `beam`, `frame`, or `support`. Research results retain the detailed roles in `elements[].role`.

Read or filter the object attribute User Text with `inspect_02-get_objects` tool. Pass the observed `construction_system` to the `system_id` parameter of `research_01-get_construction_guidance` tool for an exact lookup. Existing `construction_reference` values remain available by their original key.

Material assignment and archive placement share the PBR implementation. Archive recipes with hash-suffixed names reuse exact names. Imports of existing generated assets restore their materials and use the specified placement layer. Catalog reads and plugin startup create no modeling state.

MCP requires Bridge capabilities `modeling_materials=2`, `material_assignment_metadata=5` and `material_layer_assignment=2` before dispatching assignment. A new Rhino process loads a rebuilt Bridge.

`metadata_library.json` documents shared metadata names and storage types. The `object.tectonic` section references `systems[].name`, `systems[].system_id`, and `systems[].category` in the Construction System Library. Component identities, group bindings, Scene context and semantic children live in the document-private registry described by the [Scene and Holon contract](../scene/SPEC.md). Native render materials hold the visual values. The object's construction category and material layer category are independent. Existing unrelated and legacy User Text entries are preserved.

The construction catalog provides preliminary guidance. The object stores the human-readable construction detail and the stable system ID separately. The caller supplies the object's floor value.

## 제한된 평면 면 편집

`model_03-edit_planar_faces` tool는 `face_edit_batch>=2`과 저장된 대상 문서를 확인하고 서로 다른 닫힌 manifold Brep 1..32개의 평면 면을 한 면씩 편집한다. 대상 GUID·면 index·원본 geometry CRC를 검증한 뒤 복제본에서 `Brep.PushPullExtend`를 수행하고 같은 GUID로 교체한다. 속성·그룹과 기존 geometry UserDictionary/UserStrings를 보존하며, 기타 custom geometry UserData는 편집 전에 거절한다.

`stop_on_prepare_error`가 true면 준비 실패 시 교체를 시작하지 않고, false면 실패 항목을 제외한다. 준비와 원본 확인을 마친 복제본을 단일 Undo 구간에서 교체한다. 교체 중 실패하면 중단하며, 단일 Undo는 자동 rollback을 뜻하지 않는다. `executed`는 적용을 확인한 GUID이고, `error.items`는 이유와 함께 미적용·미시도·미확인을 구분한다. 다음 면 편집에는 새 면과 CRC 관찰이 필요하며, 불확실한 수정은 자동으로 재시도하지 않는다.

[공개 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#model)
