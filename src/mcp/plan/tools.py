"""Register Phase, Plan and Step tools without owning server state."""
from almond_mcp.tool_response import DocumentConnectionRequired, document_required, error_payload, wrapped_json_error
from almond_mcp.scene.output import holon_output
from almond_mcp.query_output import compact_ack
from almond_mcp.query_output import validate_field_groups, InvalidFieldGroups
from almond_mcp.plan.completion import update_step
from almond_mcp.plan.output import (
    FINAL_OUTPUT_GUIDE, PHASE_GROUPS, REVISION_GROUPS, project,
    encode, phase_detail, plan_detail, step_detail, update_ack,
)
from almond_mcp.plan.requests import CreateRequest, GetRequest, ListRequest, UpdateRequest
from almond_mcp.plan.store import StepPrerequisiteError
from almond_mcp.tool_declarations import public_tool

import json

from pydantic import StrictInt


PHASE_ACK_FIELDS = {"phase_id"}
PLAN_ACK_FIELDS = {"plan_id", "loop_no", "revision"}


def register(mcp, context):
    """Register planning tools against the calling server's live context."""

    @public_tool(mcp, "plan_02-create")
    @holon_output
    def create_planning(request: CreateRequest) -> str:
        try:
            store = context.retrieval_store
            if request.target == "phase":
                phase = store.create_phase(request.name, description=request.description,
                    status=request.status, depends_on=request.depends_on, previous_id=request.previous_id)
                return json.dumps({"status": "success", "phase": compact_ack(phase, PHASE_ACK_FIELDS)})
            plan = store.create_plan(goal=request.goal, title=request.title, scope=request.scope,
                phase_id=request.phase_id, file_name=request.file_name, scene_ids=request.scene_ids,
                component_ids=request.holon_ids, depends_on=request.depends_on,
                previous_id=request.previous_id, parent_plan=request.parent_plan, child_plan=request.child_plan)
            return json.dumps({"status": "success", "plan": compact_ack(plan, PLAN_ACK_FIELDS)})
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))


    @public_tool(mcp, "plan_05-get", annotations={'readOnlyHint': True, 'destructiveHint': False})
    @holon_output
    def get_planning(request: GetRequest) -> str:
        try:
            store = context.retrieval_store
            if request.target == "phase":
                phase = store.get_phase(request.phase_id)
                if phase is None:
                    raise KeyError(f"Unknown phase_id: {request.phase_id}")
                return encode(phase_detail(phase, request.include_details))
            if request.target == "step":
                step = store.get_step(request.plan_id, request.step_id, request.revision, request.loop_no)
                if step is None:
                    raise KeyError(f"Unknown Plan/Step/Loop/revision: {request.plan_id}, {request.step_id}, {request.loop_no}, {request.revision}")
                return encode(step_detail(step, request.include_details, historical=step["read_only"]))
            plan = store.get_plan(request.plan_id, request.revision, request.loop_no)
            if plan is None:
                raise KeyError(f"Unknown Plan/Loop/revision: {request.plan_id}, {request.loop_no}, {request.revision}")
            return encode(plan_detail(plan, request.include_details, historical=plan["read_only"]))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))


    @public_tool(mcp, "plan_08-list", annotations={'readOnlyHint': True, 'destructiveHint': False})
    @holon_output
    def list_planning(request: ListRequest) -> str:
        try:
            if request.target == "phase":
                validate_field_groups(request.field_groups, PHASE_GROUPS)
            store = context.retrieval_store
            if request.target == "phase":
                return encode(project({"status": "success", **store.list_phases(request.limit)}, request.field_groups))
            if request.target == "plan":
                return encode({"status": "success", **store.list_plans(
                    request.phase_id, request.scene_id, request.status, request.limit)})
            # One snapshot supplies both ordered rows and their revision identity.
            plan = store.get_plan(request.plan_id, request.revision, request.loop_no)
            if plan is None:
                raise KeyError(f"Unknown Plan/Loop/revision: {request.plan_id}, {request.loop_no}, {request.revision}")
            steps = [{key: step[key] for key in ("step_id", "step_type", "name", "status")}
                     for step in plan["steps"][:request.limit]]
            return encode({"status": "success", "plan_id": plan["plan_id"], "loop_no": plan["loop_no"],
                "revision": plan["revision"], "read_only": plan["read_only"], "steps": steps,
                "total": len(plan["steps"]), "limit": request.limit, "truncated": len(plan["steps"]) > request.limit})
        except InvalidFieldGroups as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))


    @public_tool(mcp, "plan_12-update")
    @holon_output
    def update_planning(request: UpdateRequest) -> str:
        try:
            store = context.retrieval_store
            if request.target == "phase":
                return json.dumps(update_ack(store.edit_phase(request.phase_id, name=request.name,
                    description=request.description, status=request.status, depends_on=request.depends_on,
                    previous_id=request.previous_id), "phase"))
            if request.target == "step":
                result = update_step(store, request, getattr(context, "_send_and_receive", None),
                                     step_selection=getattr(context, "_step_selection", None))
                return json.dumps(result, ensure_ascii=False)
            update = store.edit_plan(request.plan_id,
                goal=request.goal, phase_id=request.phase_id, file_name=request.file_name, scene_ids=request.scene_ids,
                component_ids=request.holon_ids, expected_revision=request.expected_revision,
                depends_on=request.depends_on, status=request.status, artifact_refs=request.artifact_refs,
                title=request.title, previous_id=request.previous_id, parent_plan=request.parent_plan,
                child_plan=request.child_plan, loop_no=request.loop_no)
            result = update_ack(update, "plan")
            confirm = getattr(context, "_confirm_loop_output", None)
            approval_requested = update.plan_completed or (not update.changed and request.loop_no is not None)
            if confirm is not None and request.status == "completed" and approval_requested and not update.issues:
                # The Plan update has committed before this connection checks output eligibility.
                try:
                    approved = confirm(update)
                except Exception as exc:
                    result["message"] = f"Plan 상태는 completed입니다. 이 연결의 관리 출력 승인을 확인하지 못했습니다. {exc}"
                else:
                    if approved:
                        guide = result.get("next_step_guide", "")
                        result["next_step_guide"] = f"{guide} {FINAL_OUTPUT_GUIDE}".lstrip()
            return json.dumps(result)
        except DocumentConnectionRequired:
            return wrapped_json_error(json.dumps({**document_required(), "changed": False, "cleanup_state": "not_started"}))
        except StepPrerequisiteError as exc:
            return json.dumps(error_payload(str(exc), error_code=exc.code))
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))


    @public_tool(mcp, "plan_07-list_revisions", annotations={'readOnlyHint': True, 'destructiveHint': False})
    @holon_output
    def list_plan_revisions(plan_id: str, limit: StrictInt = 50, field_groups: list[str] | None = None,
                            loop_no: StrictInt | None = None, step_id: str = "") -> str:
        try:
            validate_field_groups(field_groups, REVISION_GROUPS)
            return encode(project({"status": "success", **context.retrieval_store.list_plan_revisions(plan_id, limit, loop_no, step_id)}, field_groups))
        except InvalidFieldGroups as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        except Exception as exc:
            return json.dumps(project(error_payload(str(exc)), field_groups))
