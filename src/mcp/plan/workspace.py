"""Plan-owned hierarchical artifact folders and 3-mode working lifecycle."""
from __future__ import annotations

from datetime import datetime
import json
import ntpath
from pathlib import Path
import re
from typing import Literal

from pydantic import StrictBool

from almond_mcp.managed_paths import bound_model_path, project_path, relative_path
from almond_mcp.store_common import _decode, _json, _utc_now
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import DocumentConnectionRequired, document_required, error_payload


ARTIFACT_ROOT = ".almond/produced"
VERSION_DIR_PREFIX = "Version_"
TEMP_CLEANUP_FAILED = "temp_cleanup_failed"
CLEANUP_UNKNOWN = "unknown"
_MANUAL_VERSION_RE = re.compile(r"^(?:v|ver|version|r|loop)[_\s-]?\d+$", re.IGNORECASE)


def version_folder_name(version_no: int) -> str:
    return f"{VERSION_DIR_PREFIX}{version_no:02d}"


class CleanupFailure(RuntimeError):
    def __init__(self, message, state):
        super().__init__(message)
        self.state = state


def cleanup_temp_layers(send, model_path):
    """Invoke native Temp cleanup and require verified counts."""
    dispatched = False
    try:
        context = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        caps = context.get("capabilities", {})
        temp_version = caps.get("temp_cleanup")
        step_version = caps.get("step_temp_cleanup")
        if context.get("status") != "success" or (
            (type(temp_version) is not int or temp_version < 1)
            and (type(step_version) is not int or step_version < 1)
        ):
            raise ValueError("Load a Bridge that supports temp cleanup and reconnect.")
        request_type = "cleanup_temp" if (type(temp_version) is int and temp_version >= 1) else "cleanup_step_temp"
        payload = json.dumps({"type": request_type, "expected_model_path": model_path}).encode("utf-8")
        dispatched = True
        reply = json.loads(send(payload, timeout=60.0))
        if reply.get("status") == "error" and reply.get("cleanup_state") in {"not_started", "rolled_back", CLEANUP_UNKNOWN}:
            raise CleanupFailure(reply.get("message") or "Rhino could not clean the temp layer.", reply["cleanup_state"])
        counts = reply.get("cleanup")
        if (
            reply.get("status") != "success"
            or not isinstance(counts, dict)
            or not all(type(counts.get(key)) is int and counts[key] >= 0 for key in ("deleted_layers", "deleted_objects"))
        ):
            raise ValueError("Could not confirm the Rhino temp cleanup result.")
    except CleanupFailure:
        raise
    except Exception as exc:
        raise CleanupFailure(str(exc), CLEANUP_UNKNOWN if dispatched else "not_started") from exc


def folder_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("artifact_name must be a nonempty folder name.")
    name = name.strip()
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((".", " ")) or name in {".", ".."}:
        raise ValueError("artifact_name must be one Windows folder name, not a path.")
    if _MANUAL_VERSION_RE.fullmatch(name):
        raise ValueError("버전 번호(v01/Version_01 등)는 시스템이 자동 넘버링하므로 artifact_name에 직접 입력하지 마세요.")
    # All runtime hosts are local Windows processes using the user's local date.
    return name if re.match(r"^\d{6}_", name) else datetime.now().strftime("%y%m%d_") + name


def _ancestor_chain(db, plan_id: str) -> list[tuple[str, str]]:
    """Walk primary parent_plan[0] upward (cycle-safe) and return [(plan_id, artifact_dir), ...] root-first."""
    chain: list[tuple[str, str]] = []
    seen: set[str] = set()
    current = plan_id
    while current and current not in seen:
        seen.add(current)
        row = db.execute(
            "SELECT plan_id, artifact_dir, parent_plan_json FROM generation_plans WHERE plan_id = ?",
            (current,),
        ).fetchone()
        if row is None:
            break
        chain.append((row["plan_id"], row["artifact_dir"] or ""))
        parents = _decode(row["parent_plan_json"], [])
        next_parent = next((p for p in parents if isinstance(p, str) and p.strip()), "")
        if not next_parent or next_parent in seen:
            break
        current = next_parent
    chain.reverse()
    return chain


