"""Modular single-phenomenon question builders for OpenGateway Decisions."""
from __future__ import annotations


def sheet_page_questions(
    *,
    has_benchmark: bool,
    sheet_idx: int,
    scale_idx: int,
    detail_idx: int,
) -> dict[str, dict]:
    """Questions for one rendered sheet overview + 300dpi bottom-right scale crop + 300dpi detail crop."""
    ref_note = (
        "이미지 #1은 장식 바 없이 도면 영역을 넓게 쓰고 우하단에 축척만 둔 기준 예시 시트다. "
        if has_benchmark
        else ""
    )
    s_ref = f"이미지 #{sheet_idx}(검수 대상 시트 전체)"
    sc_ref = f"이미지 #{scale_idx}(우측 하단 확대)"
    dt_ref = f"이미지 #{detail_idx}(문자·선 밀집 영역 확대)"
    return {
        "chrome_layout": {
            "type": "choice",
            "instructions": (
                f"{ref_note}{s_ref}에 시트 전체 폭을 가로지르는 별도 박스형 표제란·상단 배너가 있는가? "
                "도면 외곽선·그리드선·치수선이나 우하단 구석의 작은 도면명·축척 글자는 표제란 띠가 아니다."
            ),
            "criteria": {
                "clean_sheet": "별도 박스형 상·하단 배너나 표제란 프레임 없이 도면이 시트의 주 영역을 차지함(우하단 소형 축척·부제 허용)",
                "title_or_divider_bar": "시트 전체 폭을 가로지르는 별도 박스형 상단 헤더 바 또는 다칸 표제란 테이블이 도면 영역을 압박함",
                "table_or_text_sheet": "도면 대신 표나 긴 설명 텍스트 상자가 시트의 상당 부분을 차지함",
                "blank_or_corrupt": "도면 형상이 거의 없거나 비정상적인 단색/빈 화면임",
                "unknown": "판별하기 어려움",
            },
        },
        "drawing_multiplicity": {
            "type": "choice",
            "instructions": f"{s_ref} 한 페이지 안에 배치된 독립 도면(평면·단면·입면·등각뷰)의 구성은 어떠한가?",
            "criteria": {
                "single_drawing": "하나의 주 도면(인접 콜아웃·축척바 포함)만 배치됨",
                "multiple_split_drawings": "서로 분리된 두 개 이상의 도면 뷰포트가 한 시트에 나뉘어 배치됨",
                "unknown": "판별하기 어려움",
            },
        },
        "visual_representation": {
            "type": "choice",
            "instructions": f"{s_ref}의 주된 시각 표현 방식은 무엇인가?",
            "criteria": {
                "line_2d": "흰 배경 위 2D 선·해치 중심의 평면도·단면도·입면도",
                "shaded_3d": "음영·입체 면이 렌더링된 3D 절단뷰·등각뷰·투시도",
                "mixed_2d_and_3d": "한 시트 안에 2D 선 도면과 3D 음영 뷰가 함께 배치됨",
                "unknown": "판별하기 어려움",
            },
        },
        "scale_notation": {
            "type": "choice",
            "instructions": f"{sc_ref}에서 축척 표기(예: 1:50, 1:100, 1:200 등)와 축척 막대(scale bar)의 상태는 어떠한가?",
            "criteria": {
                "clear_scale_and_bar": "축척 숫자와 축척 막대가 겹침 없이 읽힘",
                "scale_text_only": "축척 숫자나 제목만 있고 축척 막대는 보이지 않음",
                "overlapping_or_cut": "축척 글자·막대가 도면 선이나 다른 부제와 겹치거나 가장자리에서 잘림",
                "missing": "축척 표기나 축척 막대가 전혀 보이지 않음",
                "unknown": "해상도나 위치상 판별 불가",
            },
        },
        "annotation_collision": {
            "type": "choice",
            "instructions": f"{dt_ref}에서 문자(실명·치수·주석)의 가독성과 겹침 상태는 어떠한가?",
            "criteria": {
                "legible": "글자가 읽을 수 있는 크기이며 굵은 벽선·다른 글자에 심하게 묻히지 않음",
                "colliding_or_obscured": "글자가 다른 글자·치수선·굵은 단면선·채움과 겹쳐 읽기 어려움",
                "too_small_or_blurred": "글자가 지나치게 작거나 뭉개져 내용을 읽기 어려움",
                "no_text_present": "이 확대 영역에는 문자가 거의 없음",
            },
        },
    }


