# Rhino native 계약

이 모듈은 Rhino 플러그인, 공용 Engine과 배포 빌드를 소유한다.
[루트 작업 지침](../../AGENTS.md)과 [공통 경계](../../SPEC.md)를 함께 따른다.

## 구성과 빌드

| 위치 | 책임 |
|---|---|
| `RhinoBeyondBridge/` | native 요청 전달, C# 실행·Undo와 plugin entry |
| `Engine/` | 별도 `RhinoBeyond.Engine.dll`; 연결 identity·공유 lease·native 완료 |
| `../runtime/RhinoTerminal/` | 터미널·MCP 실행기 연결. 별도 plugin entry 없이 Bridge에 컴파일 |
| [`../mcp/analysis/native/`](../mcp/analysis/native/) | 구조해석 작업·결과 표시 UI; Bridge에 컴파일 |
| `Asset_Panel/` | 라이브러리 패널·대화형 Rhino 배치·archive 전송과 공용 웹 원본; Bridge에 컴파일 |
| `tools/` | 빌드·패키징·설치·실행 파일 검증 도구 |
| `RhinoBeyond/` | 문서 연결용 RHP와 빌드. 외부 host/worker는 [beyond](../runtime/beyond/SPEC.md) 소유 |

Bridge의 유일한 plugin entry가 패널 등록과 Terminal 종료를 담당한다. Engine과 RhinoBeyond는 별도 assembly다. Engine은 호스트 프로젝트를 참조하지 않는다. Bridge는 MCP 기능 폴더가 소유한 `native/`의 C# 도구 구현, `src/mcp/rhino`의 공용 C# 소스와 재료 정책을 빌드 입력으로 사용한다. [GeometryJson.Point](../mcp/rhino/GeometryJson.cs)는 점의 세 좌표를 그대로 배열에 넣는다. 문서 관측에서 유한하지 않은 좌표를 `null`로 표시하는 처리는 `DocumentObservation`에 둔다.

## 실행·관찰

Bridge 로드는 패널과 기존 native handler/helper만 준비한다. 구형 5000번 포트 listener와 수동 연결 명령은 제거했으며 별칭을 등록하지 않는다.
모델 작업용 transport는 문서·token에 바인딩된 Engine 세션에서만 시작한다. Engine은 고정 plugin GUID에서 `IBridgeProvider`를 찾아 `IBridgeRequestHandler`를 사용한다. private 필드명·정확한 배포 버전 문자열을 실행 계약으로 사용하지 않는다. `BridgeDispatchContext`가 인증한 문서·모델 경로·세션·작업·요청 identity를 전달하며 Bridge는 처리 전후 문서를 확인하고 같은 문서를 기능 구현에 전달한다. 기존 JSON opcode와 payload는 유지한다.

Engine의 BoundBridge는 수신 중인 연결까지 포함한 pending과 승인된 요청 수를 구별한다. NativeRequestState는 한 연결 세대 안에서 승인한 요청 ID를 다시 받지 않는다. 같은 작업에서 서로 다른 요청은 가능하지만 동시에 UI 실행에 진입하지 않는다. UI 예약 결과가 불명확하면 정지 상태에서 실제 콜백 종료를 기다린다. 응답 전송 실패는 작업 재실행의 근거가 아니다. DocumentDispatch는 검증한 문서 참조를 그대로 전달하고 실행 후 다시 검사한다. 전송 완료와 내부 도구의 성공 여부는 별개다.

문서 identity, UI thread, 요청·완료 envelope, 공유 저장소 lease와 Undo/Redo 계약을 보존한다. 고정 관찰은 geometry·layer·selection·camera·Undo를 바꾸지 않는다.
고정 조회와 화면 동작은 [Inspect](../mcp/inspect/SPEC.md)와 [Capture](../mcp/capture/SPEC.md)에 정의한다.

`NativeBinding`이 두 호스트의 공통 binding 구성·소유자 확인 발행·무효화·문서 identity·native drain 이후 worker gate를 잡은 locator/lease 해제를 소유한다. Terminal의 PTY와 RhinoBeyond의 discovery·worker·slot 수명은 각 호스트가 소유한다. 다른 token의 ready/locator 기록은 덮어쓰거나 삭제하지 않는다.

