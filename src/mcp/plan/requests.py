"""Discriminated planning requests keep each target's accepted fields explicit."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from rhinobeyond.plan.updates import StringListPatch

PLAN_INPUT_REFS_DESCRIPTION = (
    '이번 버전 설계의 출발·참고 입력 참조 배열(전체 교체). 항목마다 `<항목 유형>: <이름·경로 등 참조 내용>`을 적는다. '
    '예: `file: drawings/A-101.pdf`(프로젝트 루트 기준 상대경로), '
    '`layout: A-101`(Rhino Layout 이름), `named view: Entrance`(Named View 이름). '
    '생략·`null`은 유지, `[]`는 비운다.'
)
PLAN_OUTPUT_REFS_DESCRIPTION = (
    '이번 Plan 버전에서 만들어 제출한 구체적 설계 산출물 배열(전체 교체). '
    '예: `file: .rhinobeyond/produced/<file_id>/plan_xxx/01/review.pdf`, `layout: 1F_PLAN`, `named view: Entry_Iso`. '
    '작업 중인 `.3dm` 프로젝트 모델 파일은 여기에 넣지 말고 `file_name`에 등록한다. '
    '생략·`null`은 유지, `[]`는 비운다.'
)


class PlanningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CreatePhase(PlanningRequest):
    target: Literal['phase']
    name: str = Field(..., description='공백만 있는 이름은 거부.')
    description: str = ''
    status: Literal['pending', 'running', 'paused', 'completed', 'failed', 'blocked'] = 'pending'
    depends_on: list[str] | None = Field(
        None, description='같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음.'
    )
    previous_id: str | None = Field(None, description='Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음.')


class CreatePlan(PlanningRequest):
    target: Literal['plan']
    title: str | None = Field(None, description='생략하면 goal 또는 grounding 첫 줄에서 생성. 버전 번호(`v01`/`v02`)는 시스템이 자동 넘버링하므로 제목에 직접 적지 않는다. 공백만 있는 제목은 거부.')
    grounding: str = Field('', description='현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실).')
    goal: str = Field('', description='이 Plan에서 합의된 설계 방향·범위·고정 조건·열어둔 탐색 기준. 회차 질문·피드백은 별도로 둔다.')
    phase_id: str = ''
    file_name: list[str] = Field(
        default_factory=list,
        description='context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열. 입력 순서를 유지하며 생략하면 연결 없이 시작.',
    )
    scene_ids: list[str] | None = None
    holon_ids: list[str] | None = None
    depends_on: list[str] | None = Field(
        None,
        description='결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음.',
    )
    previous_id: str | None = Field(
        None, description='작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음.'
    )
    parent_plan: list[str] | None = Field(None, description='상위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음.')
    child_plan: list[str] | None = Field(None, description='하위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음.')


class GetPhase(PlanningRequest):
    target: Literal['phase']
    phase_id: str
    include_details: StrictBool = False


class GetPlan(PlanningRequest):
    target: Literal['plan']
    plan_id: str
    version_no: StrictInt | None = Field(None, description='1 이상. 생략·`null`은 최신 버전.')
    include_details: StrictBool = False


class ListPhases(PlanningRequest):
    target: Literal['phase']
    limit: StrictInt = Field(50, description='1~500.')
    field_groups: list[str] | None = Field(
        None, description='`description`은 설명, `audit`는 생성·수정 시각, `all`은 전체. 기존 `scope`는 추가 필드 없이 허용. 생략하거나 비우면 요약 반환.'
    )


class ListPlans(PlanningRequest):
    target: Literal['plan']
    phase_id: str = Field('', description='생략하거나 비우면 Phase 소속 여부와 관계없이 조회.')
    scene_id: str = Field('', description='생략하거나 비우면 Scene 연결 여부와 관계없이 조회.')
    status: Literal['', 'pending', 'running', 'paused', 'completed', 'failed', 'blocked'] = Field(
        '', description='생략하거나 비우면 상태 필터를 적용하지 않음.'
    )
    limit: StrictInt = Field(50, description='1~500.')


class ListVersions(PlanningRequest):
    target: Literal['version']
    plan_id: str
    limit: StrictInt = Field(50, ge=1, le=500, description='1~500. 버전 번호 오름차순 반환.')


class UpdatePhase(PlanningRequest):
    target: Literal['phase']
    phase_id: str = Field(
        ...,
        description='plan_08-list tool의 `target="phase"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.',
    )
    name: str | None = Field(None, description='빈 이름은 거부.')
    description: str | None = Field(None, description='빈 문자열은 설명 삭제.')
    status: Literal['pending', 'running', 'paused', 'completed', 'failed', 'blocked'] | None = None
    depends_on: StringListPatch | None = Field(
        None, description='같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음.'
    )
    previous_id: str | None = Field(None, description='빈 문자열은 연결 해제.')


class UpdatePlan(PlanningRequest):
    target: Literal['plan']
    plan_id: str = Field(
        ...,
        description='plan_08-list tool의 target="plan" 응답에 있는 plans[].plan_id 또는 plan_05-get tool의 plan_id',
    )
    title: str | None = Field(None, description='빈 제목은 거부.')
    grounding: str | None = Field(None, description='현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실). 빈 문자열은 내용 삭제.')
    goal: str | None = Field(
        None,
        description='이 Plan에서 합의된 설계 방향·범위·고정 조건·완료 기준. 합의한 범위·고정 조건은 사용자 확인 후에만 변경한다.',
    )
    takeaways: str | None = Field(None, description='작업 로그(`~했다`)가 아니라, `grounding`에서 출발해 이번 버전에서 발전·구축된 설계안의 공간·구축·동선 변화와 확인된 결과. 빈 문자열은 내용 삭제.')
    design_rationale: str | None = Field(None, description='`takeaways`에 담긴 설계 발전을 이끈 발상·문제의식·트레이드오프 판단 근거. 빈 문자열은 내용 삭제.')
    completed_summary: str | None = Field(
        None,
        description='Plan 완료 시(또는 완료된 Plan 보완 시) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제.',
    )
    input_refs: list[str] | None = Field(None, description=PLAN_INPUT_REFS_DESCRIPTION)
    output_refs: list[str] | None = Field(None, description=PLAN_OUTPUT_REFS_DESCRIPTION)
    artifact_refs: list[str] | None = None
    feedback: str | None = Field(None, description='이번 버전의 `output_refs`에 대한 사용자 피드백·스케치·지적. 비어 있으면 진행 중, 채워지면 다음 버전 `grounding`으로 이어지는 연결 고리. 빈 문자열은 내용 삭제.')
    status: Literal['pending', 'running', 'paused', 'completed', 'failed', 'blocked'] | None = Field(
        None, description="`completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요."
    )
    phase_id: str | None = Field(None, description='빈 문자열은 Phase 소속 해제.')
    file_name: list[str] | None = Field(
        None,
        description='context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열로 교체. 입력 순서를 유지. 생략·`null`은 유지, `[]`는 연결 해제.',
    )
    scene_ids: list[str] | None = None
    holon_ids: list[str] | None = None
    depends_on: StringListPatch | None = Field(
        None,
        description='결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음.',
    )
    previous_id: str | None = Field(None, description='작업 순서상 직전 Plan. 빈 문자열은 연결 해제.')
    parent_plan: list[str] | None = Field(None, description='상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음.')
    child_plan: list[str] | None = Field(None, description='상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음.')


CreateRequest = Annotated[CreatePhase | CreatePlan, Field(discriminator="target")]
GetRequest = Annotated[GetPhase | GetPlan, Field(discriminator="target")]
ListRequest = Annotated[ListPhases | ListPlans | ListVersions, Field(discriminator="target")]
UpdateRequest = Annotated[UpdatePhase | UpdatePlan, Field(discriminator="target")]
