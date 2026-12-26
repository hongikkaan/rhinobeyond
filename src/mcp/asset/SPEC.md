# 자산 검색·배치·도면·출처

Rhino 패널 조작은 [패널 사용법](guides/rhino-archive-quickstart.md), 검색·상세·배치·갱신·등록 입출력은 [자산 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#asset), 전체 자산 도구는 [공개 선언집](../../../TOOL-DECLARATIONS-CURRENT.md#asset)을 따른다. 아래는 라이브러리·등록·배치·파생 도면·출처의 계약이다.

`asset/native/`는 등록 자산의 카탈로그와 링크 배치 직전 소스 재확인·배치를 담당한다. Rhino 패널 등록과 대화형 배치 입력은 [Bridge](../../bridge/SPEC.md#공유-자원과-출력)가 소유한다.

## 라이브러리 탐색

Rhino에서는 `Beyond` 또는 `BeyondLibraryBrowser`를 연다. Python만으로 탐색하려면 준비된 환경에서 다음 명령을 실행한다.

```powershell
& ./src/engine/.venv/Scripts/python.exe -B -m rhinobeyond.cli library --open
```

기본 주소는 `http://127.0.0.1:8767/`, 다른 포트는 `--port 8768`로 지정한다. Ctrl+C로 종료한다. Rhino와 인터넷 없이 로컬 파일을 탐색할 수 있다. 파일이 없는 항목은 사용 불가 상태와 원본 링크를 표시한다.

| 자료 | 저장소 위치 |
|---|---|
| 생성 모델·passport·sidecar·preview | `asset/models/GeneratedAssetfiles` |
| Drawing asset | `asset/drawing/DrawingAssetfiles` |
| 파생 투영 도면 | `asset/drawing/Draftingfiles` |
| 도면 표현 규칙 | [`asset/drawing/DrawingRecipes`](../../../asset/drawing/DrawingRecipes/README.md) |

실행 환경의 `RHINO_MCP_*_DIR`이 저장소 경로보다 우선한다. 파일이나 manifest를 변경한 뒤 Rhino 패널은 Reload로 현재 목록을 다시 읽고 Python standalone archive는 재시작한다. 현재 등록 목록 조회에는 설치된 RhinoBeyond Python 환경이 필요하며 MCP 연결은 필요 없다. 검색은 이름·ID·분류·태그·drawing role을 사용하며 즐겨찾기는 브라우저 localStorage에 남는다. HTTP 서버는 loopback에 바인딩하고 Host 검사와 파일 allowlist를 사용한다. 업로드나 임의 파일 탐색 기능은 없다.

- `asset_00-search_list` tool은 빈 검색어로 전체 목록을 조회한다. 정확한 ID는 해당 자산으로 범위를 좁히며, 일반 검색은 ID·이름·분류·태그·도면 역할 등의 메타데이터에서 모든 검색어를 찾는다. 이름·ID의 검색어 일치를 우선하며 동점은 ID 순이다. `category`, `asset_dimension`(`2d`, `3d`, `all`), 최대 폭·깊이·높이(mm) 필터를 함께 쓸 수 있다. 최대 치수를 설정한 축은 확인 가능한 등록 치수만 비교한다.
- 원본 3D가 아직 변환되지 않았거나 2D 도면이 파생된 모델의 `asset_dimension`은 `3d`다. 검색 결과의 각 행은 `name`, `category`, `volume_m3`를 담는다. `next_offset`이 있으면 같은 조건과 해당 offset으로 다음 페이지를 조회한다. `next_step_guide`에 따라 전체 이름을 `asset_01-get` tool에 전달하면 상세 정보를 확인할 수 있다.
- `rhinobeyond://repository/{asset_id}`: 출처·표현·로컬 경로를 포함한 MCP record.
- 단독 서버와 문서 전용 서버는 `rhinobeyond://assets/catalogue`와 여섯 URI 템플릿을 제공한다. 목록의 `record_uri`에서 등록 정보와 로컬 파일을, `rhinobeyond://assets/{asset_id}/sources`에서 원본 출처를, `rhinobeyond://assets/{asset_id}/passport`에서 portable passport와 PNG 미리보기 URI를 읽는다.
- 도면 상세의 `plan_svg_uri`는 생성 라이브러리의 `rhinobeyond://assets/{asset_id}/drawing/{view}/{scale}` 또는 등록 패키지의 `rhinobeyond://drawing/{asset_id}/drawing/{view}/{scale}`를 가리킨다. beyond 연결은 MCP 도구를 제공하며 리소스를 광고하지 않는다.
- `/api/catalogue`, `/api/assets/{asset_id}.json`: HTTP 목록과 개별 record. 공개 provenance·metadata에서 절대 로컬 경로를 제외하며, 명시적 MCP file handle과 native 내부 snapshot allowlist에서만 제공한다. 내보낸 목록은 모델 파일 묶음이 아니다.

## 모델 에셋 준비·등록·배치

Imported와 Generated 모델은 같은 ID 공간에서 조회·등록·배치한다. 공개 `*_drawing_asset*` 이름은 호환을 유지하며 공통 모델/2D 도구를 뜻한다. 다이어그램의 카탈로그와 배치는 [다이어그램 스펙](../diagram/SPEC.md)을 따른다. 기존 Drawing manifest·경로 설정을 canonical 저장소로 사용하고, Generated manifest와 원본·출처는 보존한다. 같은 ID의 등록 3DM이 우선한다. 소속 라이브러리와 관계없이 SKP·GLB 등 아직 전환하지 않은 3D 파일은 `source_only=true`, `model_status=needs_conversion`이며 배치를 막는다. 2D SVG·DXF·DWG·PNG는 유지하고, DWG/DXF가 명시적으로 3D인 경우 모델로 분류한다. 전환은 명시적으로 준비·검토·등록하며 서버 시작이나 조회가 파일을 이전하지 않는다.

모델 도구와 Archive는 같은 manifest 선택 규칙을 사용한다. 같은 ID의 Drawing 파일을 라이브러리에서 확인할 수 없으면 Generated 원본을 표시한다. Diagram과 Drawing에 의도적으로 복제된 2D ID는 각 라이브러리의 파일을 사용한다. Diagram과 Generated는 SQLite의 전역 ID를 공유하므로 양쪽 manifest에 같은 ID가 있으면 인덱싱을 중단한다. SQLite 자산 캐시는 관련 라이브러리를 한 트랜잭션에서 갱신하며 다른 라이브러리 소유 ID를 덮어쓰지 않는다. 유효한 빈 manifest는 하나의 revision이며 누락 manifest는 시작 로그에서 확인할 수 있다.

도면 리소스는 manifest의 뷰·축척·형식에 해당하는 파일의 실제 바이트와 SHA-256을 검사하여 제공한다. Archive의 도면 파일도 등록과 제공 시 선언된 해시 및 패키지 안 경로를 검사한다.

`asset_02-place` tool과 `diagram_03-place` tool은 각 라이브러리에서 파일을 선택한 뒤 같은 Bridge 블록 배치 요청을 사용한다. 모델 자산은 원본 출처·일치 상태·해시를 함께 전달한다. 3D 자산 배치에는 `floor`가 필수이며 `""`도 허용한다. 배치 전에 Bridge의 linked 배치와 인스턴스 층 저장 지원을 확인하고, 배치 인스턴스 속성의 UserDictionary에 `Floor`를 기록한다. 2D 자산과 Diagram 배치는 층 입력 없이 호출한다. 배치 응답의 `requires_reconciliation=true`는 Rhino 문서 상태 확인이 필요함을 뜻한다. 여러 단계로 가져온 작업은 이미 관찰한 객체 GUID와 후속 실패를 함께 반환한다.

`asset_02-place` tool은 성공 시 `status: "executed"`와 배치한 Rhino 객체의 `rhino_guid`를 반환한다. 공유 블록 정의를 갱신한 경우 영향을 받은 기존 인스턴스 수를 확인할 수 있다. PAT 해치 패턴을 요청하면 문서 변경 전에 `asset_requires_hatch_import`를 반환한다. 같은 ID를 `drawing_04-import_hatches` tool에 전달해 가져온다.

공용 배치 실행기는 두 도구에서 `space="ModelSpace"` 또는 `space="PageSpace"`를 요구한다. PageSpace만 Layout MainViewport의 `layout_id`가 필요하며 3D 자산은 ModelSpace 전용이다. 예를 들어 시트의 `(12, 15, 0)`에 2D 도면을 놓으려면 `space="PageSpace"`, 대상 `layout_id`, `x=12`, `y=15`, `z=0`을 전달한다. 삽입점은 지정 공간의 좌표와 문서 단위를 그대로 사용한다. 현재 탭이나 Detail로 대체·변환하지 않는다. 지원하지 않는 Bridge나 잘못된 Layout은 가져오기 전에 거절한다. 성공 응답은 같은 객체 ID의 실제 소속 `space`를 반환하며 PageSpace에만 `layout_id`를 포함한다.

PageSpace에서는 래스터의 mm 또는 벡터 블록 정의의 단위를 Layout 단위로 환산한 뒤 `scale`을 적용한다. 삽입점과 공유 블록 정의는 바꾸지 않는다. 표준 단위를 확인할 수 없으면 임의로 환산하지 않고 배치를 거절한다. 삽입·소속 미확인이고 더 구체적인 사유가 없으면 `asset_placement_unconfirmed`를 반환한다. 재시도 전에 Rhino의 실제 변경을 확인한다.

3DM이 아닌 외부 모델은 Rhino에서 가져와 3DM으로 저장한 후 `asset_04-register` tool로 등록한다. 이미 완료된 자산 준비 작업은 `preparation_job`으로 연결할 수 있다. 등록 시 작업의 최종 3DM 해시·이름·ID를 검토 기록과 대조한다.

`asset_04-register` tool은 완성한 3DM, 이름, 자산 ID, 비어 있지 않은 분류를 받는다. 태그와 설명은 선택 항목이다. 입력 도움말에서 기존 분류를 확인할 수 있다. 대소문자만 다른 분류는 기존 표기를 사용하며, 새 분류는 발행 후 도움말에 나타난다. 같은 ID를 바꾸려면 `replace_existing=true`를 지정한다.

입력 파일을 준비할 때 Python `rhino3dm`으로 포함할 부재를 표시한 3DM을 저장하고 다시 열어 검토할 수 있다. 등록과 갱신은 입력한 3DM의 표시 상태를 보존한다. 작업 사본에서 레이어 재질을 객체에 직접 지정하고 기존 객체 재질을 유지한다. 모델 객체와 블록 구성원을 `ASSETS::3D`로 모은 뒤 등록본을 다시 열어 표시 상태와 블록 소속을 대조한다. 등록에 사용한 작업용 3DM과 열린 Rhino 문서는 그대로 둔다.

등록과 갱신에는 `drawing_asset_extract` 버전 4 이상을 제공하는 Bridge가 필요하다. 이전 버전이 로드돼 있으면 모델 추출이나 발행 전에 중단한다. 검사 대상은 기본 모델 표시, 3DM에 저장된 일반 뷰와 Named View, 객체의 `ViewportId`다. 객체·부모 레이어의 가시성과 공유 블록 정의·개별 배치의 표시 차이를 유지한다. 파일에 남아 있지 않은 뷰 ID는 검사 대상에서 제외한다. 하나의 레이어로 옮기면 뷰별 표시가 충돌하거나 객체 잠금을 풀어야 하는 경우 이유를 반환하고 발행을 중단한다. 치수와 평면 실루엣은 숨긴 형상을 포함한 전체 모델에서 추출한다.

File3dm에서 형상·중첩 변환을 읽어 mm 단위 triangle/bounds를 측정한다. AABB 입력은 받지 않는다. source 파일의 단위·좌표·원점은 바꾸지 않는다. 미지원 형상·불완전 추출·미확인 외부 block 의존성은 발행을 막는다. Top 평면 실루엣만 추출해 실물 크기 mm DXF와 1:50 SVG를 각각 한 개 작성한다. 파일명은 등록 3DM의 기본 이름을 사용한다. 예를 들어 `model.3dm`의 도면은 `model.dxf`, `model.svg`다. `dimensions.json`에는 측정값을 기록한다. 2D는 mesh silhouette이며 내부 visible/hidden edge나 단면을 대체하지 않는다. 준비 job 없이 검토한 외부 3DM도 등록할 수 있으며 이 경로는 이미지 검토를 보증하지 않는다.

준비 단계는 작업 폴더의 `.prepare.lock`을 사용한다. inspect는 새 작업의 실행 중에, normalize와 verify는 기존 작업의 단계를 처리하는 동안 이 잠금을 잡는다. status는 잠금 없이 기록을 읽는다. 등록과 갱신은 같은 라이브러리 루트의 `.register.lock`을 공유한다. 두 잠금은 독립적이다. [공통 파일 잠금 함수](files.py)는 지정한 파일이 이미 잠겨 있으면 즉시 실패하며, 보호 구간을 벗어날 때 예외가 발생한 경우에도 잠금을 해제한다.

발행 시 파일 검증 후 현재 `manifest.json`을 원자적으로 교체한다. 이전 모델·도면 리비전과 최초 발행본을 보존한다. 같은 ID를 교체하거나 갱신하면 기존 배치가 참조하는 3DM 경로에 새 모델이 들어가므로 해당 파일을 편집 중이라면 먼저 저장을 끝낸다.

연결된 3DM의 내용이 바뀌는 경우 원본을 새 리비전의 `held-source.3dm`으로 옮겨 실제 바이트를 대조한 후 준비한 모델을 연결 경로에 놓는다. 이 사이에는 연결 경로가 잠시 비어 있을 수 있다. Windows는 대상 이름이 이미 있으면 실패하는 이름 변경을 사용한다. POSIX는 같은 파일시스템의 하드 링크 지원이 필요하다. 그 사이 다른 편집기가 해당 경로에 저장한 파일을 덮어쓰지 않는다. Windows에서는 발행할 모델이 연결 경로에 놓인 뒤 해당 파일을 읽기만 공유해 연다. 그 바이트를 대조하고 manifest를 교체할 때까지 새 쓰기와 이름 변경을 막는다. POSIX에서는 manifest 교체 직후 연결 경로의 바이트를 다시 대조한다.

발행 후에는 이전 원본을 열고 있던 편집기가 나중에 쓴 내용도 남도록 `held-source.3dm`을 유지한다. 원래 모델로 복구할 때에도 밀려난 파일을 `held-rollback.3dm`에 보존한다. `asset_publication_unconfirmed`가 반환되면 재시도 전에 메시지의 리비전 경로를 확인한다. 프로세스가 교체 중 종료됐다면 연결 경로, 현재 `manifest.json`, 미발행 리비전의 `manifest.pending.json`과 보관된 3DM들을 대조한다. 외부 편집본을 확인하기 전에는 파일을 삭제하거나 덮어쓰지 않는다.

3DM 배치는 Linked block과 Active layer style을 사용한다. 일반 문서 block은 에셋으로 전환하지 않는다. 배치 metadata는 배치 당시 source snapshot이며, 현재 source와 일치하는지는 실제 파일·manifest hash로 확인한다. 등록 3DM을 편집하고 저장한 뒤 `asset_03-refresh` tool을 호출하면 같은 경로에 정리한 3DM을 저장하고 Top 평면 DXF·SVG와 해시를 새 revision으로 발행한다. 기존 2D와 source revision은 보존하며 열린 Rhino 문서 저장·linked instance 갱신은 별도다. source와 manifest가 다르면 새 배치는 `asset_needs_refresh` 오류와 `asset_03-refresh` tool을 실행할 안내를 반환한다.

등록과 갱신은 폭·깊이·높이(mm)를 곱해 10억으로 나눈 외접 상자의 체적을 `volume_m3`에 기록한다. 조회는 저장값을 그대로 반환하며 값이 없는 자산은 `null`이다. 두 도구는 성공 시 `status: "executed"`, `model_path`, `package_dir`를 반환한다. 현재 MCP index를 갱신하며 다른 실행 중 MCP는 재연결해 읽는다. 발행 후 index 갱신 실패가 반환되면 재연결한다.

`asset_01-get` tool은 정확한 ID 또는 목록에 표시된 전체 이름을 받는다. 동명이면 후보 ID를 반환한다. 기록된 치수·도면 역할·설명·태그는 기본 상세 응답에 포함한다. `2d_ready`는 SVG와 DXF, `3d_ready`는 3DM 파일 보유 여부다. 배치하기 전에 갱신이나 변환이 필요한 경우 `next_step_guide`를 따른다. 파일 hash 검증 결과는 size/mtime/ctime이 같은 동안 최대 5초 재사용한다.

## 생성 파일 복구

`rhinobeyond fetch-assets`는 누락되거나 해시가 다른 생성 GLB와 `.almond.json`을 체크아웃 또는 설치 wheel에서 복구한다. 해당 파일을 교체하기 전에 대상 manifest와 번들의 SHA-256을 대조한다. 한 자산의 두 파일을 함께 복구하다가 교체에 실패하면 기존 파일을 복원한다. 같은 경로가 번들이며 그 파일이 손상됐다면 오류를 보고한다.

기본 경로는 체크아웃의 생성 라이브러리 또는 wheel 버전에 해당하는 사용자 데이터 폴더다. 기존 manifest를 사용하는 사용자 경로는 `RHINO_MCP_GENERATED_ASSET_DIR`로 지정한다. 상태만 확인하려면 `--report-only` 또는 기존 `--no-download`를 쓴다. Drawing·Diagram의 커뮤니티 모델은 기존 원본 페이지와 저장 경로를 안내한다. `--open`은 누락된 커뮤니티 모델의 원본 페이지만 연다.

## 기존 GLB·Scene 배치 장부

별도 Generated/Meshy 도구는 종료됐고 공통 모델/2D 조회가 legacy source를 함께 보여준다. 기존 생성 manifest·resource reader·하중 소비자와 GLB 파생 package는 출처·이력 호환을 유지한다. Diagram 자산은 계속 제공한다.

새 교환에는 `asset.extras.rhinobeyond.passport`, `.rhinobeyond.json`과 `RHINOBEYOND::` 재질 이름을 쓴다. 원본 패키지는 바이트와 해시를 유지한다. 기존 GLB의 passport는 `asset.extras.almond.passport`, `.almond.json` sidecar와 manifest에 있다. 실제 치수·polygon count와 목표값·편차, anchor·footprint·clearance, 재료·생성 기록·미확인 사항을 구분한다. importer가 extras를 잃을 수 있으므로 sidecar와 checksum을 보존한다.

기존 생성 GLB는 mm·Y-up이다. 일반 glTF의 metre 관례와 구분하며 뷰어의 0.001 표시 배율은 다운로드 형상을 바꾸지 않는다. 생성 자산 내부 helper는 GLB와 sidecar 계약을 함께 읽어 재료·metadata와 배치를 복원한다.

Room·scene instance 배치 장부 API와 AABB 충돌 도구는 제거했다. 기존 장부 데이터는 보존하며 일반 Rhino 객체·block 배치와 의미 등록은 계속 사용할 수 있다.

일반 Rhino 객체의 Scene·Component 등록에는 asset instance가 필요 없다. 자산 하중의 기존 소비 경로는 [구조 해석](../analysis/validation/SPEC.md#해석-대상과-자산-하중)에 둔다.

## Layout·Sheet 호환

Sheet DB CRUD/sync와 native 등록 경로는 종료됐다. 기존 Sheet 자료와 Rhino Layout은 보존하며 옛 Sheet 참조는 Component 등록 해제를 막지 않는다. Drawing 자산은 라이브러리 manifest·파일에 등록하고 프로젝트 DB에 복제하지 않는다. 뷰 목록은 `inspect_03-get_document_context` tool, Named View·Layout 용지는 `capture_04-defined_view` tool, 현재 모델 화면은 `capture_03-current_view` tool로 조회·캡처한다.

## 자산 투영 도면

`asset_00-search_list` tool에 상세 조회에서 확인한 `asset_id`를 전달하면 저장된 도면 패키지의 경로, manifest와 SVG 리소스 주소를 반환한다. `asset_id`로 조회할 때는 일반 검색 조건을 생략한다. 등록·갱신은 내부 `drafting.create_package`와 `drafting.audit_package`로 도면을 만들고 출력 해시와 원본을 검증한다. SVG 리소스는 읽을 때 파일 무결성을 다시 확인한다.

### 내부 GLB 투영

custom 입력의 단위·방향은 추측하지 않는다. 지원 입력은 embedded float position과 triangle index를 가진 정적·비압축 GLB이며 한도는 100 MB, 250,000 triangles다. animation·skinning·morph·외부 buffer·필수 extension·sparse/normalized accessor는 명시적으로 거절한다.

생성 결과는 새 디렉터리에 기록하며 이전 도면을 덮어쓰지 않는다. 기존 번들의 내부 생성 경로는 1:50·1:100 SVG, 실물 크기 mm DXF와 용지에 들어가는 A3 가로 SVG 시트를 만든다. 용지에 맞지 않는 뷰는 경고한다. 기존 도면은 패키지에 저장된 뷰·축척으로 계속 조회한다. A3 시트의 50 mm 보정선은 실제 크기 인쇄로 확인한다. 화면에 맞춘 preview는 인쇄 축척이 아니다.

Y-up 입력은 `(X,-Z,Y)`로 Z-up에 변환하고 front는 +Y 방향, right는 -X 방향으로 본다. 이는 좌표 규칙이며 물체의 실제 정면을 인식한 결과가 아니다. 입력 translation과 원점은 유지한다.

투영 triangle의 합집합에서 외곽을 얻고 0.01 mm precision grid를 사용한다. 30,000 triangles를 넘으면 긴 변 2,044 pixels의 raster contour 경로를 사용한다. 이 경로에서는 작은 구멍·세부가 사라질 수 있다. 단순화 공차는 종이에서 0.05 mm, 모델에서 최대 5 mm이며 각 view가 방법과 한계를 기록한다. 총 오차가 독립적으로 검증됐다고 해석하지 않는다.

결과는 배치·표현용 silhouette다. 내부 visible/hidden edge, 단면, hatch, 벽체 층, 체결부나 성능을 추론하지 않는다. 실제 Rhino 도면 영역·축척·Layout은 기존 Rhino 문서에서 별도로 편집한다.

## 출처와 파생 관계

기존 source resource의 내부 `get_asset_sources(asset_id)` reader는 기록된 생성 근거와 빈틈을 반환한다. `research_03-search_details` tool는 dataholz·Lignumdata·ARCAT·CADdetails·WikiHouse·LibreCAD 같은 참조 목록을 검색하며 도면 파일을 내려받지는 않는다. 이후 찾은 자료를 기존 모델의 생성 입력이라고 소급 기록하지 않는다.

새 입력·참조에는 제목, 저자/설계자, 발행자, canonical URL, 항목·page·figure, 접근일, revision, 사용 관계와 영향을 받은 asset ID를 기록한다. 보유한 파일은 checksum을 남긴다. `source_references`가 요구하는 terms URL 등 기존 schema 필드는 유지한다. 자료가 없으면 `unknown`·`not_supplied`로 남기며 추측하지 않는다.

생성 기록에는 실제 제출 prompt·settings, provider/model version, task ID, timestamp, 제공된 seed, input/output hash를 보관한다. token·cookie·만료 URL은 넣지 않는다. normalization·회전·축척·retopology는 parent/output hash를 가진 파생 단계다. 단순 brief나 task ID를 실제 API 요청·원본 이미지의 증거로 취급하지 않는다.

`source-register.json`은 `provenance.json`·catalogue·manifest·passport에서 만든 색인이다. 직접 고치지 말고 원본을 수정한 뒤 재생성한다.

```powershell
& ./src/engine/.venv/Scripts/python.exe -B src/mcp/asset/generation/document_generation_sources.py
& ./src/engine/.venv/Scripts/python.exe -B src/mcp/asset/generation/document_generation_sources.py --check
```

라이브러리 `manifest.json`은 등록 자산과 도면 패키지 경로를 연결한다. 등록과 갱신은 같은 `manifest.json`을 원자적으로 교체한다. 패키지의 `drawing.json`은 뷰·축척별 파일, 원본 파일·형상 해시, 파생 파일 해시를 기록한다. 현재 도면 상태를 확인할 때 3DM은 원본 파일 해시를 비교하므로 메타데이터만 바뀌어도 `stale`이 된다. 내부 GLB 투영은 삼각형 형상 해시를 비교한다. SVG는 출처·축척·방법을 포함하며, DXF와 교환할 때는 인접 JSON도 보존한다.

유료 생성 도구 `run_meshy_batch.py`는 POST 전에 intent를 기록하고 완료가 불확실한 제출을 자동 재시도하지 않는다. 이미지 검토 후 mesh 단계로 넘어간다. `prepare_organic_meshes.py`는 원본에서 파생 형상을 만들고 `import_organic_batch.py`가 생성 근거·catalogue·passport를 연결한다.