def hierarchical_plan_dir(db, plan_id: str, *, custom_leaf: str = "") -> str:
    """Compute hierarchical .almond/produced/<ancestor_ids...>/<plan_id> (or custom leaf under parent)."""
    chain = _ancestor_chain(db, plan_id)
    if not chain:
        leaf = custom_leaf or plan_id
        return f"{ARTIFACT_ROOT}/{leaf}"
    # If an ancestor already owns a valid artifact_dir under ARTIFACT_ROOT, nest directly under it.
    base_dir = ARTIFACT_ROOT
    start_index = 0
    for idx in range(len(chain) - 2, -1, -1):
        anc_dir = chain[idx][1]
        if anc_dir and anc_dir.replace("\\", "/").startswith(ARTIFACT_ROOT + "/"):
            base_dir = anc_dir.replace("\\", "/").rstrip("/")
            start_index = idx + 1
            break
    segments = [pid for pid, _ in chain[start_index:-1]]
    segments.append(custom_leaf or chain[-1][0])
    return base_dir + "/" + "/".join(segments)


class PlanArtifacts:
    """Shared Plan operations. The runtime supplies atomic recovery-file I/O."""

    def __init__(self, store, root, rename_path, read_json, write_json):
        self.store = store
        self.root = root
        self.rename_path = rename_path
        self.read_json = read_json
        self.write_json = write_json

    def recover(self) -> None:
        """Reconcile interrupted filesystem moves with committed DB ownership."""
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._recover_rename(db)

    def _recover_rename(self, db):
        try:
            intent = self.read_json(self.rename_path)
        except FileNotFoundError:
            return
        if intent.get("schema") != "almond-workspace-rename":
            raise ValueError("Invalid workspace rename recovery record.")
        plan = self.store._read_generation_plan(db, intent["plan_id"])
        original, destination = intent["original"], intent["destination"]
        source = project_path(original, base=self.root)
        target = self.artifact_root(destination)
        allowed_roots = [project_path(p, base=self.root) for p in (ARTIFACT_ROOT, "tmp", ".almond/tmp")]
        if not any(source.is_relative_to(r) and source != r for r in allowed_roots):
            raise ValueError("Invalid workspace rename recovery source.")
        if plan is None or plan["plan_artifact_dir"] not in (original, destination):
            raise ValueError("Workspace rename recovery conflicts with current Plan ownership.")
        if intent["source_existed"]:
            expected, other = (source, target) if plan["plan_artifact_dir"] == original else (target, source)
            if expected.exists() == other.exists():
                raise ValueError("Workspace rename recovery requires exactly one owned folder; preserve both paths for review.")
            if other.exists():
                expected.parent.mkdir(parents=True, exist_ok=True)
                other.rename(expected)
        self.rename_path.unlink()

    def artifact_root(self, value: str) -> Path:
        produced = project_path(ARTIFACT_ROOT, base=self.root)
        target = project_path(value, base=self.root)
        if not target.is_relative_to(produced) or target == produced:
            raise ValueError(
                "Plan artifacts must be under .almond/produced. "
                "Use plan_09-rename_artifact_folder tool with this Plan ID to migrate its legacy folder."
            )
        return target

    def _claim_folder(self, db, plan, artifact_name: str):
        plan_id = plan["plan_id"]
        directory = plan["plan_artifact_dir"]
        if not directory:
            custom_leaf = folder_name(artifact_name) if artifact_name else ""
            directory = hierarchical_plan_dir(db, plan_id, custom_leaf=custom_leaf)
            existing = db.execute("SELECT 1 FROM generation_plans WHERE artifact_dir = ? COLLATE NOCASE", (directory,)).fetchone()
            if existing or project_path(directory, base=self.root).exists():
                if artifact_name:
                    raise ValueError("That artifact folder is already in use; choose another name.")
                raise ValueError("The artifact folder already exists and is not owned by this Plan.")
            db.execute("UPDATE generation_plans SET artifact_dir = ? WHERE plan_id = ?", (directory, plan_id))
            plan = self.store._touch_generation_plan(db, plan_id)
        else:
            self.artifact_root(directory)
            if artifact_name:
                expected_leaf = folder_name(artifact_name)
                if directory != hierarchical_plan_dir(db, plan_id, custom_leaf=expected_leaf) and directory != f"{ARTIFACT_ROOT}/{expected_leaf}":
                    raise ValueError("This Plan already owns an artifact folder. Use plan_09-rename_artifact_folder tool to rename it.")
        return plan

    def set_working(
        self,
        plan_id: str,
        mode: str = "start",
        feedback: str = "",
        artifact_name: str = "",
        *,
        grounding: str | None = None,
        takeaways: str | None = None,
        design_rationale: str | None = None,
        output_refs: list[str] | None = None,
    ) -> dict:
        if mode not in ("start", "next_version", "complete"):
            raise ValueError("mode must be 'start', 'next_version', or 'complete'.")
        if not isinstance(feedback, str):
            raise ValueError("feedback must be text.")
        if not isinstance(artifact_name, str):
            raise ValueError("artifact_name must be text.")
        for field_name, field_value in (
            ("grounding", grounding),
            ("takeaways", takeaways),
            ("design_rationale", design_rationale),
        ):
            if field_value is not None and not isinstance(field_value, str):
                raise ValueError(f"{field_name} must be text.")
        if output_refs is not None:
            if not isinstance(output_refs, list) or any(
                not isinstance(item, str) or not item.strip() for item in output_refs
            ):
                raise ValueError("output_refs must be a list of nonempty strings.")
            output_refs = list(dict.fromkeys(item.strip() for item in output_refs))

        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            plan = self.store._read_generation_plan(db, plan_id)
            if plan is None:
                raise KeyError(f"Unknown plan_id: {plan_id}")
            self._recover_rename(db)
            plan = self._claim_folder(db, plan, artifact_name)
            plan_dir = plan["plan_artifact_dir"]

            if mode in ("start", "complete"):
                version_no = plan["version_no"]
                # Preserve an existing version_dir (e.g. legacy v01) until migrated; otherwise use Version_NN.
                version_dir = plan["artifact_dir"] or f"{plan_dir}/{version_folder_name(version_no)}"
                target_path = project_path(version_dir, base=self.root)
                if target_path.exists() and not target_path.is_dir():
                    raise ValueError("The version artifact path exists and is not a directory.")
                new_grounding = plan["grounding"] if grounding is None else grounding.strip()
                new_takeaways = plan["takeaways"] if takeaways is None else takeaways.strip()
                new_rationale = plan["design_rationale"] if design_rationale is None else design_rationale.strip()
                new_outputs = plan["output_refs"] if output_refs is None else output_refs
                new_feedback = feedback if feedback else plan["feedback"]
                if mode == "complete":
                    new_status = "completed"
                elif plan["status"] == "pending":
                    new_status = "running"
                else:
                    new_status = plan["status"]
                changed = (
                    version_dir != plan["artifact_dir"]
                    or new_grounding != plan["grounding"]
                    or new_takeaways != plan["takeaways"]
                    or new_rationale != plan["design_rationale"]
                    or new_outputs != plan["output_refs"]
                    or new_feedback != plan["feedback"]
                    or new_status != plan["status"]
                )
                if changed:
                    db.execute(
                        """
                        UPDATE plan_versions
                        SET artifact_dir = ?, grounding = ?, takeaways = ?, design_rationale = ?,
                            output_refs_json = ?, feedback = ?, status = ?
                        WHERE plan_id = ? AND version_no = ?
                        """,
                        (
                            version_dir,
                            new_grounding,
                            new_takeaways,
                            new_rationale,
                            _json(new_outputs),
                            new_feedback,
                            new_status,
                            plan_id,
                            version_no,
                        ),
                    )
                    plan = self.store._touch_generation_plan(db, plan_id)
            else:
                # next_version: first seal current Version N (takeaways/rationale/outputs/feedback),
                # then auto-number Version N+1 with clean empty feedback.
                prev_version = plan["version_no"]
                prev_takeaways = plan["takeaways"] if takeaways is None else takeaways.strip()
                prev_rationale = plan["design_rationale"] if design_rationale is None else design_rationale.strip()
                prev_outputs = plan["output_refs"] if output_refs is None else output_refs
                prev_feedback = feedback if feedback else plan["feedback"]
                now = _utc_now()
                if (
                    prev_takeaways != plan["takeaways"]
                    or prev_rationale != plan["design_rationale"]
                    or prev_outputs != plan["output_refs"]
                    or prev_feedback != plan["feedback"]
                ):
                    db.execute(
                        """
                        UPDATE plan_versions
                        SET takeaways = ?, design_rationale = ?, output_refs_json = ?, feedback = ?, updated_at = ?
                        WHERE plan_id = ? AND version_no = ?
                        """,
                        (
                            prev_takeaways,
                            prev_rationale,
                            _json(prev_outputs),
                            prev_feedback,
                            now,
                            plan_id,
                            prev_version,
                        ),
                    )

                next_version = prev_version + 1
                version_dir = f"{plan_dir}/{version_folder_name(next_version)}"
                target_path = project_path(version_dir, base=self.root)
                if target_path.exists():
                    raise ValueError(
                        "The next version folder already exists; preserve or relocate those files before creating a new version."
                    )
                next_grounding = plan["grounding"] if grounding is None else grounding.strip()
                db.execute(
                    """
                    INSERT INTO plan_versions(
                        plan_id, version_no, grounding, goal, artifact_dir, feedback,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, '', 'running', ?, ?)
                    """,
                    (plan_id, next_version, next_grounding, plan["goal"], version_dir, now, now),
                )
                db.execute(
                    "UPDATE generation_plans SET version_no = ?, updated_at = ? WHERE plan_id = ?",
                    (next_version, now, plan_id),
                )
                plan = self.store._read_generation_plan(db, plan_id)
                plan["previous_version_no"] = prev_version

        project_path(plan["artifact_dir"], base=self.root).mkdir(parents=True, exist_ok=True)
        return plan

    def rename(self, name: str, plan_id: str) -> dict:
        self.recover()
        leaf = folder_name(name)
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            plan = self.store._read_generation_plan(db, plan_id)
            if not plan or not plan["plan_artifact_dir"]:
                raise ValueError("Select an existing Plan artifact folder before renaming it.")
            original = plan["plan_artifact_dir"]
            destination = hierarchical_plan_dir(db, plan_id, custom_leaf=leaf)
            source, target = project_path(original, base=self.root), project_path(destination, base=self.root)
            if source == target:
                return {"artifact_dir": original}
            if plan["version_no"] > 1:
                raise ValueError(
                    "Cannot rename a Plan folder after creating additional versions; earlier version file paths must remain unchanged."
                )
            if target.exists() or db.execute("SELECT 1 FROM generation_plans WHERE artifact_dir = ? COLLATE NOCASE", (destination,)).fetchone():
                raise ValueError("The target artifact folder already exists or belongs to another Plan.")
            allowed_roots = [project_path(relative, base=self.root) for relative in (ARTIFACT_ROOT, "tmp", ".almond/tmp")]
            if not any(source.is_relative_to(r) and source != r for r in allowed_roots):
                raise ValueError("Only a directly owned Plan artifact folder can be renamed.")

            def rewrite(ref):
                if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", ref) and not re.match(r"^[A-Za-z]:[/\\]", ref):
                    return ref
                value = ntpath.normpath(relative_path(ref, str(self.root))).replace("\\", "/")
                prefix = ntpath.normpath(original).replace("\\", "/")
                key, prefix_key = ntpath.normcase(value), ntpath.normcase(prefix)
                matches = key == prefix_key or key.startswith(prefix_key + "/") or key.startswith(prefix_key + "\\")
                return destination + value[len(prefix):] if matches else ref

            def rewrite_typed_ref(ref):
                kind, marker, value = ref.partition(":")
                if not marker or re.match(r"^[A-Za-z]:[/\\]", ref):
                    return rewrite(ref)
                if kind.strip().casefold() not in {"file", "파일"}:
                    return ref
                path = value.lstrip()
                return kind + marker + value[:len(value) - len(path)] + rewrite(path) if path else ref

            for row in db.execute(
                """
                SELECT v.artifact_refs_json, v.input_refs_json, v.output_refs_json
                FROM plan_versions v
                JOIN generation_plans p ON p.plan_id = v.plan_id
                WHERE v.version_no < p.version_no
                """
            ):
                refs = _decode(row["artifact_refs_json"], [])
                typed = [*_decode(row["input_refs_json"], []), *_decode(row["output_refs_json"], [])]
                if any(rewrite(ref) != ref for ref in refs) or any(rewrite_typed_ref(ref) != ref for ref in typed):
                    raise ValueError("Cannot rename a folder referenced by a past version; its file paths must remain unchanged.")

            try:
                self.write_json(
                    self.rename_path,
                    {
                        "schema": "almond-workspace-rename",
                        "plan_id": plan_id,
                        "original": original,
                        "destination": destination,
                        "source_existed": source.exists(),
                    },
                )
                if source.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(target)
                for row in db.execute("SELECT plan_id FROM generation_plans").fetchall():
                    current = self.store._read_generation_plan(db, row["plan_id"])
                    if current is None:
                        continue
                    refs = [rewrite(ref) for ref in current["artifact_refs"]]
                    inputs = [rewrite_typed_ref(ref) for ref in current["input_refs"]]
                    outputs = [rewrite_typed_ref(ref) for ref in current["output_refs"]]
                    ver_dir = current["artifact_dir"]
                    new_ver_dir = rewrite(ver_dir) if ver_dir else ""
                    new_plan_dir = destination if current["plan_id"] == plan_id else (
                        rewrite(current["plan_artifact_dir"]) if current["plan_artifact_dir"] else ""
                    )
                    changed = (
                        current["plan_id"] == plan_id
                        or new_plan_dir != current["plan_artifact_dir"]
                        or refs != current["artifact_refs"]
                        or inputs != current["input_refs"]
                        or outputs != current["output_refs"]
                        or new_ver_dir != ver_dir
                    )
                    if changed:
                        db.execute(
                            "UPDATE generation_plans SET artifact_dir = ? WHERE plan_id = ?",
                            (new_plan_dir, current["plan_id"]),
                        )
                        db.execute(
                            """
                            UPDATE plan_versions
                            SET artifact_dir = ?, artifact_refs_json = ?, input_refs_json = ?, output_refs_json = ?
                            WHERE plan_id = ? AND version_no = ?
                            """,
                            (
                                new_ver_dir,
                                _json(refs),
                                _json(inputs),
                                _json(outputs),
                                current["plan_id"],
                                current["version_no"],
                            ),
                        )
                        self.store._touch_generation_plan(db, current["plan_id"])
                db.commit()
            except BaseException:
                db.rollback()
                self.recover()
                raise
        self.rename_path.unlink(missing_ok=True)
        return {"artifact_dir": destination, "previous_artifact_dir": original}


