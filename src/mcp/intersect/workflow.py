"""Review one live overlap, then apply an explicit numbered choice on that pair."""
import base64
import io
import json
import sqlite3
from threading import Lock
from uuid import uuid4

from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent
from PIL import Image

from rhinobeyond.capture.capture_artifacts import save_png
from rhinobeyond.intersect.queries import (
    IDENTICAL_GEOMETRY, handle, incomplete_intersection, intersection_next_cursor,
    intersection_unsupported, partial_intersection, validate_intersection_page,
)
from rhinobeyond.inspect.object_queries import dispatch, object_ids, validate_filters
from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.tool_response import error_payload


REVIEW_VERSION = 3
DUPLICATE_METADATA_CAPABILITY = "intersection_duplicate_metadata"
DUPLICATE = "duplicate"
OVERLAP = "overlap"


def _pair_key(handles):
    return tuple(sorted((entry["object_id"], tuple(entry["path"])) for entry in handles))


def _valid_state(state):
    return isinstance(state, str) and len(state) == 64 and all(c in "0123456789abcdef" for c in state)


def _post_cut_check(response, handles, state, before, geometry_crc):
    recheck = response.get("recheck")
    try:
        rows = recheck["a"], recheck["b"]
        actual = [handle(row["handle"]) for row in rows]
        trim_row = rows[actual.index(handles[1])]
        overlap = recheck["overlap"]
        status = overlap["status"]
        if (response.get("recheck_problem") or not _valid_state(state) or state == before
                or recheck.get("pair_state") != state or _pair_key(actual) != _pair_key(handles)
                or type(trim_row.get("geometry_crc")) is not int or trim_row["geometry_crc"] != geometry_crc
                or status not in ("zero_volume", "positive_volume", "unknown")):
            raise ValueError("Invalid exact-pair recheck.")
        if status != "unknown":
            if any(type(row.get("geometry_crc")) is not int for row in rows):
                raise ValueError("Missing exact-pair geometry CRC.")
            # Report only the verified pair and measurement, not native review state.
            pair = {side: {"handle": identity, "geometry_crc": row["geometry_crc"]}
                    for side, identity, row in zip(("a", "b"), actual, rows)}
            pair["overlap"] = {key: overlap[key] for key in ("status", "volume_model_units3", "method")
                               if overlap.get(key) is not None}
            return pair, None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        error = error_payload("절삭은 적용됐으나 같은 쌍의 재검사를 확인하지 못했습니다.",
                              error_code="intersection_recheck_unconfirmed")
        return None, {**error, "requires_reconciliation": True}
    if overlap.get("failure_code") != "boolean_intersection_null":
        error = error_payload("절삭은 적용됐으나 같은 쌍의 간섭을 판정하지 못했습니다.",
                              error_code="intersection_count_incomplete")
    else:
        error = error_payload("절삭은 적용됐으나 같은 쌍의 재검사에서 교집합을 확인하지 못했습니다.",
                              error_code="intersection_recheck_failed")
    return None, {**error, "failed_pairs": [recheck], "unsupported_objects": []}


def result(value):
    """Deliver a verified comparison PNG and preserve native mutation evidence on error."""
    content = []
    picture = value.pop("image", None)
    if picture is not None and value.get("status") == "success":
        try:
            raw = base64.b64decode(picture["data"], validate=True)
            if not 0 < len(raw) <= 4 * 1024 * 1024 or picture.get("mime_type") != "image/png":
                raise ValueError("Comparison must be a PNG of at most 4 MiB.")
            dimensions = (picture["width"], picture["height"])
            if dimensions != (1280, 504):
                raise ValueError("Unexpected comparison dimensions.")
            with Image.open(io.BytesIO(raw)) as decoded:
                if decoded.format != "PNG" or decoded.size != dimensions:
                    raise ValueError("Comparison PNG does not match its metadata.")
                decoded.load()
            content.append(ImageContent(type="image", data=picture["data"], mimeType="image/png"))
            value["image_file"] = save_png(raw, "inspection")
        except Exception as exc:
            value.update(status="error", error_code="invalid_intersection_image", message=str(exc),
                         requires_reconciliation=value.get("requires_reconciliation", False) or value.get("mutation_applied") is not False)
    serialized = json.dumps(value, ensure_ascii=False)
    content.append(TextContent(type="text", text=serialized))
    return ToolResult(content=content, structured_content=value, is_error=value.get("status") == "error")


