"""Register Phase, Plan, and Version tools without owning server state."""
import json

from pydantic import StrictBool, StrictInt, TypeAdapter, ValidationError

from rhinobeyond.plan.output import PHASE_GROUPS, encode, phase_detail, plan_detail, project, update_ack
from rhinobeyond.plan.requests import CreateRequest, GetRequest, ListRequest, UpdateRequest
from rhinobeyond.plan.updates import StringListPatch
from rhinobeyond.query_output import InvalidFieldGroups, compact_ack, validate_field_groups
from rhinobeyond.scene.output import holon_output
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


PHASE_ACK_FIELDS = {"phase_id"}
PLAN_ACK_FIELDS = {"plan_id", "version_no"}

_CREATE_REQUEST = TypeAdapter(CreateRequest)
_GET_REQUEST = TypeAdapter(GetRequest)
_LIST_REQUEST = TypeAdapter(ListRequest)
_UPDATE_REQUEST = TypeAdapter(UpdateRequest)


def _validate_request(adapter: TypeAdapter, target: str, **kwargs):
    payload = {"target": target, **{key: value for key, value in kwargs.items() if value is not None}}
    return adapter.validate_python(payload)


def register(mcp, context):
    """Register planning tools against the calling server's live context."""

    @public_tool(mcp, "plan_02-create")
    @holon_output
    def create_planning(
        target: str,
        name: str | None = None,
        description: str | None = None,
        status: str | None = None,
        depends_on: list[str] | None = None,
        previous_id: str | None = None,
        title: str | None = None,
        grounding: str | None = None,
        goal: str | None = None,
        phase_id: str | None = None,
        file_name: list[str] | None = None,
        scene_ids: list[str] | None = None,
        holon_ids: list[str] | None = None,
        parent_plan: list[str] | None = None,
        child_plan: list[str] | None = None,
    ) -> str:
        try:
            request = _validate_request(
                _CREATE_REQUEST,
                target,
                name=name,
                description=description,
                status=status,
                depends_on=depends_on,
                previous_id=previous_id,
                title=title,
                grounding=grounding,
                goal=goal,
                phase_id=phase_id,
                file_name=file_name,
                scene_ids=scene_ids,
                holon_ids=holon_ids,
                parent_plan=parent_plan,
                child_plan=child_plan,
            )
            store = context.retrieval_store
            if request.target == "phase":
                phase = store.create_phase(
                    request.name,
                    description=request.description,
                    status=request.status,
                    depends_on=request.depends_on,
                    previous_id=request.previous_id,
                )
                return json.dumps({"status": "success", "phase": compact_ack(phase, PHASE_ACK_FIELDS)})
            plan = store.create_plan(
                goal=request.goal,
                grounding=request.grounding,
                title=request.title,
                phase_id=request.phase_id,
                file_name=request.file_name,
                scene_ids=request.scene_ids,
                component_ids=request.holon_ids,
                depends_on=request.depends_on,
                previous_id=request.previous_id,
                parent_plan=request.parent_plan,
                child_plan=request.child_plan,
            )
            return json.dumps({"status": "success", "plan": compact_ack(plan, PLAN_ACK_FIELDS)})
        except ValidationError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "plan_05-get", annotations={"readOnlyHint": True, "destructiveHint": False})
    @holon_output
    def get_planning(
        target: str,
        phase_id: str | None = None,
        plan_id: str | None = None,
        version_no: StrictInt | None = None,
        include_details: StrictBool = False,
    ) -> str:
        try:
            request = _validate_request(
                _GET_REQUEST,
                target,
                phase_id=phase_id,
                plan_id=plan_id,
                version_no=version_no,
                include_details=include_details,
            )
            store = context.retrieval_store
            if request.target == "phase":
                phase = store.get_phase(request.phase_id)
                if phase is None:
                    raise KeyError(f"Unknown phase_id: {request.phase_id}")
                return encode(phase_detail(phase, request.include_details))
            plan = store.get_plan(request.plan_id, request.version_no)
            if plan is None:
                raise KeyError(
                    f"Unknown Plan/Version: {request.plan_id}, {request.version_no}"
                )
            return encode(plan_detail(plan, request.include_details, historical=plan["read_only"]))
        except ValidationError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "plan_08-list", annotations={"readOnlyHint": True, "destructiveHint": False})
    @holon_output
    def list_planning(
        target: str,
        field_groups: list[str] | None = None,
        limit: StrictInt = 50,
        phase_id: str | None = None,
        scene_id: str | None = None,
        status: str | None = None,
        plan_id: str | None = None,
    ) -> str:
        try:
            request = _validate_request(
                _LIST_REQUEST,
                target,
                field_groups=field_groups,
                limit=limit,
                phase_id=phase_id,
                scene_id=scene_id,
                status=status,
                plan_id=plan_id,
            )
            if request.target == "phase":
                validate_field_groups(request.field_groups, PHASE_GROUPS)
            store = context.retrieval_store
            if request.target == "phase":
                return encode(project({"status": "success", **store.list_phases(request.limit)}, request.field_groups))
            if request.target == "plan":
                return encode(
                    {
                        "status": "success",
                        **store.list_plans(request.phase_id, request.scene_id, request.status, request.limit),
                    }
                )
            return encode({"status": "success", **store.list_versions(request.plan_id, request.limit)})
        except ValidationError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except InvalidFieldGroups as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "plan_12-update")
    @holon_output
    def update_planning(
        target: str,
        phase_id: str | None = None,
        plan_id: str | None = None,
        name: str | None = None,
        description: str | None = None,
        status: str | None = None,
        depends_on: StringListPatch | None = None,
        previous_id: str | None = None,
        title: str | None = None,
        grounding: str | None = None,
        goal: str | None = None,
        takeaways: str | None = None,
        design_rationale: str | None = None,
        completed_summary: str | None = None,
        input_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
        artifact_refs: list[str] | None = None,
        feedback: str | None = None,
        file_name: list[str] | None = None,
        scene_ids: list[str] | None = None,
        holon_ids: list[str] | None = None,
        parent_plan: list[str] | None = None,
        child_plan: list[str] | None = None,
    ) -> str:
        try:
            request = _validate_request(
                _UPDATE_REQUEST,
                target,
                phase_id=phase_id,
                plan_id=plan_id,
                name=name,
                description=description,
                status=status,
                depends_on=depends_on,
                previous_id=previous_id,
                title=title,
                grounding=grounding,
                goal=goal,
                takeaways=takeaways,
                design_rationale=design_rationale,
                completed_summary=completed_summary,
                input_refs=input_refs,
                output_refs=output_refs,
                artifact_refs=artifact_refs,
                feedback=feedback,
                file_name=file_name,
                scene_ids=scene_ids,
                holon_ids=holon_ids,
                parent_plan=parent_plan,
                child_plan=child_plan,
            )
            store = context.retrieval_store
            if request.target == "phase":
                return json.dumps(
                    update_ack(
                        store.edit_phase(
                            request.phase_id,
                            name=request.name,
                            description=request.description,
                            status=request.status,
                            depends_on=request.depends_on,
                            previous_id=request.previous_id,
                        ),
                        "phase",
                    )
                )
            if request.status == "completed":
                return json.dumps(
                    {
                        **error_payload(
                            "plan_12-update tool에서는 status를 'completed'로 직접 변경할 수 없습니다. Plan 완료는 plan_03-set_working tool(mode='complete')만 사용하세요.",
                            error_code="use_set_working_complete",
                        ),
                        "next_step_guide": "불필요한 Layout·Named View·임시 객체를 정리한 뒤 plan_03-set_working tool(mode='complete')를 호출하세요.",
                    },
                    ensure_ascii=False,
                )
            update = store.edit_plan(
                request.plan_id,
                title=request.title,
                grounding=request.grounding,
                goal=request.goal,
                takeaways=request.takeaways,
                design_rationale=request.design_rationale,
                completed_summary=request.completed_summary,
                input_refs=request.input_refs,
                output_refs=request.output_refs,
                artifact_refs=request.artifact_refs,
                feedback=request.feedback,
                status=request.status,
                phase_id=request.phase_id,
                file_name=request.file_name,
                scene_ids=request.scene_ids,
                component_ids=request.holon_ids,
                depends_on=request.depends_on,
                previous_id=request.previous_id,
                parent_plan=request.parent_plan,
                child_plan=request.child_plan,
            )
            return json.dumps(update_ack(update, "plan"), ensure_ascii=False)
        except ValidationError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))
