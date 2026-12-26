# DB·메타데이터 및 문서 정렬 (Align)

작업 회차 진행 중 산출물·발상을 기록하는 상시 **`plan_12-update` tool**과, ① **`.3dm`↔`.rhinobeyond/scene.sqlite3` DB·메타데이터 정렬**, ② **설계 발전·확정 후 공식 프로젝트 문서(프로그램표·면적표·Knowledge Base·Plan 기록) 동기화**는 목적과 시점이 다르므로 구분해 수행한다.

---

## 1. DB · 메타데이터 Align (`.3dm` ↔ `.rhinobeyond/scene.sqlite3`)

`.3dm` 모델의 실제 객체·메타데이터와 `.rhinobeyond/scene.sqlite3`(Scene·Holon·Plan) 기록이 어긋났을 때 점검·정렬한다.

1. **현황 대조 범위 확정**
   - `context_04-get_project_info` tool로 등록 파일(`project.files`)과 현재 문서를 확인한다.
   - `context_01-get_policy` tool `policy="metadata"`에서 메타데이터 키(`Floor`, `structural_role`, `category`, `material_id`, `construction_detail`, `construction_system`), 저장 위치(`UserDictionary` vs `UserText`), `layer_and_material_rules`를 확인한다.
2. **Rhino 객체 메타데이터 점검·정정**
   - `inspect_02-get_objects` tool(`scope="document"`)로 대상 층·부재 전체를 마지막 페이지까지 읽어 누락·오염·불일치를 찾는다.
   - 비-상세 모델링에 구법·상세 메타데이터가 잘못 남아 있거나 층·역할이 어긋나면 레이어·재질을 건드리지 않고 `model_02-update_metadata` tool로 수정·제거한다.
   - 재질과 레이어(`M::<category>::<material_id>`)를 함께 맞춰야 하는 부재만 `model_04-list_materials` tool로 ID를 확인한 뒤 `model_01-assign_material` tool(역할 유지 시 `structural_role="preserve_existing"`, `floor=[]`)로 적용한다.
3. **Scene · Holon 정합성 동기화**
   - `scene_07-list`·`scene_08-list_holons` tool로 등록된 Scene·Holon을 조회하고, 삭제·교체된 객체 GUID가 남아 있으면 `scene_11-sync_holon`·`scene_14-change_holon_membership` tool로 실제 Rhino 그룹·객체와 맞춘다.
4. **Plan 참조 정합성 확인**
   - `plan_08-list`·`plan_05-get` tool로 활성 Plan의 `file_name`, `scene_ids`, `output_refs`를 점검한다. `.3dm` 작업 파일이 `output_refs`에 잘못 들어가 있으면 `file_name`으로 옮기고 `output_refs`에는 실제 제출 산출물(PDF·검토 도면)만 남긴다.
5. **SQLite 직접 보정 & 레거시 폴더 마이그레이션**
   - MCP 도구로 해결되지 않는 SQLite 스키마·고아 레코드 보정이 필요하면 **작업 전 DB 파일 백업**을 만들고, 수정 뒤 `PRAGMA integrity_check`와 `PRAGMA foreign_key_check` 통과를 확인한다(런타임 자동 마이그레이션 코드를 추가하지 않음).
   - 레거시 산출물 폴더(`.rhinobeyond/produced/<날짜_이름>/vNN`)와 DB 참조를 계층형 `<file_id>/<plan_id>/<NN>`(`01`, `02`, …)으로 일괄 이전·동기화할 때는 `python -m rhinobeyond.plan.migrate_plan_folders "<프로젝트 루트>" --dry-run` 확인 후 실행한다(`--drop-revisions`로 레거시 `plan_revisions` 테이블 정리 가능).
6. **저장 및 재검증**
   - Rhino 문서가 바뀌었으면 `script_04-save_document` tool로 저장하고, 같은 조회 범위로 재확인해 통과·미확인·제외를 구분해 보고한다.

---

## 2. 설계 후 공식 문서 Align (회차 `plan_12-update`와 구분)

설계안이 발전·확정된 뒤 프로젝트 공식 문서(프로그램표·면적표·Knowledge Base·설계 설명 문서·Plan 기록)가 최신 모델·도면과 어긋나지 않게 맞출 때 수행한다. *(단순 회차 제출 시 `takeaways`/`design_rationale`/`output_refs`만 기록할 때는 이 절차 대신 `plan_12-update` tool만 쓴다.)*

1. **단일 기준본 확정 (Single Source of Truth)**: 최신 저장된 `.3dm` 모델, 현행 유효 Layout PDF, 해당 Plan 버전의 `grounding`·`takeaways`·`design_rationale`·`output_refs`를 기준 소스로 삼아, 이전 회차의 폐기된 대안이나 대체(superseded) 수치가 공식 문서에 남아 있지 않은지 대조한다.
2. **정량·정성 변경 항목 추출**: 모델·도면에서 실제로 바뀐 항목(실 구성, 면적·유효폭·레벨, 동선·출입구·계단·앉음단, 재료·구법, 핵심 결정 이유)을 실측값으로 정리한다. 직접 확인하지 않은 수치는 추정으로 채우지 않고 미확인으로 표기한다.
3. **공식 프로젝트 문서 & Plan 기록 반영**: 프로그램표·면적표·Knowledge Base 문서의 구버전 서술을 최신 설계 기준으로 갱신하고, 다른 층·영역으로 파급되는 조건을 함께 기록한다. Plan 기록은 회차 중 `plan_12-update` tool, 버전 마감/완료 시 `plan_03-set_working` tool(`mode="next_version"` 또는 `mode="complete"`)로 반영한다.
4. **잔여 불일치 보고**: 문서화 중 발견된 모델·도면 간 불일치나 익환의 결정이 남은 미결 사항은 임의로 메우지 말고 별도 항목으로 보고한다.
