"""Register Phase, Plan, and Version tools without owning server state."""
import json

from almond_mcp.plan.output import PHASE_GROUPS, encode, phase_detail, plan_detail, project, update_ack
from almond_mcp.plan.requests import CreateRequest, GetRequest, ListRequest, UpdateRequest
from almond_mcp.query_output import InvalidFieldGroups, compact_ack, validate_field_groups
from almond_mcp.scene.output import holon_output
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


PHASE_ACK_FIELDS = {"phase_id"}
PLAN_ACK_FIELDS = {"plan_id", "version_no"}


def register(mcp, context):
    """Register planning tools against the calling server's live context."""

    @public_tool(mcp, "plan_02-create")
    @holon_output
    def create_planning(request: CreateRequest) -> str:
        try:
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
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "plan_05-get", annotations={"readOnlyHint": True, "destructiveHint": False})
    @holon_output
    def get_planning(request: GetRequest) -> str:
        try:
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
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "plan_08-list", annotations={"readOnlyHint": True, "destructiveHint": False})
    @holon_output
    def list_planning(request: ListRequest) -> str:
        try:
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
            update = store.edit_plan(
                request.plan_id,
                title=request.title,
                grounding=request.grounding,
                goal=request.goal,
                takeaways=request.takeaways,
                design_rationale=request.design_rationale,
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
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))