class Workflow:
    """State belongs to this worker connection, and is bound to its document path."""
    def __init__(self, send, store):
        self.send = send
        self.store = store
        self.scope = None
        self.pending = None
        self.skipped = set()
        self.number = 0
        self.blocked = False
        self.lock = Lock()

    def execute(self, ids=None, include_block=False, review_id="", choice=None, user_text=None, user_dictionary=None):
        if not self.lock.acquire(blocking=False):
            return result(error_payload("Finish the pending review call first.", error_code="intersection_review_busy"))
        try:
            return self._execute(ids, include_block, review_id, choice, user_text, user_dictionary)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            return result(error_payload(str(exc), error_code="invalid_intersection_review"))
        finally:
            self.lock.release()

    def _execute(self, ids, include_block, review_id, choice, user_text, user_dictionary):
        path = bound_model_path()
        if type(include_block) is not bool or not isinstance(review_id, str):
            raise ValueError("include_block must be boolean and review_id must be a string.")
        if choice is not None and not (type(choice) is int and choice in (0, 1, 2) or choice == "skip"):
            raise ValueError("Use the displayed object number or 'skip'.")
        if user_text is not None:
            if ids is None:
                raise ValueError("Specify user_text only when starting a review with object_ids.")
            validate_filters({"user_text": user_text})
        if user_dictionary is not None:
            if ids is None:
                raise ValueError("Specify user_dictionary only when starting a review with object_ids.")
            user_dictionary = validate_filters({"user_dictionary": user_dictionary})["user_dictionary"]
            json.dumps(user_dictionary, allow_nan=False)
        if ids is not None:
            if choice is not None or review_id:
                raise ValueError("Start with object_ids, or answer a review with review_id and choice; do not mix them.")
            normalized = object_ids(ids, 512, required=True)
            self.scope = (path, normalized, include_block, user_text, user_dictionary)
            self.pending, self.skipped, self.number, self.blocked = None, set(), 0, False
        if self.scope is None or self.scope[0] != path:
            raise ValueError("Start a review with current object_ids in this bound document.")
        if self.blocked:
            raise ValueError("A previous operation has an uncertain outcome. Inspect it before starting a new review; never retry its choice automatically.")
        previous = recheck_error = None
        if choice is not None:
            pending = self.pending
            if pending is None or review_id != pending["review_id"]:
                raise ValueError("Use review_id from the comparison just displayed; this review is no longer pending.")
            valid_choices = (0, 1) if pending["kind"] == DUPLICATE else (1, 2)
            if choice != "skip" and choice not in valid_choices:
                raise ValueError(f"Choose {valid_choices[0]}, {valid_choices[1]} or 'skip' for this comparison.")
            # Consume before dispatch: neither a repeated choice nor a transport timeout can edit twice.
            self.pending = None
            if choice == "skip":
                self.skipped.add(pending["key"])
                previous = {"status": "skipped", "number": pending["number"], "edited": False}
            elif pending["kind"] == DUPLICATE:
                response, previous = self._remove_duplicate(pending, choice)
                if response:
                    return result(response)
            else:
                trim, keep = pending["handles"][choice - 1], pending["handles"][2 - choice]
                if trim["path"]:
                    self.pending = pending
                    return result(error_payload("Choose an ordinary editable solid as the trim target, or choose skip.",
                                                error_code="unsupported_block_subtraction"))
                response = self._native({"type": "intersection_resolve", "keep": keep, "trim": trim,
                                         "pair_state": pending["pair_state"]}, mutates_geometry=True)
                detail = response.get("result")
                if response.get("status") == "success" and (
                    response.get("result_error") or not isinstance(detail, dict) or detail.get("edited") is not True
                    or detail.get("keep_id") != keep["object_id"] or detail.get("trim_id") != trim["object_id"]
                    or type(detail.get("geometry_crc")) is not int
                    or type(detail.get("previous_geometry_crc")) is not int
                    or detail.get("geometry_crc") == detail.get("previous_geometry_crc")
                ):
                    response.update(status="error", error_code="intersection_resolution_unconfirmed",
                                    requires_reconciliation=True, mutation_state="unknown",
                                    geometry_change_possible=True,
                                    message="The edit result is unconfirmed; inspect the target before any retry.")
                if response.get("status") != "success":
                    self.blocked = bool(response.get("requires_reconciliation") or response.get("mutation_state") == "unknown")
                    return result(response)
                state = detail.pop("recheck_pair_state", None)
                previous = {"status": "resolved", "number": pending["number"], "choice": choice, **detail}
                recheck, recheck_error = _post_cut_check(
                    response, (keep, trim), state, pending["pair_state"], detail["geometry_crc"]
                )
                if recheck_error:
                    recheck_error = incomplete_intersection(recheck_error, response)
                else:
                    previous["recheck"] = recheck
        elif review_id:
            raise ValueError("review_id requires the displayed object number or 'skip'.")

        # Every continuation starts from live geometry. A preceding trim invalidates native paging.
        try:
            response = recheck_error or self._advance()
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            response = error_payload(str(exc), error_code="intersection_review_failed")
        if previous is not None:
            response["previous_result"] = previous
        output = result(response)
        if output.is_error:
            self.pending = None  # No numeric decision may follow an undelivered comparison image.
            self.blocked = self.blocked or bool(response.get("requires_reconciliation"))
        return output

    def _remove_duplicate(self, pending, choice):
        remove, keep = pending["handles"][choice], pending["handles"][1 - choice]
        if remove["path"] or keep["path"]:
            self.pending = pending
            return error_payload("완전 중복 제거는 최상위 일반 객체 두 개를 비교할 때만 가능합니다.",
                                 error_code="unsupported_block_duplicate_removal"), None
        if pending["duplicate_state"] is None:
            self.pending = pending
            return {**error_payload("두 객체의 메타데이터를 확인할 수 없습니다. 건너뛰거나 확인 후 다시 비교하세요.",
                                    error_code="stale_duplicate_metadata"),
                    "mutation_state": "not_started", "review_id": pending["review_id"]}, None
        identity = remove["object_id"]
        response = None
        try:
            with self.store().duplicate_refs(self.scope[0], [identity, keep["object_id"]], "remove") as (scenes, registrations):
                response = self._native({"type": "intersection_resolve", "operation": "remove_duplicate",
                                         "trim": remove, "keep": keep, "pair_state": pending["pair_state"],
                                         "duplicate_state": pending["duplicate_state"],
                                         "scene_references": scenes, "registrations": registrations},
                                        mutates_geometry=True)
        except Exception as exc:
            if response is None:
                self.pending = pending
                return error_payload(str(exc), error_code="duplicate_references_unconfirmed"), None
            response.update(status="error", requires_reconciliation=True, mutation_state="unknown",
                            error_code="duplicate_removal_unconfirmed", message=str(exc))
        detail = response.get("result")
        if response.get("status") == "success" and (
                response.get("result_error") or not isinstance(detail, dict) or detail.get("edited") is not True
                or detail.get("removed_id") != identity or detail.get("keep_id") != keep["object_id"]):
            response.update(status="error", error_code="duplicate_removal_unconfirmed",
                            requires_reconciliation=True, mutation_state="unknown", geometry_change_possible=True,
                            message="제거 결과를 확인하지 못했습니다. 다시 선택하기 전에 두 객체를 확인하세요.")
        if response.get("status") != "success":
            self.blocked = bool(response.get("requires_reconciliation") or response.get("mutation_state") == "unknown")
            if not self.blocked and response.get("error_code") in (
                    "duplicate_referenced", "duplicate_target_protected", "unsupported_intersection_review"):
                self.pending = pending
                response["review_id"] = pending["review_id"]
            return response, None

        path, ids, *options = self.scope
        self.scope = (path, [item for item in ids if item != identity], *options)
        return None, {"status": "removed", "number": pending["number"], "choice": choice, **detail}

    def _native(self, payload, mutates_geometry=False):
        dispatched = False
        try:
            # The new capability gates both image review and stateless live subtraction.
            observed = json.loads(self.send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
            version = observed.get("capabilities", {}).get("intersection_review")
            if observed.get("status") != "success" or type(version) is not int or version != REVIEW_VERSION:
                return error_payload(f"Load the matching Bridge with intersection_review={REVIEW_VERSION}.",
                                     error_code="unsupported_intersection_review")
            if payload.get("operation") == "remove_duplicate":
                capability = observed["capabilities"].get(DUPLICATE_METADATA_CAPABILITY)
                if type(capability) is not int or capability != 1:
                    return error_payload(f"Load a Bridge with {DUPLICATE_METADATA_CAPABILITY}=1 before removing duplicates.",
                                         error_code="unsupported_intersection_review")
            for key in ("user_text", "user_dictionary"):
                capability = f"intersection_{key}"
                if key in payload and observed["capabilities"].get(capability) != 1:
                    return error_payload(f"Load a Bridge with {capability}=1.", error_code="unsupported_intersection_review")
            payload["expected_model_path"] = self.scope[0]
            dispatched = True
            value = json.loads(self.send(json.dumps(payload).encode("utf-8")))
            if not isinstance(value, dict):
                raise ValueError("Invalid native review response.")
            if value.get("status") not in ("success", "error"):
                # ScriptExecutor reports runtime_error after execution/Undo failures.
                # Preserve its diagnostic body and fence uncertain screen/geometry changes.
                native_status = value.get("status")
                value.update(status="error", native_status=native_status,
                             requires_reconciliation=True, mutation_state="unknown",
                             geometry_change_possible=mutates_geometry)
                value.setdefault("error_code", "intersection_review_runtime_error")
                value.setdefault("message", "The native result is unconfirmed; inspect it before continuing.")
            return value
        except Exception as exc:
            return {**error_payload(str(exc), error_code="intersection_review_transport_error"),
                    "requires_reconciliation": dispatched, "mutation_state": "unknown" if dispatched else "not_started",
                    "geometry_change_possible": dispatched and mutates_geometry}

    def _advance(self):
        path, ids, include_block, user_text, user_dictionary = self.scope
        cursor, seen = "", set()
        offset, scope_state, unsupported = 0, None, []
        # A continuation rechecks live geometry. Only this scan can leave pairs unassessed.
        unassessed = set()
        # Native code stops at the first reviewable pair in its bounded candidate order.
        for _ in range(20001):
            try:
                page = json.loads(dispatch(self.send, {"type": "get_object_intersections", "object_ids": ids,
                    "include_blocks": include_block, "max_pairs": 64, "cursor": cursor,
                    "stop_at_first_positive": True}, path,
                    required_version=REVIEW_VERSION, capability_name="intersection_review"))
            except Exception as exc:
                return incomplete_intersection(error_payload(str(exc), error_code="intersection_review_query_failed"))
            try:
                error = validate_intersection_page(page)
                if error:
                    return error
                next_cursor = intersection_next_cursor(page, seen, offset, scope_state)
                if scope_state is None:
                    scope_state = page["scope_state"]
                    unsupported = intersection_unsupported(page, include_block)
                offset += len(page["pairs"])
                if offset > 20000:
                    raise ValueError("Intersection review exceeded the 20000-candidate bound.")
            except (TypeError, ValueError, AttributeError, KeyError) as exc:
                return incomplete_intersection(error_payload(str(exc), error_code="intersection_review_failed"), page)
            pairs = page["pairs"]
            for pair in pairs:
                status = pair.get("overlap", {}).get("status")
                if status == "zero_volume":
                    continue
                try:
                    handles = [handle(pair[side]["handle"]) for side in ("a", "b")]
                except (TypeError, ValueError, AttributeError, KeyError) as exc:
                    error = error_payload(str(exc), error_code="intersection_review_failed")
                    return incomplete_intersection({**error, "failed_pairs": [pair], "unsupported_objects": []}, page)
                key = _pair_key(handles)
                if status == "unknown":
                    unassessed.add(key)
                    continue
                if key in self.skipped:
                    continue
                state = pair.get("pair_state")
                if not _valid_state(state):
                    error = error_payload("Query omitted the current pair geometry state.",
                                          error_code="invalid_intersection_comparison")
                    return incomplete_intersection({**error, "failed_pairs": [pair], "unsupported_objects": []}, page)
                kind = DUPLICATE if status == IDENTICAL_GEOMETRY else OVERLAP
                request = {"type": "intersection_review", "a": handles[0], "b": handles[1], "pair_state": state}
                if kind == DUPLICATE:
                    roots = list(dict.fromkeys(entry["object_id"] for entry in handles if not entry["path"]))
                    try:
                        with self.store().duplicate_refs(path, roots, "review") as (scenes, registrations):
                            request.update(scene_references=scenes, registrations=registrations)
                    except (sqlite3.Error, OSError) as exc:
                        return error_payload(str(exc), error_code="duplicate_references_unconfirmed")
                if user_text:
                    request["user_text"] = user_text
                if user_dictionary:
                    request["user_dictionary"] = user_dictionary
                review = self._native(request)
                if review.get("status") == "success" and review.get("filtered_out") is True:
                    continue
                if review.get("status") != "success":
                    self.blocked = bool(review.get("requires_reconciliation"))
                    return review
                objects = review.get("objects")
                has_duplicate_state = "duplicate_state" in review
                duplicate_state = review.pop("duplicate_state", None)
                try:
                    if not isinstance(objects, list) or len(objects) != 2 or not isinstance(review.get("image"), dict):
                        raise ValueError("Comparison omitted its image or numbered objects.")
                    expected = [0, 1] if kind == DUPLICATE else [1, 2]
                    if [v.get("number") for v in objects] != expected or [handle(v.get("handle")) for v in objects] != handles:
                        raise ValueError("Comparison object identities differ from the queried pair.")
                    if review.get("pair_kind") != kind:
                        raise ValueError("Comparison kind differs from the queried pair.")
                    if kind == DUPLICATE and (not has_duplicate_state or
                                              (duplicate_state is not None and not _valid_state(duplicate_state))):
                        raise ValueError("Duplicate comparison omitted its current metadata state.")
                    if review.pop("pair_state", None) != state:
                        raise ValueError("Comparison geometry differs from the queried pair.")
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    review.update(status="error", error_code="invalid_intersection_comparison", message=str(exc),
                                  requires_reconciliation=True)
                    self.blocked = True
                    return review
                self.number += 1
                identity = uuid4().hex
                self.pending = {"review_id": identity, "number": self.number, "handles": handles,
                                "key": key, "pair_state": state, "kind": kind}
                if kind == DUPLICATE:
                    self.pending["duplicate_state"] = duplicate_state
                review.update(state="awaiting_choice", review_id=identity, number=self.number)
                return review
            if next_cursor is None:
                self.pending = None
                response = {"status": "success", "state": "completed", "skipped_pairs": len(self.skipped),
                            "message": "현재 범위와 조건에서 검토할 확인된 겹침이 더 없습니다."}
                return partial_intersection(response, page, len(unassessed), unsupported)
            seen.add(next_cursor)
            cursor = next_cursor
        return incomplete_intersection(error_payload("Intersection review exceeded the candidate bound.",
                                                     error_code="intersection_review_failed"), page)
