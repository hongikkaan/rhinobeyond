# Rhino 플러그인 오프라인 검사

리포 루트에서 .NET 8 SDK, 개발용 Python 환경과 Node를 사용한다. SDK가 PATH에 없으면 `-DotNet <dotnet.exe>`를 지정한다. [개발 검사 안내](../../../tests/README.md)를 참고한다.

Native 또는 전체 검사를 처음 실행할 개발 PC는 [오프라인 검사 준비](../../../tests/README.md#오프라인-검사-준비)에 따라 개발 검사에서 사용하는 NuGet 캐시에 시험용 Rhino3dm 8.35.0을 한 번 복원한다.

```powershell
./src/bridge/run_tests.ps1 -Development
```

| 검사 | 확인하는 동작 |
| --- | --- |
| [NativeBehavior](NativeBehavior/Program.cs) | Windows 공유·배타 잠금, localhost TCP 요청 인증, UI 콜백 직전 같은 경로의 다른 문서 인스턴스 거절, 중복 ID와 UI 재진입 거절, 모호한 예약 뒤 지연 콜백, 실행 후 문서 교체와 RhinoCode 완료 영수증을 확인한다. |
| [HostLifecycle](HostLifecycle/Program.cs) | 실제 세션·잠금 코드에 worker와 native 대역을 연결해 부분 초기화 실패, 미완료 해제 보류, 다른 소유자의 기록 보존과 반복 종료를 검사한다. |
| [PanelLifecycle](PanelLifecycle/Program.cs) | 문서 이벤트와 WebView·프로세스 대역으로 두 패널의 선택 공유, 같은 주소로 돌아온 뒤 옛 완료 무시, 필터 유지와 한 번만 소비하는 배치를 확인한다. 설치 경로 해석이나 Python 기동은 검사하지 않는다. |
| [CapsuleRecovery](CapsuleRecovery/Program.cs) | Grasshopper 출력을 일부 배치한 뒤 실패했을 때 기존 객체를 보존하는지 확인한다. 빈 실패와 다른 기록 소유자를 보호하고 Undo 실패 시 Redo 보존, 남은 객체 GUID와 재확인 필요 상태를 확인한다. |
| [AssetVisibility](AssetVisibility/Program.cs) | Rhino3dm으로 시험 3DM을 저장하고 다시 열어 객체·부모 레이어·블록·뷰의 표시 상태와 보존할 수 없는 조합의 거절을 확인한다. |
| [AssetPlacement](AssetPlacement/Program.cs) | 배치 실행부에 문서·import 대역을 붙여 목적지를 검증한다. Rhino3dm 재열기로 같은 ID의 소속·변환, 래스터의 XY/XZ 방향, 래스터·벡터의 페이지 단위 환산 및 공유 정의 재사용을 확인한다. 해치 파일 대역으로 라이브러리 범위와 같은 이름의 패턴 재사용을 검사한다. |
| [InspectionScope](InspectionScope/Program.cs) | 공통·타일별 혼합 범위의 블록 배치 격리, 중첩 변환을 반영한 경계, 배치 귀속을 확인할 수 없는 이미지의 거절을 SDK 대역으로 확인한다. |
| [MaterialUserText](MaterialUserText/Program.cs) | 실제 빈 객체 속성 User Text와 기존 값의 보존을 Rhino3dm 저장·재개방으로 검증한다. |
| [IntersectionDecision](IntersectionDecision/Program.cs) | Rhino 교차 결과를 대역으로 제어해 간섭 관측이 분리·포함·미판정을 구분하고 null 원인을 보존하는지 확인한다. |
| [HolonRegistry](HolonRegistry/Program.cs) | Scene 없이 기존 그룹을 등록하고 레지스트리를 다시 읽는지 확인한다. 링크 편집, 이전 아카이브, Undo 충돌과 쓰기 실패를 Rhino API 대역으로 검증한다. |
| [PlanSection Update](../../mcp/drawing/PlanSection/tests/test_update_placement.py) | 기존 JSON과 typed 배치 메타데이터가 함께 있는 도면의 높이를 유지하고, 두 값이 충돌하면 기존 도면을 보존하는지 확인한다. |
| [Asset Panel](../Asset_Panel/tests/results_view.test.mjs) | 판정 상태에 따른 3DM 배치 버튼과 Karamba 결과의 모델 객체 검색·누락 수치 표시를 확인한다. |

루트 검사의 [ArchiveHost](../RhinoBeyondBridge/tests/archive_host/ArchiveHost.csproj)는 아카이브 디코더와 HTTP 응답 테스트의 실행 도구다. HTTP 검사는 `--serve <bundle-dir> <snapshot.json>`으로 테스트용 서버를 띄운다.

AssetVisibility, AssetPlacement와 MaterialUserText는 Rhino3dm 파일 API를 사용한다. 실제 Rhino importer, 문서의 Undo/Redo, 교차·Boolean·HLD·해치, 뷰포트, 패널 렌더링 및 RHP 로드는 별도 검증 범위다. [Undo·관측 안내](../RhinoBeyondBridge/tests/script_executor_undo/README.md)를 참고한다.
