# DB·메타데이터 Align

`.3dm` 모델의 실제 객체·메타데이터와 `.almond/scene.sqlite3`(Scene·Holon·Plan) 기록이 어긋났을 때 점검하고 정렬하는 절차다.

1. **현황 대조 범위 확정**
   - `context_04-get_project_info` tool로 프로젝트 등록 파일(`project.files`)과 현재 문서를 확인한다.
   - `policy="metadata"`에서 현재 메타데이터 키(`Floor`, `structural_role`, `category`, `material_id`, `construction_detail`, `construction_system`)와 저장 위치(UserDictionary vs UserText)를 확인한다.
2. **Rhino 객체 메타데이터 점검과 정정**
   - `inspect_02-get_objects` tool(`scope="document"`)로 대상 층·부재 전체를 페이지 끝까지 읽어 누락·오염·불일치를 찾는다.
   - 비-상세 모델링에 구법·상세 메타데이터가 잘못 남아 있거나 층·역할이 어긋나면, 레이어·재질을 건드리지 않고 `model_02-update_metadata` tool로 수정·제거한다.
   - 재질과 레이어를 함께 맞춰야 하는 부재만 `model_04-list_materials` tool로 ID를 확인한 뒤 `model_01-assign_material` tool(역할 유지 시 `structural_role="preserve_existing"`, `floor=[]`)로 적용한다.
3. **Scene·Holon 정합성 동기화**
   - `scene_07-list` tool·`scene_08-list_holons` tool로 등록된 Scene과 Holon을 조회하고, 삭제·교체된 객체 GUID가 남아 있으면 `scene_11-sync_holon` tool과 `scene_14-change_holon_membership` tool로 실제 Rhino 그룹·객체와 맞춘다.
4. **Plan 참조 정합성 확인**
   - `plan_08-list` tool·`plan_05-get` tool로 활성 Plan의 `file_name`, `scene_ids`, `output_refs`를 점검한다. `.3dm` 작업 파일이 `output_refs`에 잘못 들어가 있으면 `file_name`으로 옮기고 `output_refs`에는 실제 제출 산출물(PDF·검토 도면)만 남긴다.
5. **SQLite DB 직접 보정 및 계층 폴더 마이그레이션 규칙**
   - MCP 도구로 해결되지 않는 SQLite 스키마·고아 레코드 보정이 필요하면 **작업 전 DB 파일 백업**을 만들고, 수정 뒤 `PRAGMA integrity_check`와 `PRAGMA foreign_key_check` 통과를 확인한다.
   - 기존 프로젝트의 레거시 산출물 폴더(`.almond/produced/<날짜_이름>/vNN`)와 DB 참조를 계층형 `<plan_id>/Version_NN`으로 일괄 이전·동기화할 때는 `python -m almond_mcp.plan.migrate_plan_folders "<프로젝트 루트>" --dry-run`으로 먼저 확인한 뒤 실행한다(`--drop-revisions` 옵션으로 레거시 `plan_revisions` 테이블도 정리 가능).
6. **저장 및 재검증**
   - Rhino 문서가 바뀌었으면 `script_04-save_document` tool로 저장하고, 같은 조회 범위로 다시 확인해 통과·미확인·제외를 구분해 보고한다.