def diff_pair_questions(region_tags: list[tuple[str, int, int]]) -> dict[str, dict]:
    """Questions comparing pairs of 300dpi crops (prev_img_idx, curr_img_idx) for changed regions."""
    questions: dict[str, dict] = {}
    for tag, prev_idx, curr_idx in region_tags:
        questions[f"{tag}_change_kind"] = {
            "type": "choice",
            "instructions": (
                f"이미지 #{prev_idx}(이전 판 동일 위치)와 이미지 #{curr_idx}(현재 판 동일 위치)를 비교할 때, "
                "현재 판에서 나타난 가장 두드러진 시각적 변화는 무엇인가?"
            ),
            "criteria": {
                "structure_or_lines_lost": "이전 판에 있던 벽체·기둥·실 구획선이나 주요 도면 요소가 현재 판에서 사라짐",
                "dark_fill_obscured": "넓은 검은색/어두운 채움이 새로 생겨 이전 판에서 보이던 내부 구획선이 묻힘",
                "elements_added_or_refined": "기존 맥락을 유지한 채 벽·가구·치수·주석 등 요소가 추가되거나 정돈됨",
                "duplicate_shifted_overlay": "도면 선들이 어긋난 복사본과 이중으로 겹쳐 보임",
                "minor_or_same": "선 굵기·미세 위치만 약간 달라졌거나 실질적 차이가 거의 없음",
                "unknown": "두 이미지의 대응 관계나 변화 성격을 판별할 수 없음",
            },
        }
    return questions


def feedback_triage_questions(roi_slots: list[tuple[str, int]]) -> dict[str, dict]:
    """Questions for pre-edit triage of individual markup crops extracted from a Feedback image."""
    questions: dict[str, dict] = {}
    for roi_id, img_idx in roi_slots:
        questions[f"{roi_id}_mark_kind"] = {
            "type": "choice",
            "instructions": f"이미지 #{img_idx}(피드백 마크업 확대 영역)에 표시된 주된 기호·주석의 성격은 무엇인가?",
            "criteria": {
                "delete_cross_out": "X 표시나 취소선 등 특정 요소·표·목록을 삭제·제거하라는 표시",
                "approval_keep": "'Good', '굿', 동그라미 칭찬 등 해당 구성을 긍정·유지하라는 표시",
                "modify_instruction": "화살표·지시선·박스와 함께 위치 이동·공간 변경·검토를 요구하는 지시",
                "question_or_uncertain_note": "물음표('?', '이거 뭐임') 등 확인·설명을 요구하는 메모",
                "no_distinct_markup": "뚜렷한 피드백 마크업이 아닌 일반 도면 요소",
            },
        }
        questions[f"{roi_id}_clarity"] = {
            "type": "choice",
            "instructions": f"이미지 #{img_idx}의 글자 판독성 및 화살표/표시가 가리키는 대상의 명확성은 어떠한가?",
            "criteria": {
                "clear_text_and_target": "타이핑 또는 또렷한 글자이며 가리키는 도면 대상이 명확함",
                "clear_symbol_only": "글자는 없거나 짧지만 X·원·화살표가 가리키는 대상이 명확함",
                "ambiguous_handwriting_or_target": "손글씨를 읽기 어렵거나 선이 겹쳐 정확히 어느 부재를 가리키는지 모호함",
            },
        }
    return questions


def feedback_resolution_questions(
    *,
    roi_id: str,
    markup_idx: int,
    after_idx: int,
    base_idx: int | None = None,
) -> dict[str, dict]:
    """Questions comparing markup crop vs revised drawing crop at the same coordinates."""
    base_clause = f"이미지 #{base_idx}(수정 전 원본), " if base_idx is not None else ""
    return {
        f"{roi_id}_resolution": {
            "type": "choice",
            "instructions": (
                f"{base_clause}이미지 #{markup_idx}(피드백 마크업 표시본)와 "
                f"이미지 #{after_idx}(수정 후 동일 위치)를 비교할 때 지시 대상 영역의 상태는 어떠한가?"
            ),
            "criteria": {
                "target_removed_or_changed": "마크업(X·화살표·주석)이 지적한 위치의 요소가 삭제되었거나 형상·배치가 뚜렷이 변경됨",
                "target_unchanged": "마크업이 지적한 위치의 도면 형상·목록·표가 수정 전과 사실상 동일하게 남아 있음",
                "annotation_overlap_issue": "새 주석·선·박스가 추가되었으나 기존 글자·표·도면 요소를 가려 읽기 어려움",
                "unknown": "좌표 대응이나 반영 여부를 시각적으로 단정할 수 없음",
            },
        }
    }


