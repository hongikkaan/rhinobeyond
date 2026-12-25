# 저장소 계약과 관례

- 공개 MCP 이름은 `<category>_<NN>-<name>`. 공개 설명·입력 설명·후속 안내의 도구 인용은 `<공개 도구명> tool`. Python 함수, Rhino 명령과 DB 식별자는 별도 이름이다.
- 기능 등록의 `@public_tool`가 공개 이름·단독 실행 조건을 소유한다. 기능별 `tool-declarations.md`가 입출력·설명 원본이고 beyond 연결 관리 이름은 `src/runtime/beyond/beyond_host.py`에 있다. 패키지 대응표와 전체 선언집은 `tests/README.md`의 명령으로 생성한다. 문서 전용 서버와 beyond는 `modeling_guidance.py`에서 공통 시작 지침을 읽는다.
- 공개 입력의 `ConditionalInput<T>`는 최상위 객체 필드를 표시하는 클라이언트를 위해 선택한 선언에만 사용한다. 컴파일러가 분기 제약을 보존한다. 적용 대상은 `TOOL-DECLARATIONS-CURRENT.md`에서 `ConditionalInput<`으로 찾는다. 자산·다이어그램 배치의 공간별 필수 입력도 이 선언을 쓴다.
- 모델 경로와 Rhino GUID가 객체 identity를 구성한다. 모델 폴더 DB, 세션 token, A–J slot, lease, native 완료 확인을 보존한다. timeout·result_error는 rollback 증거가 아니므로 완료가 불확실한 수정을 자동 재시도하지 않는다.
- 모듈 전용 검사는 각 모듈의 tests, 모듈 간 계약은 루트 `tests/`. Windows PowerShell·UTF-8을 사용한다.
- 일상 폴더에서 `main`을 쓰는 경우 개발 워크트리는 작업 브랜치 또는 detached HEAD를 사용한다. `main` 체크아웃이 다른 워크트리 때문에 막히면 `git worktree list --porcelain`으로 소유 경로를 확인하고, 변경을 보존한 채 그 워크트리를 현재 커밋에서 detach한 다음 일상 폴더에서 체크아웃한다. 티켓 위임 전 HEAD와 일상 squash의 부모·파일 트리·체크아웃 검증은 `tests/verify_integration_worktree.ps1`을 사용한다.
