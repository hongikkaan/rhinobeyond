# 설계 후 문서 Align

설계안이 발전·확정된 뒤 프로젝트 문서(프로그램표·면적표·Knowledge Base·설계 설명 문서·Plan 기록)가 최신 모델과 도면 상태와 어긋나지 않게 동기화하는 절차다.

1. **기준 소스 확정 (Single Source of Truth)**
   - 최신 저장된 `.3dm` 모델, 현행 유효 Layout PDF, 그리고 해당 Plan 버전의 `grounding`·`takeaways`·`design_rationale`·`output_refs`를 기준 소스로 삼는다.
   - 이전 회차의 폐기된 대안이나 superseded 된 수치가 문서에 남아 있지 않은지 대조 범위를 잡는다.
2. **정량·정성 변경 항목 추출**
   - 모델·도면에서 실제로 바뀐 항목(실 구성, 면적·유효폭·레벨, 동선·출입구·계단·앉음단, 재료·구법, 핵심 결정 이유)을 실측값과 함께 정리한다.
   - 모델에서 직접 확인하지 않은 수치는 추정으로 채우지 않고 미확인으로 표기한다.
3. **프로젝트 문서 및 Plan 기록 반영**
   - 프로그램표·면적표·Knowledge Base 문서의 구버전 서술을 최신 설계 기준으로 갱신하고, 변경으로 인해 다른 층·영역에 파급되는 조건이 있으면 함께 기록한다.
   - `plan_12-update` tool 또는 `plan_03-set_working` tool(`mode="next_version"` 또는 `mode="complete"`)로 현재 Plan 버전의 `takeaways`(설계 발전 내용), `design_rationale`(발상·판단 근거), `output_refs`(제출 PDF·도면 경로)를 갱신한다.
4. **잔여 불일치 보고**
   - 문서화 중 발견된 모델·도면 간 불일치나 익환의 결정이 남은 미결 사항은 임의로 메우지 말고 별도 항목으로 보고한다.