RhinoBeyond의 RhinoHost는 문서 이벤트와 발견 정보를 소유한다. 연결마다 새 HostSession이 worker, 슬롯, 저장소 잠금과 지연 해제 안내를 관리한다. 이전 worker의 종료 콜백은 현재 연결과 worker가 모두 같은 경우에만 처리한다. worker 생존, native 실행 미종료, 다른 소유자 기록이나 worker 잠금 때문에 해제하지 못하면 기존 소유권을 유지한다. 종료 요청 자체는 해제 완료 증거가 아니다.

Terminal과 RhinoBeyond는 모델 경로를 표시하고 비교할 때 Engine의 `SessionFiles.Canonical`과 `SessionFiles.Same`을 사용한다. 각 호스트는 연결할 문서의 저장 상태와 문서 식별번호를 확인한다.
두 호스트는 공용 `RuntimeEnvironment`로 고정 RHP 출력 위치에서 `src/runtime`에 해당하는 실제 경로를 계산해 사용한다. 개발 워크트리로 일상 Rhino 등록을 변경하지 않는다.

Terminal의 shell·RhinoBeyondHost 수명은 패널과 독립적이다. Rhino 시작이나 패널 복원은 실행을 시작하지 않는다. `RhinoTerminal`의 `On`/`Off`는 표시 상태와 무관하게 실행을 제어하고 `PanelToggle`은 표시만 바꾼다. 패널 없는 실행도 출력 소비와 문서 확인을 유지하며, 최근 128 Ki 문자 출력을 보관해 새 패널에 재생한다.
패널 오른쪽 위 `codex`, `codex resume`, `agy`, `agy --continue` 버튼은 기존 터미널 입력 경로로 명령과 Enter를 보낸다.
시작, 대화 재개와 종료는 [문서 전용 Codex 실행](../runtime/CONNECTION-SPEC.md#문서-전용-codex-실행)을 따른다. RhinoBeyond의 무효화 기록과 해제 재시도는 [beyond 연결 계약](../runtime/beyond/SPEC.md#의존연결-계약)에 둔다.

## 문서 변경과 비동기 결과

`NativeUndoRecord`는 ScriptExecutor의 기존 Undo 소유권·빈 record purge·복구 후 Redo 정리를 공유한다. 도면 스타일과 GH 형상 출력은 변경 전에 전용 record를 확보한다. 모든 GH 출력 포트 존재를 베이크 전에 확인한다. 응답의 `mutation_state`는 `none`, `completed`, `rolled_back`, `unknown`이며 `requires_reconciliation`이 참이면 자동 재시도 대신 실제 문서와 반환된 GUID를 확인한다. Rhino 명령이 소유한 배치 Undo는 기존 command 경로에 남긴다.

패널의 대기 중 작업은 요청 문서를 다시 확인한다. 비동기 해석 결과 적용과 결과 객체 선택은 현재 문서 serial·경로·단위·허용오차·객체 형상/속성 fingerprint가 원 요청과 같아야 한다. overlay는 그 문서에서만 그려지며 다른 문서의 기존 결과를 재사용하지 않는다. 해제된 패널의 비동기 응답은 적용하지 않는다.

DashboardCoordinator가 활성 문서 변경과 저장·닫기 이벤트를 한 번씩 처리해 패널에 같은 선택을 전달한다. 기존 DB만 조회하며 일반 재표시에서는 웹 화면의 수동 선택과 필터를 유지한다. 문서 교체와 명시적 재선택에서는 이전 화면을 숨기고 WebView를 교체한다. 현재 선택의 화면에서 같은 경로와 파일 쿼리로 완료된 탐색만 표시한다. 인증 조각은 웹 앱이 이미 제거했을 수 있다. 화면 로드 자체는 DB 인증 성공을 뜻하지 않는다. 마지막 패널이 닫히면 Dashboard가 소유한 프로세스를 정리한다. Library와 Results가 공유하는 archive는 플러그인 종료까지 유지한다. Library의 배치 명령은 요청을 같은 문서에서 한 번만 소비한다.

도면 전용 레이어·선종·해치와 Undo 검사 시점은 [도면 명세](../mcp/drawing/SPEC.md)를 따른다.

## Private Bridge C# recipe 반환값

재료·자산·교환·capture의 내부 Bridge recipe는 `public static Run(RhinoDoc doc)` 진입점을 유지한다. JSON으로 표현 가능한 값을 반환하면 응답의 `result`에 들어간다.
아래 반환값 규칙은 이 private 전송에 해당한다. 공개 `script_02-run_rhino` tool의 C#은 RhinoCode statement body이며 `result_json`을 지정한다. 공개 언어·완료·결과 한도는 [RhinoCode 실행 계약](../mcp/script/SPEC.md)을 따른다.

```csharp
public class Script
{
    public static object Run(RhinoDoc doc)
    {
        return new {
            name = doc.Name,
            units = doc.ModelUnitSystem.ToString(),
            tolerance = doc.ModelAbsoluteTolerance
        };
    }
}
```

지원 값은 문자열/문자/불리언/유한 숫자/Guid, 문자열 키 dictionary, list/1차원 배열, 그리고 C# 익명 객체다. 그 안의 값도 같은 조건을 만족해야 한다. 기하 객체나 임의 클래스를 그대로 넘기지 말고 필요한 수치·ID를 익명 객체에 투영한다. 임의 POCO의 property getter, lazy enumerable, 사용자 JSON converter는 자동 실행하지 않는다.

`result` 자체의 compact JSON을 UTF-8로 계산해 최대 65,536 bytes, 중첩 container는 최대 16개까지 허용한다. 순환 참조·비유한 숫자·미지원 타입·과대 결과는 일부만 잘라 정상 데이터처럼 보내지 않고 `result_error`로 설명한다. 반환 데이터는 응답 생성 전에 분리한 JSON tree이므로 최종 직렬화가 사용자 객체를 다시 탐색하지 않는다.

| 결과 | 의미 |
|---|---|
| `status=success`, `result` | 스크립트가 끝났으며 표현 가능한 계산값을 받음 |
| `status=success`, `result_error` | 스크립트는 끝났으나 반환값을 표현하지 못함. 적용된 변경은 이 이유로 rollback되지 않음 |
| runtime/Undo 오류 | 기존 실행·복구 오류. 성공 데이터처럼 보일 수 있는 새 결과 필드는 제거됨 |
| timeout/완료 미확정 | 기존 Engine의 격리·완료 확인 규칙을 따름. rollback로 간주하거나 자동 재시도하지 않음 |

`List<Guid>` 반환은 기존 `guids` 및 자동 치수 동작을 유지하며 `result`를 추가하지 않는다. `void`와 `null`도 새 결과 필드를 만들지 않는다. `guids`는 스크립트가 선언한 ID이며 전체 변경 내역을 보장하지 않는다. 일반 실행기는 Undo 범위 안에서 임의 코드를 실행하므로, 계산값만 돌려주는 코드여도 read-only 도구로 간주하지 않는다.

## 수정의 판정과 검증

실행 성공, `IsValid`/`IsSolid`, 현재 화면은 각각 다른 근거다. 예를 들어 Boolean 수정에서는 결과 배열이 비어 있지 않은지, 기대 제거량·접합 범위·기준면이 맞는지, 원본의 비대상 부분이 보존되는지 확인한 뒤 Replace/Delete를 적용한다. 검사값을 반환하면 후속 판단을 쉽게 할 수 있지만 검사 조건 자체의 정확성을 보장하지는 않는다.

실제 Rhino의 Undo/Redo와 문서·뷰 상태 보존 검사 범위는 [실행·Undo fixture 안내](RhinoBeyondBridge/tests/script_executor_undo/README.md)를 따른다.
후보 RHP 빌드, 실제 로드 경로, 실제 클라이언트 수신은 각각 별도로 확인해야 한다.

## 공유 자원과 출력

라이브러리 조회의 Python 위치는 Terminal 클래스가 아니라 `RuntimeEnvironment`에서 해석한다. native archive는 drawing snapshot의 선택적 `sha256`을 실제 제공할 바이트에 대조한다.

`Beyond`는 홈을, `BeyondLibrary`는 라이브러리를 열고 `BeyondLibraryBrowser`는 브라우저를 연다. `BeyondStructure`와 `BeyondKaramba`는 해석 작업판, `BeyondResults`는 결과, `BeyondDashboard`는 프로젝트 현황을 연다. 패널에서 배치·해석을 요청할 때는 `BeyondPlaceLibraryAsset`과 `BeyondAnalysisAction`을 호출한다. 연결 해제는 `BeyondDisconnect`다.

같은 브라우저 origin에서는 저장 목록·설계 기준·탭·엔진에 새 키가 없을 때만 이전 값을 읽는다. 사용자가 변경하면 새 키에만 저장한다. 호스트나 포트가 달라지면 다른 origin의 저장소를 읽을 수 없다.

웹 원본은 `Asset_Panel/web`, wheel 경로는 `rhinobeyond/library_ui`, RHP 오프라인 복사본은 `plugin-runtime/archive/ui`다. 원본을 하나로 유지하고 배포 시 복사한다.
자산 카탈로그와 배치 직전 소스 검증은 [Asset](../mcp/asset/SPEC.md)이 소유한다. 패널 등록·웹 표시·Rhino 배치 명령과 커서 미리보기는 Bridge가 담당한다.

Bridge 빌드는 `build.ps1`, RhinoBeyond 빌드는 해당 모듈의 스크립트를 사용한다.
출력은 기존 `src/rhp/{RhinoBeyondBridge,RhinoBeyond}/plugin-runtime`에 둔다. 이전 공개 설치 명령 `src/rhp/tools/install_runtime.ps1`은 이 모듈에 위임한다. source·RHP·의존 DLL·JSON·archive를 함께 전달하며 Rhino 제공 DLL은 포함하지 않는다. Engine 변경 시 두 출력의 DLL이 같아야 한다. Bridge의 `runtime-manifest.json`은 RhinoBeyond 전용 소스를 포함하지 않는다.

`tools/verify_runtime.py`의 기록과 검증은 같은 필수 산출물 규칙을 사용한다. RHP·Engine과 Bridge의 필수 라이선스가 manifest에 포함되고 실제 바이트가 일치해야 한다. 배포 결과와 네이티브 소스, 빌드 스크립트, archive 생성 코드와 배포 자산·라이선스의 해시 및 양쪽 Engine 일치도 확인한다. 기록되지 않은 추가 파일은 허용한다. 검증 범위는 체크아웃에서 관리하는 입력과 출력이다.

Bridge 일상 빌드와 Yak 빌드는 같은 컴파일·archive·라이선스 단계를 사용한다. Yak staging은 런타임 의존 파일만 복사하고 Rhino 제공 SDK와 원본 Bridge DLL·PDB를 배포하지 않는다. Python 패키지 버전의 원본은 `src/mcp/__init__.py`다. Hatch는 이 버전을 쓰고, MSBuild와 Yak는 Bridge용 SemVer 표기로 변환한다. 예를 들어 `0.7.0rc2`는 `0.7.0-rc.2`가 된다. RhinoBeyond와 Engine은 각 프로젝트의 버전을 유지한다. 문서 전용 시작기를 포함한 native 연결은 Engine의 Bridge provider 계약으로 호환성을 검증한다.

## 검사

오프라인 개발 검사는 세션 공유 잠금, 인증된 요청의 문서 바인딩과 완료 확인, Grasshopper 일부 배치 복구, PlanSection Update의 배치 보존과 패널 표시 동작을 다룬다. 배포 모델 GLB의 passport와 삼각형은 [루트 검사](../../tests/README.md#변경에-맞는-검사-선택)에서 검증한다. Bridge archive host는 HTTP로 제공하는 파일의 변조 거부를 검사한다. [실행 방법과 범위](tests/README.md)를 참고한다.
개발 검사는 [오프라인 검사 기준](../../tests/README.md)에 따라 Rhino·RhinoCore와 사용자 작업 파일을 사용하지 않는다. Rhino에서만 확인 가능한 동작은 검증 범위 밖으로 기록한다.

현재 오프라인 fixture는 Bridge·연결 RHP의 실제 시작, 배포 명령 목록, 일상 worker와 배포 RHP의 라이브러리 캐시 일치를 검증하지 않는다. managed helper 검사는 Rhino 프로세스를 실행하거나 연결하지 않는다.

Rhino의 지연 로드는 `LoadMode`와 `CommandList` 등록에 의존한다. 설치 스크립트는 바꿀 값을 계획하고 기존 키를 내보낸 다음 경로·로드 모드·명령을 적용한다. 명령 캐시에서는 등록 목록에 지정한 폐기 값만 제거한다. 쓰기나 최종 검증에 실패하면 이 실행이 수정한 값만 원복하며 이미 바뀐 다른 값은 보존한다. `-VerifyOnly`는 경로, 이름, DWORD 로드 모드, 현행 명령값과 폐기 값의 잔존 여부를 검사한다. 오프라인 테스트는 대역 레지스트리로 반복 적용, 쓰기 실패 복구와 사용자 값 보존을 검증한다.