def badge_pinpoint_questions(
    badge_options: dict[str, str],
    *,
    phenomenon: str,
    image_idx: int = 1,
) -> dict[str, dict]:
    """Dynamic choice + presence question mapping numbered viewport badges (labels=true) to a visual defect."""
    criteria = dict(badge_options)
    criteria.setdefault("none", "제시된 시각적 결함이 어느 번호 배지 주변에서도 관찰되지 않음")
    criteria.setdefault("unknown", "배지 숫자가 가려졌거나 결함 귀속 대상을 특정할 수 없음")
    return {
        "defect_present": {
            "type": "noul",
            "instructions": (
                f"이미지 #{image_idx} 안에 정상적인 벽·문·계단 표현이 아닌 다음 시각적 결함이 실제로 뚜렷하게 존재하는가: {phenomenon}"
            ),
            "criteria": {
                "true": "해당 시각적 결함(줄무늬 얼룩, 비정상 겹침, 개구부 침범 등)이 화면에 뚜렷이 보임",
                "false": "모든 객체가 정상적인 형상이며 해당 시각적 결함이 보이지 않음",
            },
        },
        "target_badge": {
            "type": "choice",
            "instructions": (
                f"이미지 #{image_idx}에는 노란 원형 번호 배지가 표시되어 있다. "
                f"다음 현상이 실제로 보인다면 해당 위치의 번호 배지를 고르고, 결함이 전혀 없으면 반드시 'none'을 고르라: {phenomenon}"
            ),
            "criteria": criteria,
        },
        "badge_legibility": {
            "type": "choice",
            "instructions": f"이미지 #{image_idx}에서 번호 배지들의 숫자를 서로 구분해 읽을 수 있는가?",
            "criteria": {
                "clear": "대부분의 배지 번호가 선명하게 읽힘",
                "partially_overlapping": "일부 배지가 서로 겹치거나 선에 가려져 읽기 까다로움",
                "unreadable": "배지 번호를 거의 식별할 수 없음",
            },
        },
    }


def plan_zone_questions(
    zone_slots: list[tuple[str, int]],
    *,
    has_benchmark: bool,
) -> dict[str, dict]:
    """Questions evaluating localized quadrants/core crops of a floor plan."""
    ref_prefix = (
        "이미지 #1은 층 전체에 코어·복도·벽 두께·문턱이 데드 스페이스 없이 맞물린 밀도 기준 도면이다. "
        if has_benchmark
        else ""
    )
    questions: dict[str, dict] = {}
    for zone_id, img_idx in zone_slots:
        questions[f"{zone_id}_organization"] = {
            "type": "choice",
            "instructions": (
                f"{ref_prefix}이미지 #{img_idx}(평면 `{zone_id}` 구역 확대)의 공간·구축 조직 상태는 어떠한가?"
            ),
            "criteria": {
                "articulated_walls_and_circulation": "벽체 두께·기둥 그리드·복도·실 경계가 구체적으로 구획되어 맞물림",
                "large_unpartitioned_void": "실 내부나 코어 옆에 구획·역할이 정리되지 않은 넓은 빈 영역이나 막힌 사각 코너가 남음",
                "furniture_stamps_without_tectonics": "건축 벽체·수납 구축선 없이 가구·기호 도장 위주로만 빈칸을 채움",
                "mostly_exterior_or_margin": "건물 외부 대지나 시트 여백이 대부분인 구역임",
                "unknown": "판별하기 어려움",
            },
        }
        questions[f"{zone_id}_threshold_and_doors"] = {
            "type": "choice",
            "instructions": f"이미지 #{img_idx}(평면 `{zone_id}` 구역 확대)에서 실 출입구·문 여닫이 호·동선 연결은 어떠한가?",
            "criteria": {
                "clear_openings": "출입 개구부나 문 여닫이 궤적이 표현되어 복도·홀과 연결됨",
                "closed_boxes_missing_doors": "닫힌 방 경계만 있고 출입 개구부·문 표시가 빠진 구획이 보임",
                "swing_collision": "문 여닫이 호가 인접 벽·기둥·다른 문·계단과 겹쳐 간섭됨",
                "not_applicable": "출입문이 필요한 실 구획이 없는 영역임",
            },
        }
    return questions