def _complete_cleanup_audit(send) -> dict | None:
    """Best-effort live layout/Named View summary for complete-mode closeout."""
    try:
        raw = send(b'{"type":"get_rhino_context","sections":["layouts","named_views"],"selection_limit":0}')
        ctx = json.loads(raw)
    except Exception:
        return None
    if not isinstance(ctx, dict) or ctx.get("status") != "success":
        return None
    layouts = ctx.get("layouts")
    named_views = ctx.get("named_views")
    layouts = layouts if isinstance(layouts, list) else []
    named_views = named_views if isinstance(named_views, list) else []
    return {
        "layout_count": len(layouts),
        "named_view_count": len(named_views),
        "layout_names": [x.get("name") for x in layouts[:30] if isinstance(x, dict)],
        "named_view_names": [x.get("name") for x in named_views[:30] if isinstance(x, dict)],
    }


def register(mcp, runtime, send):
    def workspace():
        if runtime is None or runtime.workspace is None:
            raise RuntimeError("The project workspace is not connected.")
        return runtime.workspace

    @public_tool(mcp, "plan_03-set_working")
    def set_working(
        plan_id: str,
        mode: Literal["start", "next_version", "complete"] = "start",
        feedback: str = "",
        cleanup_temp: StrictBool = False,
        artifact_name: str = "",
        grounding: str | None = None,
        takeaways: str | None = None,
        design_rationale: str | None = None,
        output_refs: list[str] | None = None,
    ) -> dict:
        try:
            model_path = None
            if cleanup_temp:
                if send is None:
                    raise DocumentConnectionRequired
                model_path = bound_model_path()
            plan = workspace().set_working(
                plan_id,
                mode=mode,
                feedback=feedback,
                artifact_name=artifact_name,
                grounding=grounding,
                takeaways=takeaways,
                design_rationale=design_rationale,
                output_refs=output_refs,
            )
        except DocumentConnectionRequired:
            return {**document_required(), "changed": False, "cleanup_state": "not_started"}
        except Exception as exc:
            return error_payload(str(exc))

        result = {
            "status": "executed",
            "plan_id": plan["plan_id"],
            "version_no": plan["version_no"],
            "plan_artifact_dir": plan["plan_artifact_dir"],
            "artifact_dir": plan["artifact_dir"],
            "working": mode != "complete",
            "title": plan["title"],
            "grounding": plan["grounding"],
            "goal": plan["goal"],
            "feedback": plan["feedback"],
            "plan_status": plan["status"],
        }
        if "previous_version_no" in plan:
            result["previous_version_no"] = plan["previous_version_no"]
        if output_refs and any(ref.lower().endswith(".3dm") for ref in output_refs):
            result["warnings"] = [
                "output_refs에 .3dm 모델 파일이 포함되어 있습니다. output_refs에는 이번 버전 제출 산출물(PDF·검토 도면 등)만 적고, .3dm은 file_name에 등록하세요."
            ]
        if mode == "complete":
            result["next_step_guide"] = (
                "이 Plan에서만 사용했고 더 이상 필요 없는 객체·레이어·레이아웃·Named View를 정리하세요. "
                "최종 기록은 plan_05-get tool로 확인할 수 있습니다."
            )
            result["cleanup_required"] = True
            result["cleanup_checklist"] = [
                "최종 제출 PDF 생성 및 output_refs 확인",
                "다음 Plan에 불필요한 outdated Layout 삭제",
                "탐색용 임시 Named View 삭제",
                "숨긴 스터디 객체·임시 레이어 삭제 후 문서 저장",
            ]
        if model_path is not None:
            try:
                cleanup_temp_layers(send, model_path)
            except CleanupFailure as exc:
                detail = (
                    "the Temp cleanup result is unknown"
                    if exc.state == CLEANUP_UNKNOWN
                    else "Temp cleanup did not complete"
                )
                return {
                    **error_payload(
                        f"The working Plan version was set, but {detail}. Check the Rhino document before continuing.",
                        error_code=TEMP_CLEANUP_FAILED,
                    ),
                    "changed": True,
                    "cleanup_state": exc.state,
                    "requires_reconciliation": True,
                    "plan_id": plan["plan_id"],
                    "version_no": plan["version_no"],
                    "artifact_dir": plan["artifact_dir"],
                    "working": mode != "complete",
                    "next_step_guide": (
                        "Check the Plan with plan_05-get tool and inspect Rhino's Temp tree with "
                        "context_04-get_project_info tool (option=['layer_tree']), or directly in Rhino. "
                        "Resolve Temp before continuing."
                    ),
                }
        if mode == "complete" and send is not None:
            audit = _complete_cleanup_audit(send)
            if audit is not None:
                result["cleanup_audit"] = audit
        return result

    @public_tool(mcp, "plan_09-rename_artifact_folder")
    def rename_artifact_folder(name: str, plan_id: str = "") -> dict:
        return {"status": "success", **workspace().rename(name, plan_id)}