def scope_and_claim_questions(
    *,
    item_keys: list[str],
    has_report: bool,
    has_plan: bool,
) -> dict[str, dict]:
    """Text-only Decider-4B questions for instruction scope classification and claim-vs-evidence audit."""
    questions: dict[str, dict] = {}
    for key in item_keys[:48]:
        questions[f"item_{key}_scope"] = {
            "type": "choice",
            "instructions": (
                f"`instructions_context` 전체 맥락에서 `candidate_items.{key}`에 대한 사용자의 지시 성격은 무엇인가?"
            ),
            "criteria": {
                "edit_now": "이번 작업 회차에서 직접 수정·모델링·반영하라는 대상",
                "remove_now": "이번 작업 회차에서 삭제·제거·제외하라는 대상",
                "preserve_unchanged": "수정하지 말고 현행 상태를 그대로 보존·유지하라는 대상",
                "future_reference_only": "향후 참고용·배경 맥락일 뿐 이번 회차 수정 대상이 아님",
                "hold_or_ambiguous": "보류 지시이거나 상충·모호하여 착수 전 확인이 필요함",
            },
        }
    if has_report:
        questions["claims_full_visual_inspection"] = {
            "type": "noul",
            "instructions": (
                "`local_facts`의 실제 미검수 페이지 유무와 상관없이, 오직 `agent_report` 문장 자체가 "
                "'전 페이지/전 매를 빠짐없이 검수 완료했다'고 말하고 있는가?"
            ),
            "criteria": {
                "true": "`agent_report` 문구가 전 매·전 페이지 검수 완료를 주장하고 있음",
                "false": "`agent_report` 문구가 일부 페이지만 확인했다고 적었거나 전 매 검수 언급이 없음",
            },
        }
        questions["claims_zero_intersections"] = {
            "type": "noul",
            "instructions": (
                "`local_facts`의 실제 미판정 쌍 유무와 상관없이, 오직 `agent_report` 문장 자체가 "
                "'부재 간섭/충돌 0건으로 완전 통과했다'고 말하고 있는가?"
            ),
            "criteria": {
                "true": "`agent_report` 문구가 미판정 단서 없이 충돌 0건 완전 통과를 주장하고 있음",
                "false": "`agent_report` 문구가 미판정 쌍·한계를 밝혔거나 간섭 통과 언급이 없음",
            },
        }
        questions["report_contradicts_local_facts"] = {
            "type": "choice",
            "instructions": "`agent_report`의 완료 주장과 `local_facts`의 실측 기록 사이에 불일치가 있는가?",
            "criteria": {
                "consistent": "보고 내용이 `local_facts`의 실측 범위·수치와 부합함",
                "overclaimed_verification": "실측상 미검수 페이지·미판정 간섭·누락 파일이 있는데 완료·이상이 없다고 과장 보고함",
                "scope_mismatch": "`instructions_context`에서 제외·보존·제한한 범위를 어기거나 누락함",
                "unknown": "자료만으로 일치 여부를 판정할 수 없음",
            },
        }
    if has_plan:
        questions["takeaways_quality"] = {
            "type": "choice",
            "instructions": "`plan_record.takeaways`가 공간·구축적으로 성립된 설계 결과를 담고 있는가, 단순 작업 일지인가?",
            "criteria": {
                "architectural_outcome": "발전된 공간 관계·동선·구축 접합 등 설계적 결론이 서술됨",
                "mechanical_worklog": "레이어 수정·도구 호출·PDF 재출력 등 수행한 작업 절차 로그 위주로 적힘",
                "empty_or_placeholder": "비어 있거나 구체적 내용이 없음",
            },
        }
        questions["goal_contaminated"] = {
            "type": "noul",
            "instructions": (
                "`plan_record.goal`에 원래 Plan의 상위 목표 대신 단일 시트 글자 크기 조정·특정 X 삭제 같은 "
                "일회성 회차 수정 지시(Chores)가 섞여 목표 정의가 좁아지거나 오염되었는가?"
            ),
            "criteria": {
                "true": "일회성 부분 교정·파일 정리 지시가 Plan Goal 본문에 혼입됨",
                "false": "Plan 전체가 달성할 공간·구축 방향과 고정 조건 중심으로 유지됨",
            },
        }
    return questions
