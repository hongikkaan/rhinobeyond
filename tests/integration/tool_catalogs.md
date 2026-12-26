# 현행 툴 선언

beyond와 RhinoTerminal의 `tools/list`에서 읽은 설명과 입출력 스키마다. 공통 값은 한 번만 표시한다. 각 해시는 도구를 이름순으로 정렬하고 객체 키를 정렬한 뒤, 공백과 유니코드 이스케이프 없이 UTF-8 JSON으로 직렬화한 전체 배열에서 계산한다.

- beyond 도구 83개, 선언 SHA-256 `a9d29b21cf76b99db9a20dbf0e50a9e65b9afa4549fc92892145025aabb7b385`
- RhinoTerminal 도구 78개, 선언 SHA-256 `92e7ab1e132b7d1efaf791c5ad8eeb493eaec2657b82d441ba82631bcfb099ff`

### 1. analysis_01-list_design_codes

**beyond · RhinoTerminal**

```txt
구조 해석의 설계기준 프로필 조회. 프로필 ID는 해석·시각화의 design_code에 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "parameters",
              "source",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "기본은 요약. 수치와 조합식은 `parameters`로 요청."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "parameters",
              "source",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "기본은 요약. 수치와 조합식은 `parameters`로 요청."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "default": {
      "type": "string"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "problems": {
      "description": "로딩 중 거절된 사용자 프로필의 문제.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "profiles": {
      "items": {
        "properties": {
          "basis": {
            "type": "string"
          },
          "deflection_limit_ratio": {
            "description": "허용 처짐 L/n의 n.",
            "type": "number"
          },
          "id": {
            "description": "구조 해석·시각화의 `design_code`에 전달.",
            "type": "string"
          },
          "imposed_floor_kn_m2": {
            "additionalProperties": {
              "type": "number"
            },
            "description": "용도별 권장 활하중.",
            "type": "object"
          },
          "name": {
            "type": "string"
          },
          "uls_default": {
            "type": "string"
          },
          "uls_expression": {
            "type": "string"
          },
          "unverified": {
            "description": "확인되지 않은 프로필 항목. 빈 배열이면 모든 항목을 확인했다.",
            "items": {
              "type": "string"
            },
            "type": "array"
          }
        },
        "required": [
          "id",
          "unverified"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "user_dir": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 2. analysis_02-validate_structure

**beyond · RhinoTerminal**

```txt
Rhino 구조 형상을 해석하고 설계기준을 검토한다. Native 해석은 요청한 GUID 중 누락되거나 처리할 수 없는 객체가 있으면 계산 전에 GUID와 사유를 반환한다. 완료 결과는 처짐·내력 등의 항목별 판정과 근거를 구분한다. 실제 엔진과 적용 입력은 실행 이력에 기록한다.

`message` 첫 줄에서 요청한 엔진, 실제 계산 방법, 판정을 구분한다. `status`가 `error` 또는 `unavailable`이면 미산출·미판정으로 표시하고 초기 `results.analysis_method`는 반환하지 않는다. Native가 불안정을 판정한 경우에는 처짐 수치가 없어도 실제 방법(`native`)과 실패 판정을 유지한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_loads": {
      "description": "native에서 배치 자산의 자중·내용물·재실자 하중 추가. 다른 하중과 중복을 피한다.",
      "type": "boolean"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "connections": {
      "description": "기본 rigid. simple은 보 강축·가새 양축의 단부 휨을 해제하고 동축 부재·기둥의 연속성을 유지.\n곡선 User Text의 release(pinned, pinned_start, pinned_end, rigid)가 우선.",
      "enum": [
        "rigid",
        "simple"
      ],
      "type": "string"
    },
    "design_basis": {
      "description": "기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.",
      "enum": [
        "en1990",
        "unfactored"
      ],
      "type": "string"
    },
    "design_code": {
      "description": "analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.",
      "type": "string"
    },
    "detail": {
      "description": "네이티브 결과에 부재별 단면력·사용률·처짐과 지점 반력 포함.",
      "type": "boolean"
    },
    "engine": {
      "description": "기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.\nkaramba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.",
      "enum": [
        "auto",
        "native",
        "karamba"
      ],
      "type": "string"
    },
    "fabrication": {
      "description": "강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).",
      "enum": [
        "cold_formed",
        "hot_finished"
      ],
      "type": "string"
    },
    "fixed_supports": {
      "default": true,
      "description": "true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true",
      "type": "boolean"
    },
    "floor_dead_kn_m2": {
      "description": "바닥 구성층·마감의 추가 고정하중. 기본값 0.",
      "type": "number"
    },
    "floor_load_kn_m2": {
      "description": "native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.\n가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.",
      "type": "number"
    },
    "guids": {
      "description": "현재 Rhino 문서의 해석 대상 객체 GUID.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "load_kn": {
      "description": "전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.",
      "type": "number"
    },
    "material": {
      "default": "Steel",
      "description": "\"Steel\", \"S235\", \"S355\", \"Concrete\", \"C30/37\", \"Wood\", \"Timber\", \"C24\", \"Aluminium\", \"Aluminum\", \"AlMgSi\". · 기본값 \"Steel\"",
      "enum": [
        "Steel",
        "S235",
        "S355",
        "Concrete",
        "C30/37",
        "Wood",
        "Timber",
        "C24",
        "Aluminium",
        "Aluminum",
        "AlMgSi"
      ],
      "type": "string"
    },
    "self_weight": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "span_m": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "여러 절점으로 분할한 부재의 처짐 검토용 전체 경간."
    },
    "stability": {
      "description": "기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.\noff는 초기 불완전성을 생략하는 1차 해석.",
      "enum": [
        "auto",
        "off"
      ],
      "type": "string"
    },
    "structure_type": {
      "description": "beam(기본), truss, shell, frame, canopy, gridshell, membrane, highrise.",
      "enum": [
        "beam",
        "frame",
        "truss",
        "shell",
        "canopy",
        "gridshell",
        "membrane",
        "highrise"
      ],
      "type": "string"
    },
    "uls_combination": {
      "anyOf": [
        {
          "enum": [
            "6.10",
            "6.10ab"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고."
    }
  },
  "required": [
    "connection_id",
    "guids"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_loads": {
      "description": "native에서 배치 자산의 자중·내용물·재실자 하중 추가. 다른 하중과 중복을 피한다.",
      "type": "boolean"
    },
    "connections": {
      "description": "기본 rigid. simple은 보 강축·가새 양축의 단부 휨을 해제하고 동축 부재·기둥의 연속성을 유지.\n곡선 User Text의 release(pinned, pinned_start, pinned_end, rigid)가 우선.",
      "enum": [
        "rigid",
        "simple"
      ],
      "type": "string"
    },
    "design_basis": {
      "description": "기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.",
      "enum": [
        "en1990",
        "unfactored"
      ],
      "type": "string"
    },
    "design_code": {
      "description": "analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.",
      "type": "string"
    },
    "detail": {
      "description": "네이티브 결과에 부재별 단면력·사용률·처짐과 지점 반력 포함.",
      "type": "boolean"
    },
    "engine": {
      "description": "기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.\nkaramba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.",
      "enum": [
        "auto",
        "native",
        "karamba"
      ],
      "type": "string"
    },
    "fabrication": {
      "description": "강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).",
      "enum": [
        "cold_formed",
        "hot_finished"
      ],
      "type": "string"
    },
    "fixed_supports": {
      "default": true,
      "description": "true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true",
      "type": "boolean"
    },
    "floor_dead_kn_m2": {
      "description": "바닥 구성층·마감의 추가 고정하중. 기본값 0.",
      "type": "number"
    },
    "floor_load_kn_m2": {
      "description": "native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.\n가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.",
      "type": "number"
    },
    "guids": {
      "description": "현재 Rhino 문서의 해석 대상 객체 GUID.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "load_kn": {
      "description": "전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.",
      "type": "number"
    },
    "material": {
      "default": "Steel",
      "description": "\"Steel\", \"S235\", \"S355\", \"Concrete\", \"C30/37\", \"Wood\", \"Timber\", \"C24\", \"Aluminium\", \"Aluminum\", \"AlMgSi\". · 기본값 \"Steel\"",
      "enum": [
        "Steel",
        "S235",
        "S355",
        "Concrete",
        "C30/37",
        "Wood",
        "Timber",
        "C24",
        "Aluminium",
        "Aluminum",
        "AlMgSi"
      ],
      "type": "string"
    },
    "self_weight": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "span_m": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "여러 절점으로 분할한 부재의 처짐 검토용 전체 경간."
    },
    "stability": {
      "description": "기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.\noff는 초기 불완전성을 생략하는 1차 해석.",
      "enum": [
        "auto",
        "off"
      ],
      "type": "string"
    },
    "structure_type": {
      "description": "beam(기본), truss, shell, frame, canopy, gridshell, membrane, highrise.",
      "enum": [
        "beam",
        "frame",
        "truss",
        "shell",
        "canopy",
        "gridshell",
        "membrane",
        "highrise"
      ],
      "type": "string"
    },
    "uls_combination": {
      "anyOf": [
        {
          "enum": [
            "6.10",
            "6.10ab"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고."
    }
  },
  "required": [
    "guids"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "assumptions": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "checks": {
      "items": {
        "properties": {
          "id": {
            "type": "string"
          },
          "limit": {
            "type": "number"
          },
          "reason": {
            "type": "string"
          },
          "status": {
            "enum": [
              "pass",
              "fail",
              "unreviewed",
              "not_applicable"
            ],
            "type": "string"
          },
          "unit": {
            "type": "string"
          },
          "value": {
            "type": "number"
          }
        },
        "required": [
          "id",
          "status",
          "reason"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "confidence": {
      "type": "string"
    },
    "counts": {
      "properties": {
        "input_objects": {
          "description": "요청 객체, 해석 부재, 지점, 분할된 solver 요소를 따로 집계한다.",
          "type": "integer"
        },
        "members": {
          "type": "integer"
        },
        "solver_elements": {
          "type": "integer"
        },
        "supports": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "design_code": {
      "properties": {
        "id": {
          "type": "string"
        },
        "unverified": {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "execution_status": {
      "enum": [
        "completed",
        "failed"
      ],
      "type": "string"
    },
    "invalid_objects": {
      "items": {
        "properties": {
          "guid": {
            "type": "string"
          },
          "message": {
            "type": "string"
          },
          "reason": {
            "type": "string"
          }
        },
        "required": [
          "guid",
          "reason",
          "message"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "members": {
      "description": "native에서 `detail: true`일 때 부재별 상세 검토.",
      "items": {
        "properties": {
          "buckling_curves": {
            "anyOf": [
              {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              {
                "type": "null"
              }
            ]
          },
          "buckling_length_m": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "buckling_utilization": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "chi": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "chi_y": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "chi_z": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "cm_y": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "cm_z": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "cross_section_utilization": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "deflection_mm": {
            "type": "number"
          },
          "deflection_ratio": {
            "anyOf": [
              {
                "type": "integer"
              },
              {
                "type": "null"
              }
            ]
          },
          "elements": {
            "type": "integer"
          },
          "end_m": {
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          },
          "eq_6_61": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "eq_6_62": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "governing_check": {
            "type": "string"
          },
          "governing_combination": {
            "type": "string"
          },
          "id": {
            "type": "string"
          },
          "kyy": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "kzz": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "lambda_y": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "lambda_z": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "layer": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "length_m": {
            "type": "number"
          },
          "m_max_knm": {
            "type": "number"
          },
          "material": {
            "type": "string"
          },
          "max_displacement_mm": {
            "type": "number"
          },
          "max_stress_mpa": {
            "type": "number"
          },
          "moduli": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "n_compression_kn": {
            "type": "number"
          },
          "n_tension_kn": {
            "type": "number"
          },
          "pinned_ends": {
            "properties": {
              "end": {
                "type": "boolean"
              },
              "start": {
                "type": "boolean"
              }
            },
            "type": "object"
          },
          "role": {
            "type": "string"
          },
          "section": {
            "type": "string"
          },
          "section_class": {
            "anyOf": [
              {
                "type": "integer"
              },
              {
                "type": "null"
              }
            ]
          },
          "slenderness": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          },
          "source_guids": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "start_m": {
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          },
          "status": {
            "type": "string"
          },
          "t_max_knm": {
            "type": "number"
          },
          "utilization": {
            "type": "number"
          },
          "v_max_kn": {
            "type": "number"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "passed": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "indicative 해석에서는 판정이 없을 수 있음(null). 구조 안전 인증은 별도."
    },
    "results": {
      "properties": {
        "analysis_method": {
          "type": "string"
        },
        "deflection_limit_mm": {
          "type": "number"
        },
        "max_deflection_mm": {
          "type": "number"
        },
        "per_element_utilization": {
          "items": {
            "properties": {
              "combination": {
                "description": "부재 판정을 지배한 하중 조합.",
                "type": "string"
              },
              "source_guids": {
                "description": "analysis_03-visualize_structure tool의 display_guids에 재사용.",
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "utilization": {
                "type": "number"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "span_m": {
          "type": "number"
        },
        "utilization_ratio": {
          "type": "number"
        }
      },
      "type": "object"
    },
    "review_status": {
      "description": "적용 대상인 내력을 확인할 수 있어야 다른 필수 검사와 함께 완전 통과를 부여한다.\n필수 항목 실패가 우선한다. 통과와 미검토가 함께 있으면 일부 통과다. 적용 제외는 집계에서 뺀다.",
      "enum": [
        "pass",
        "fail",
        "partial_pass",
        "unreviewed"
      ],
      "type": "string"
    },
    "run_id": {
      "description": "저장에 성공한 실행의 ID. analysis_04-export_structural_report tool에 전달.",
      "type": "integer"
    },
    "status": {
      "type": "string"
    },
    "supports": {
      "items": {
        "properties": {
          "node": {
            "type": "integer"
          },
          "position_m": {
            "items": {
              "type": "number"
            },
            "type": "array"
          },
          "restraint": {
            "type": "string"
          },
          "sls": {
            "additionalProperties": {
              "type": "number"
            },
            "type": "object"
          },
          "uls": {
            "additionalProperties": {
              "additionalProperties": {
                "type": "number"
              },
              "type": "object"
            },
            "type": "object"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "worst_member_guids": {
      "description": "사용률 상위 최대 5개. 시각화의 `display_guids`에 전달.",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 3. analysis_03-visualize_structure

**beyond · RhinoTerminal**

```txt
구조 해석의 임시 뷰포트 오버레이를 표시한다. `guids`로 현재 모델을 해석하거나 `run_id`로 저장된 native 검증 결과를 재현한다. `reanalyze: false`는 현재 오버레이의 표시만 갱신하고 `clear: true`는 제거한다.
`engine: "auto"`에서 셸 때문에 Karamba로 전환해야 하지만 바닥 활하중·고정하중 또는 자산 하중을 적용할 수 없으면 `unsupported_shell_loads` 오류를 반환하고 기존 오버레이를 교체하지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_loads": {
      "description": "native에서 배치 자산의 자중·내용물·재실자 하중 추가. 다른 하중과 중복을 피한다.",
      "type": "boolean"
    },
    "beam_diameter_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "원형 부재의 외경."
    },
    "beam_wall_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "외경을 지정했을 때 기본 두께는 외경의 1/20."
    },
    "clear": {
      "type": "boolean"
    },
    "color_by": {
      "default": "displacement",
      "description": "\"displacement\" 또는 \"utilization\". · 기본값 \"displacement\"",
      "enum": [
        "displacement",
        "utilization"
      ],
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "connections": {
      "description": "기본 rigid. simple은 보 강축·가새 양축의 단부 휨을 해제하고 동축 부재·기둥의 연속성을 유지.\n곡선 User Text의 release(pinned, pinned_start, pinned_end, rigid)가 우선.",
      "enum": [
        "rigid",
        "simple"
      ],
      "type": "string"
    },
    "deflection_limit_ratio": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "L/n의 n. 생략하면 설계기준 한계 사용."
    },
    "design_basis": {
      "description": "기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.",
      "enum": [
        "en1990",
        "unfactored"
      ],
      "type": "string"
    },
    "design_code": {
      "description": "analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.",
      "type": "string"
    },
    "display_guids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "오버레이 대상 부재만 지정. 해석에는 `guids` 전체 사용."
    },
    "engine": {
      "description": "기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.\nkaramba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.",
      "enum": [
        "auto",
        "native",
        "karamba"
      ],
      "type": "string"
    },
    "fabrication": {
      "description": "강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).",
      "enum": [
        "cold_formed",
        "hot_finished"
      ],
      "type": "string"
    },
    "fixed_supports": {
      "default": true,
      "description": "true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true",
      "type": "boolean"
    },
    "floor_dead_kn_m2": {
      "description": "바닥 구성층·마감의 추가 고정하중. 기본값 0.",
      "type": "number"
    },
    "floor_load_kn_m2": {
      "description": "native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.\n가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.",
      "type": "number"
    },
    "guids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 모델을 새로 해석할 때 필수. 축선 곡선과 지점 점 GUID. 지점 점이 없으면 최하단 절점을 사용한다."
    },
    "load_kn": {
      "description": "전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.",
      "type": "number"
    },
    "material": {
      "default": "Steel",
      "description": "\"Steel\", \"S235\", \"S355\", \"Concrete\", \"C30/37\", \"Wood\", \"Timber\", \"C24\", \"Aluminium\", \"Aluminum\", \"AlMgSi\". · 기본값 \"Steel\"",
      "enum": [
        "Steel",
        "S235",
        "S355",
        "Concrete",
        "C30/37",
        "Wood",
        "Timber",
        "C24",
        "Aluminium",
        "Aluminum",
        "AlMgSi"
      ],
      "type": "string"
    },
    "physics": {
      "description": "false면 변형 없이 표시. 기본값 true.",
      "type": "boolean"
    },
    "reanalyze": {
      "description": "false면 이 세션이 표시한 현재 오버레이의 배율·색상 등을 갱신한다. 새 해석과 형상 조회를 생략하며 오버레이가 교체되었으면 오류. 기본값 true.",
      "type": "boolean"
    },
    "reveal": {
      "default": 1,
      "description": "표시할 부재 비율 0..1. 단계별 시공 재생에 사용. · 기본값 1.0",
      "type": "number"
    },
    "run_id": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "analysis_02-validate_structure tool의 native 실행 ID. 보관 형상과 결과를 사용한다. 원본 모델 경로를 기록하지 않은 과거 실행은 경고를 표시한다. guids, clear: true, reanalyze: false와 함께 사용할 수 없다."
    },
    "scale": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "변형 표시 배율. null은 경간의 약 6%로 자동 조정한다. 생략하면 새 표시에서는 자동, 갱신에서는 현재 배율을 유지한다."
    },
    "self_weight": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "span_m": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "여러 절점으로 분할한 부재의 처짐 검토용 전체 경간."
    },
    "stability": {
      "description": "기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.\noff는 초기 불완전성을 생략하는 1차 해석.",
      "enum": [
        "auto",
        "off"
      ],
      "type": "string"
    },
    "title": {
      "type": "string"
    },
    "uls_combination": {
      "anyOf": [
        {
          "enum": [
            "6.10",
            "6.10ab"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고."
    },
    "view": {
      "description": "deflection은 처짐, buckling은 native 해석의 첫 ULS 조합에 대한 좌굴 모드와 alpha_cr을 표시한다. 저장 실행의 좌굴 표시에는 해당 조합의 기록된 alpha_cr이 필요하다.",
      "enum": [
        "deflection",
        "buckling"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_loads": {
      "description": "native에서 배치 자산의 자중·내용물·재실자 하중 추가. 다른 하중과 중복을 피한다.",
      "type": "boolean"
    },
    "beam_diameter_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "원형 부재의 외경."
    },
    "beam_wall_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "외경을 지정했을 때 기본 두께는 외경의 1/20."
    },
    "clear": {
      "type": "boolean"
    },
    "color_by": {
      "default": "displacement",
      "description": "\"displacement\" 또는 \"utilization\". · 기본값 \"displacement\"",
      "enum": [
        "displacement",
        "utilization"
      ],
      "type": "string"
    },
    "connections": {
      "description": "기본 rigid. simple은 보 강축·가새 양축의 단부 휨을 해제하고 동축 부재·기둥의 연속성을 유지.\n곡선 User Text의 release(pinned, pinned_start, pinned_end, rigid)가 우선.",
      "enum": [
        "rigid",
        "simple"
      ],
      "type": "string"
    },
    "deflection_limit_ratio": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "L/n의 n. 생략하면 설계기준 한계 사용."
    },
    "design_basis": {
      "description": "기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.",
      "enum": [
        "en1990",
        "unfactored"
      ],
      "type": "string"
    },
    "design_code": {
      "description": "analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.",
      "type": "string"
    },
    "display_guids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "오버레이 대상 부재만 지정. 해석에는 `guids` 전체 사용."
    },
    "engine": {
      "description": "기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.\nkaramba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.",
      "enum": [
        "auto",
        "native",
        "karamba"
      ],
      "type": "string"
    },
    "fabrication": {
      "description": "강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).",
      "enum": [
        "cold_formed",
        "hot_finished"
      ],
      "type": "string"
    },
    "fixed_supports": {
      "default": true,
      "description": "true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true",
      "type": "boolean"
    },
    "floor_dead_kn_m2": {
      "description": "바닥 구성층·마감의 추가 고정하중. 기본값 0.",
      "type": "number"
    },
    "floor_load_kn_m2": {
      "description": "native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.\n가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.",
      "type": "number"
    },
    "guids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 모델을 새로 해석할 때 필수. 축선 곡선과 지점 점 GUID. 지점 점이 없으면 최하단 절점을 사용한다."
    },
    "load_kn": {
      "description": "전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.",
      "type": "number"
    },
    "material": {
      "default": "Steel",
      "description": "\"Steel\", \"S235\", \"S355\", \"Concrete\", \"C30/37\", \"Wood\", \"Timber\", \"C24\", \"Aluminium\", \"Aluminum\", \"AlMgSi\". · 기본값 \"Steel\"",
      "enum": [
        "Steel",
        "S235",
        "S355",
        "Concrete",
        "C30/37",
        "Wood",
        "Timber",
        "C24",
        "Aluminium",
        "Aluminum",
        "AlMgSi"
      ],
      "type": "string"
    },
    "physics": {
      "description": "false면 변형 없이 표시. 기본값 true.",
      "type": "boolean"
    },
    "reanalyze": {
      "description": "false면 이 세션이 표시한 현재 오버레이의 배율·색상 등을 갱신한다. 새 해석과 형상 조회를 생략하며 오버레이가 교체되었으면 오류. 기본값 true.",
      "type": "boolean"
    },
    "reveal": {
      "default": 1,
      "description": "표시할 부재 비율 0..1. 단계별 시공 재생에 사용. · 기본값 1.0",
      "type": "number"
    },
    "run_id": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "analysis_02-validate_structure tool의 native 실행 ID. 보관 형상과 결과를 사용한다. 원본 모델 경로를 기록하지 않은 과거 실행은 경고를 표시한다. guids, clear: true, reanalyze: false와 함께 사용할 수 없다."
    },
    "scale": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "변형 표시 배율. null은 경간의 약 6%로 자동 조정한다. 생략하면 새 표시에서는 자동, 갱신에서는 현재 배율을 유지한다."
    },
    "self_weight": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "span_m": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "여러 절점으로 분할한 부재의 처짐 검토용 전체 경간."
    },
    "stability": {
      "description": "기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.\noff는 초기 불완전성을 생략하는 1차 해석.",
      "enum": [
        "auto",
        "off"
      ],
      "type": "string"
    },
    "title": {
      "type": "string"
    },
    "uls_combination": {
      "anyOf": [
        {
          "enum": [
            "6.10",
            "6.10ab"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고."
    },
    "view": {
      "description": "deflection은 처짐, buckling은 native 해석의 첫 ULS 조합에 대한 좌굴 모드와 alpha_cr을 표시한다. 저장 실행의 좌굴 표시에는 해당 조합의 기록된 alpha_cr이 필요하다.",
      "enum": [
        "deflection",
        "buckling"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "analysis_method": {
      "type": "string"
    },
    "buckling": {
      "properties": {
        "alpha_cr": {
          "type": "number"
        },
        "combination": {
          "type": "string"
        }
      },
      "required": [
        "alpha_cr"
      ],
      "type": "object"
    },
    "checks": {
      "items": {
        "properties": {
          "id": {
            "type": "string"
          },
          "limit": {
            "type": "number"
          },
          "reason": {
            "type": "string"
          },
          "status": {
            "enum": [
              "pass",
              "fail",
              "unreviewed",
              "not_applicable"
            ],
            "type": "string"
          },
          "unit": {
            "type": "string"
          },
          "value": {
            "type": "number"
          }
        },
        "required": [
          "id",
          "status",
          "reason"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "counts": {
      "properties": {
        "input_objects": {
          "description": "요청 객체, 해석 부재, 지점, 분할된 solver 요소를 따로 집계한다.",
          "type": "integer"
        },
        "members": {
          "type": "integer"
        },
        "solver_elements": {
          "type": "integer"
        },
        "supports": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "deflection_limit_mm": {
      "type": "number"
    },
    "elements": {
      "items": {
        "properties": {
          "max_displacement_mm": {
            "type": "number"
          },
          "source_guids": {
            "description": "display_guids 또는 객체 관찰에 재사용.",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "utilization": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "execution_status": {
      "enum": [
        "completed",
        "failed"
      ],
      "type": "string"
    },
    "invalid_objects": {
      "items": {
        "properties": {
          "guid": {
            "type": "string"
          },
          "message": {
            "type": "string"
          },
          "reason": {
            "type": "string"
          }
        },
        "required": [
          "guid",
          "reason",
          "message"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "max_displacement_mm": {
      "type": "number"
    },
    "max_utilization": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "nodes": {
      "type": "integer"
    },
    "passed": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "null이면 참고 해석 결과로 재료 내력 판정은 생략."
    },
    "review_status": {
      "description": "필수 항목 실패가 우선한다. 통과와 미검토가 함께 있으면 일부 통과다. 적용 제외는 집계에서 뺀다.",
      "enum": [
        "pass",
        "fail",
        "partial_pass",
        "unreviewed"
      ],
      "type": "string"
    },
    "run_id": {
      "description": "저장된 실행의 오버레이를 표시했을 때 해당 ID.",
      "type": "integer"
    },
    "scale": {
      "description": "변형을 화면에 그릴 때 적용한 과장 배율.",
      "type": "number"
    },
    "span_m": {
      "type": "number"
    },
    "status": {
      "type": "string"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 4. analysis_04-export_structural_report

**beyond · RhinoTerminal**

```txt
구조 검증 이력의 Markdown 보고서를 저장한다. 실제 엔진·입력, 검토 항목과 근거, 확인할 수 있는 개수를 담는다. 이력이 없으면 analysis_02-validate_structure tool을 먼저 호출한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "limit": {
      "default": 50,
      "description": "run_id 생략 시 최신순으로 최대 500회. · 기본값 50",
      "type": "integer"
    },
    "path": {
      "description": "관리형은 선택한 Plan 산출물 폴더 기준 상대 경로. 기본 reports/structural-validation.md.\n독립 실행의 기본은 사용자 데이터 아래 reports/structural-validation-<timestamp>.md.",
      "type": "string"
    },
    "run_id": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "analysis_02-validate_structure tool의 실행 ID. 지정한 실행 1건만 내보내며, 없는 ID는 오류."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "limit": {
      "default": 50,
      "description": "run_id 생략 시 최신순으로 최대 500회. · 기본값 50",
      "type": "integer"
    },
    "path": {
      "description": "관리형은 선택한 Plan 산출물 폴더 기준 상대 경로. 기본 reports/structural-validation.md.\n독립 실행의 기본은 사용자 데이터 아래 reports/structural-validation-<timestamp>.md.",
      "type": "string"
    },
    "run_id": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "analysis_02-validate_structure tool의 실행 ID. 지정한 실행 1건만 내보내며, 없는 ID는 오류."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "latest_method": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "path": {
      "type": "string"
    },
    "runs": {
      "type": "integer"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 5. analysis_05-check_egress

**beyond · RhinoTerminal**

```txt
측정한 층 외곽·문턱·유효 폭·경로 길이로 피난 조건을 예비 검토한다. 실제 다각형을 우선하고 직사각형을 대체 입력으로 받는다. XY 경계와 층 기준 Z에는 각각 1 mm 허용오차를 적용한다. 기존 XY 전용 호출은 층 미확인으로 표시하며 종합 통과를 유보한다. 보행거리와 스프링클러 설치 구역의 막다른 복도는 업무용 기준을 적용하므로 `basis`·`source_note`·`warnings`를 적용 법규와 대조한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "dead_end_m": {
      "default": 0,
      "description": "측정한 막다른 복도의 최대 길이. 양수가 없으면 확인 여부는 no_dead_end로 표시한다. · 기본값 0.0",
      "type": "number"
    },
    "exits": {
      "description": "출구당 한 항목. 문턱 중심의 World XYZ 및 유효 폭을 mm로 환산해서 입력한다. 층 정보가 없는 기존 호출은 XY를 받는다. GUID를 주면 현재 문서에서 객체를 확인하며 좌표는 직접 측정값을 사용한다.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "name": {
            "type": "string"
          },
          "object_id": {
            "type": "string"
          },
          "width_mm": {
            "type": "number"
          },
          "x_mm": {
            "type": "number"
          },
          "y_mm": {
            "type": "number"
          },
          "z_mm": {
            "type": "number"
          }
        },
        "required": [
          "width_mm"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "floor_elevation_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ]
    },
    "floor_name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "대상 층 이름·기준 Z는 함께 입력한다. 높이는 World 좌표계의 mm 값이다."
    },
    "net_area_m2": {
      "description": "실제 재실 면적. 생략 또는 0이면 외곽 면적을 사용하고, 외곽 면적 초과 시 오류를 반환한다.",
      "type": "number"
    },
    "no_dead_end": {
      "default": false,
      "description": "조사 결과 막다른 복도가 없음을 확인했을 때 true. 양수 dead_end_m과 함께 지정할 수 없다. · 기본값 false",
      "type": "boolean"
    },
    "occupancy": {
      "default": "business",
      "description": "business, mercantile, assembly_unconcentrated, classroom, residential, storage. · 기본값 \"business\"",
      "enum": [
        "business",
        "assembly_unconcentrated",
        "classroom",
        "residential",
        "mercantile",
        "storage"
      ],
      "type": "string"
    },
    "plate_bounds_mm": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "직사각형 층 경계 [min_x, min_y, max_x, max_y]."
    },
    "plate_polygon_mm": {
      "anyOf": [
        {
          "items": {
            "items": {
              "type": "number"
            },
            "maxItems": 2,
            "minItems": 2,
            "type": "array"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "실제 층 외곽의 순서대로 나열한 World XY [x, y] 정점. mm 단위, 최대 1024개. 닫는 정점은 생략할 수 있으며 단일 단순 다각형을 사용한다."
    },
    "sprinklered": {
      "default": true,
      "description": "전체 구역 설치 기준. · 기본값 true",
      "type": "boolean"
    },
    "stories": {
      "description": "출구가 담당하는 층수. 기본 1. 2층 이상은 최소 2개 출구와 계단 폭 기준 적용.",
      "type": "integer"
    },
    "travel_distances_m": {
      "description": "입력한 보행거리 중 최댓값을 검사하며, 빈 배열은 미검토다. · 기본값 []",
      "items": {
        "type": "number"
      },
      "type": "array"
    }
  },
  "required": [
    "connection_id",
    "exits"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "dead_end_m": {
      "default": 0,
      "description": "측정한 막다른 복도의 최대 길이. 양수가 없으면 확인 여부는 no_dead_end로 표시한다. · 기본값 0.0",
      "type": "number"
    },
    "exits": {
      "description": "출구당 한 항목. 문턱 중심의 World XYZ 및 유효 폭을 mm로 환산해서 입력한다. 층 정보가 없는 기존 호출은 XY를 받는다. GUID를 주면 현재 문서에서 객체를 확인하며 좌표는 직접 측정값을 사용한다.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "name": {
            "type": "string"
          },
          "object_id": {
            "type": "string"
          },
          "width_mm": {
            "type": "number"
          },
          "x_mm": {
            "type": "number"
          },
          "y_mm": {
            "type": "number"
          },
          "z_mm": {
            "type": "number"
          }
        },
        "required": [
          "width_mm"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "floor_elevation_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ]
    },
    "floor_name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "대상 층 이름·기준 Z는 함께 입력한다. 높이는 World 좌표계의 mm 값이다."
    },
    "net_area_m2": {
      "description": "실제 재실 면적. 생략 또는 0이면 외곽 면적을 사용하고, 외곽 면적 초과 시 오류를 반환한다.",
      "type": "number"
    },
    "no_dead_end": {
      "default": false,
      "description": "조사 결과 막다른 복도가 없음을 확인했을 때 true. 양수 dead_end_m과 함께 지정할 수 없다. · 기본값 false",
      "type": "boolean"
    },
    "occupancy": {
      "default": "business",
      "description": "business, mercantile, assembly_unconcentrated, classroom, residential, storage. · 기본값 \"business\"",
      "enum": [
        "business",
        "assembly_unconcentrated",
        "classroom",
        "residential",
        "mercantile",
        "storage"
      ],
      "type": "string"
    },
    "plate_bounds_mm": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "직사각형 층 경계 [min_x, min_y, max_x, max_y]."
    },
    "plate_polygon_mm": {
      "anyOf": [
        {
          "items": {
            "items": {
              "type": "number"
            },
            "maxItems": 2,
            "minItems": 2,
            "type": "array"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "실제 층 외곽의 순서대로 나열한 World XY [x, y] 정점. mm 단위, 최대 1024개. 닫는 정점은 생략할 수 있으며 단일 단순 다각형을 사용한다."
    },
    "sprinklered": {
      "default": true,
      "description": "전체 구역 설치 기준. · 기본값 true",
      "type": "boolean"
    },
    "stories": {
      "description": "출구가 담당하는 층수. 기본 1. 2층 이상은 최소 2개 출구와 계단 폭 기준 적용.",
      "type": "integer"
    },
    "travel_distances_m": {
      "description": "입력한 보행거리 중 최댓값을 검사하며, 빈 배열은 미검토다. · 기본값 []",
      "items": {
        "type": "number"
      },
      "type": "array"
    }
  },
  "required": [
    "exits"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "area_m2": {
      "type": "number"
    },
    "checks": {
      "items": {
        "properties": {
          "basis": {
            "type": "string"
          },
          "check": {
            "type": "string"
          },
          "passed": {
            "type": "boolean"
          },
          "provided": {
            "type": "number"
          },
          "reason": {
            "type": "string"
          },
          "required": {
            "type": "number"
          },
          "status": {
            "enum": [
              "pass",
              "fail",
              "unreviewed",
              "not_applicable"
            ],
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "floor_elevation_mm": {
      "type": "number"
    },
    "floor_name": {
      "type": "string"
    },
    "footprint_source": {
      "enum": [
        "polygon",
        "bounds"
      ],
      "type": "string"
    },
    "gross_area_m2": {
      "description": "다각형 또는 직사각형 층 외곽 면적.",
      "type": "number"
    },
    "invalid_exits": {
      "description": "index는 exits의 0부터 시작하는 위치. 좌표를 확인할 수 있는 경우 mm로 반환한다.",
      "items": {
        "properties": {
          "index": {
            "type": "integer"
          },
          "name": {
            "type": "string"
          },
          "object_id": {
            "type": "string"
          },
          "reason": {
            "type": "string"
          },
          "reason_code": {
            "type": "string"
          },
          "x_mm": {
            "type": "number"
          },
          "y_mm": {
            "type": "number"
          },
          "z_mm": {
            "type": "number"
          }
        },
        "required": [
          "index",
          "reason_code",
          "reason"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "occupant_load": {
      "description": "재실 면적을 용도별 1인당 면적으로 나누어 올림.",
      "type": "integer"
    },
    "passed": {
      "description": "필수 항목을 모두 통과한 경우에만 true다. 미검토·일부 통과·실패는 false다.",
      "type": "boolean"
    },
    "review_status": {
      "description": "필수 항목의 통과·실패·일부 통과·미검토. 정상 입력은 출구 수·폭을 항상 검토한다.\n필수 항목 실패가 우선한다. 통과와 미검토가 함께 있으면 일부 통과다. 적용 제외는 집계에서 뺀다.",
      "enum": [
        "pass",
        "fail",
        "partial_pass",
        "unreviewed"
      ],
      "type": "string"
    },
    "source_note": {
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "xy_tolerance_mm": {
      "type": "number"
    },
    "z_tolerance_mm": {
      "type": "number"
    }
  },
  "type": "object"
}
```

</details>


### 6. asset_00-search_list

**beyond · RhinoTerminal**

```txt
2D 자산·3D 모델의 이름, 분류, 체적을 조회한다. 검색어가 비어 있으면 전체 목록을 조회한다. `query`가 정확한 ID면 해당 자산을 찾고, 일반 검색은 모든 검색어가 일치하는 결과를 반환한다. 최대 치수를 지정한 축에는 확인 가능한 등록 치수가 있어야 한다. `next_offset`이 있으면 같은 조건으로 다음 페이지를 요청한다. 상세 정보는 목록의 `name`을 asset_01-get tool에 전달해 조회한다.

저장된 도면 파일과 SVG 리소스 주소를 보려면 `asset_id`만 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "asset_id": false
          }
        }
      },
      {
        "not": {
          "properties": {
            "asset_dimension": false,
            "category": false,
            "limit": false,
            "max_depth_mm": false,
            "max_height_mm": false,
            "max_width_mm": false,
            "offset": false,
            "query": false
          },
          "required": [
            "asset_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_dimension": {
      "default": "all",
      "description": "3D 원본만 있거나 2D 도면이 파생된 모델은 3d. · 기본값 \"all\"",
      "enum": [
        "2d",
        "3d",
        "all"
      ],
      "type": "string"
    },
    "asset_id": {
      "description": "저장 도면 패키지 조회용 정확한 ID.",
      "type": "string"
    },
    "category": {
      "description": "대소문자를 구분하지 않는 정확 일치. 빈 값은 전체 분류. 입력 도움말에 현재 등록된 분류를 표시한다.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "limit": {
      "default": 10,
      "description": "페이지당 1~100개. · 기본값 10",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "max_depth_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "max_height_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "max_width_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "offset": {
      "default": 0,
      "description": "페이지의 시작 위치(0부터). · 기본값 0",
      "minimum": 0,
      "type": "integer"
    },
    "query": {
      "description": "ID·이름·제품·설명·시리즈·분류·재료·태그·도면 역할 등을 공백으로 나눈 검색어로 부분 검색. 대소문자를 구분하지 않음.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "asset_id": false
          }
        }
      },
      {
        "not": {
          "properties": {
            "asset_dimension": false,
            "category": false,
            "limit": false,
            "max_depth_mm": false,
            "max_height_mm": false,
            "max_width_mm": false,
            "offset": false,
            "query": false
          },
          "required": [
            "asset_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_dimension": {
      "default": "all",
      "description": "3D 원본만 있거나 2D 도면이 파생된 모델은 3d. · 기본값 \"all\"",
      "enum": [
        "2d",
        "3d",
        "all"
      ],
      "type": "string"
    },
    "asset_id": {
      "description": "저장 도면 패키지 조회용 정확한 ID.",
      "type": "string"
    },
    "category": {
      "description": "대소문자를 구분하지 않는 정확 일치. 빈 값은 전체 분류. 입력 도움말에 현재 등록된 분류를 표시한다.",
      "type": "string"
    },
    "limit": {
      "default": 10,
      "description": "페이지당 1~100개. · 기본값 10",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "max_depth_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "max_height_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "max_width_mm": {
      "default": 0,
      "description": "mm. 양수일 때 필터 적용. · 기본값 0",
      "minimum": 0,
      "type": "number"
    },
    "offset": {
      "default": 0,
      "description": "페이지의 시작 위치(0부터). · 기본값 0",
      "minimum": 0,
      "type": "integer"
    },
    "query": {
      "description": "ID·이름·제품·설명·시리즈·분류·재료·태그·도면 역할 등을 공백으로 나눈 검색어로 부분 검색. 대소문자를 구분하지 않음.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "assets": {
          "items": {
            "properties": {
              "category": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "volume_m3": {
                "anyOf": [
                  {
                    "type": "number"
                  },
                  {
                    "type": "null"
                  }
                ],
                "description": "등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null."
              }
            },
            "required": [
              "name",
              "category",
              "volume_m3"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "next_offset": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "next_step_guide": {
          "description": "목록의 name을 asset_01-get tool에 전달해 자산에 맞는 다음 작업을 확인한다.",
          "type": "string"
        },
        "total": {
          "type": "integer"
        }
      },
      "required": [
        "assets",
        "total",
        "next_offset",
        "next_step_guide"
      ],
      "type": "object"
    },
    {
      "properties": {
        "manifest": {
          "additionalProperties": true,
          "type": "object"
        },
        "package_dir": {
          "description": "관리형은 프로젝트 상대 경로. 다른 드라이브의 라이브러리는 절대 경로.",
          "type": "string"
        },
        "plan_svg_uri": {
          "type": "string"
        }
      },
      "required": [
        "package_dir",
        "manifest",
        "plan_svg_uri"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        }
      },
      "required": [
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "assets": {
      "items": {
        "properties": {
          "category": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "volume_m3": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ],
            "description": "등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null."
          }
        },
        "required": [
          "name",
          "category",
          "volume_m3"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "manifest": {
      "additionalProperties": true,
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "next_offset": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ]
    },
    "next_step_guide": {
      "anyOf": [
        {
          "description": "목록의 name을 asset_01-get tool에 전달해 자산에 맞는 다음 작업을 확인한다.",
          "type": "string"
        },
        {
          "type": "string"
        }
      ]
    },
    "package_dir": {
      "description": "관리형은 프로젝트 상대 경로. 다른 드라이브의 라이브러리는 절대 경로.",
      "type": "string"
    },
    "plan_svg_uri": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 7. asset_01-get

**beyond · RhinoTerminal**

```txt
모델·2D 자산의 등록 정보와 파일 보유 상태를 조회한다. 해당 자산의 SVG와 DXF 파일이 모두 있으면 `2d_ready`가 `true`이고, 3DM 파일이 있으면 `3d_ready`가 `true`다. 각 조건을 충족하지 않으면 해당 값은 `false`다.

목록에 표시된 전체 이름 또는 정확한 ID로 조회한다. 이름은 앞뒤 공백을 제거한 뒤 대소문자를 구분하지 않고 비교한다. 이름이 여러 자산에 일치하면 후보의 ID를 반환한다.

`next_step_guide`는 반환된 `asset_id`를 어느 도구에 전달할지 안내한다. 배치 가능한 모델·도면은 asset_02-place tool을 사용하며 3D는 ModelSpace와 Floor, 2D는 지정 공간과 PageSpace에만 Layout MainViewport ID를 안내한다. PAT 해치 패턴은 drawing_04-import_hatches tool을 사용한다. 먼저 원본 변환·등록이나 갱신이 필요하면 그 절차를 안내한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "asset_id": false
      },
      "required": [
        "name"
      ]
    },
    {
      "properties": {
        "name": false
      },
      "required": [
        "asset_id"
      ]
    }
  ],
  "properties": {
    "asset_id": {
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "name": {
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "asset_id": false
      },
      "required": [
        "name"
      ]
    },
    {
      "properties": {
        "name": false
      },
      "required": [
        "asset_id"
      ]
    }
  ],
  "properties": {
    "asset_id": {
      "type": "string"
    },
    "name": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "asset": {
          "properties": {
            "2d_ready": {
              "type": "boolean"
            },
            "3d_ready": {
              "type": "boolean"
            },
            "asset_dimension": {
              "enum": [
                "2d",
                "3d"
              ],
              "type": "string"
            },
            "asset_id": {
              "type": "string"
            },
            "category": {
              "type": "string"
            },
            "conversion_target": {
              "const": "3dm",
              "type": "string"
            },
            "description": {
              "type": "string"
            },
            "dimensions_mm": {
              "additionalProperties": {
                "type": "number"
              },
              "type": "object"
            },
            "drawing_roles": {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            "match_status": {
              "description": "자산에 기록된 치수·형상 일치 정보.",
              "type": "string"
            },
            "model_status": {
              "type": "string"
            },
            "name": {
              "type": "string"
            },
            "product": {
              "type": "string"
            },
            "source_only": {
              "type": "boolean"
            },
            "tag": {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            "variant": {
              "type": "string"
            },
            "verification_issue": {
              "type": "string"
            },
            "volume_m3": {
              "anyOf": [
                {
                  "type": "number"
                },
                {
                  "type": "null"
                }
              ],
              "description": "등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null."
            }
          },
          "required": [
            "asset_id",
            "name",
            "2d_ready",
            "3d_ready",
            "volume_m3"
          ],
          "type": "object"
        },
        "next_step_guide": {
          "description": "자산에 맞는 배치, 해치 가져오기, 원본 변환·등록 또는 갱신 절차.",
          "type": "string"
        }
      },
      "required": [
        "asset"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "allOf": [
            {
              "type": "string"
            },
            {
              "const": "asset_name_ambiguous",
              "type": "string"
            }
          ]
        },
        "matches": {
          "items": {
            "properties": {
              "asset_id": {
                "type": "string"
              },
              "category": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "asset_id",
              "name",
              "category"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        }
      },
      "required": [
        "error_code",
        "message",
        "matches"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "matches": false,
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        }
      },
      "required": [
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "asset": {
      "properties": {
        "2d_ready": {
          "type": "boolean"
        },
        "3d_ready": {
          "type": "boolean"
        },
        "asset_dimension": {
          "enum": [
            "2d",
            "3d"
          ],
          "type": "string"
        },
        "asset_id": {
          "type": "string"
        },
        "category": {
          "type": "string"
        },
        "conversion_target": {
          "const": "3dm",
          "type": "string"
        },
        "description": {
          "type": "string"
        },
        "dimensions_mm": {
          "additionalProperties": {
            "type": "number"
          },
          "type": "object"
        },
        "drawing_roles": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "match_status": {
          "description": "자산에 기록된 치수·형상 일치 정보.",
          "type": "string"
        },
        "model_status": {
          "type": "string"
        },
        "name": {
          "type": "string"
        },
        "product": {
          "type": "string"
        },
        "source_only": {
          "type": "boolean"
        },
        "tag": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "variant": {
          "type": "string"
        },
        "verification_issue": {
          "type": "string"
        },
        "volume_m3": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "description": "등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null."
        }
      },
      "required": [
        "asset_id",
        "name",
        "2d_ready",
        "3d_ready",
        "volume_m3"
      ],
      "type": "object"
    },
    "error_code": {
      "anyOf": [
        {
          "allOf": [
            {
              "type": "string"
            },
            {
              "const": "asset_name_ambiguous",
              "type": "string"
            }
          ]
        },
        {
          "type": "string"
        }
      ]
    },
    "matches": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "asset_id": {
                "type": "string"
              },
              "category": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "asset_id",
              "name",
              "category"
            ],
            "type": "object"
          },
          "type": "array"
        },
        false
      ]
    },
    "message": {
      "type": "string"
    },
    "next_step_guide": {
      "anyOf": [
        {
          "description": "자산에 맞는 배치, 해치 가져오기, 원본 변환·등록 또는 갱신 절차.",
          "type": "string"
        },
        {
          "type": "string"
        }
      ]
    }
  },
  "type": "object"
}
```

</details>


### 8. asset_02-place

**beyond · RhinoTerminal**

```txt
모델·2D 도면을 Rhino 문서에 블록으로 배치. 3DM은 원본에 연결되며 정의를 갱신하면 같은 정의를 사용하는 기존 배치에 반영. 3D 배치의 층은 블록 인스턴스에 저장.

`space`를 반드시 지정한다. 3D는 ModelSpace 전용이며 2D는 두 공간을 지원한다. 지정 공간의 좌표·문서 단위를 그대로 쓰며 현재 탭을 목적지로 쓰거나 Detail을 통해 변환하지 않는다. 응답은 같은 객체 ID에서 확인한 `space`와 PageSpace의 `layout_id`를 반환한다.

원본 변환·등록이나 asset_03-refresh tool 실행이 먼저 필요하면 `next_step_guide`에 해당 절차를 반환한다.

PAT 해치 패턴이면 문서를 변경하기 전에 `error_code: "asset_requires_hatch_import"`를 반환한다. `next_step_guide`는 같은 `asset_id`로 drawing_04-import_hatches tool을 호출하도록 안내한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "layout_id": false,
            "space": {
              "const": "ModelSpace",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "space": {
              "const": "PageSpace",
              "type": "string"
            }
          },
          "required": [
            "layout_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_id": {
      "description": "asset_01-get tool이 반환한 asset_id.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "floor": {
      "description": "3D 자산에만 필수. 미정이면 \"\" 입력. 2D 자산은 생략.",
      "type": "string"
    },
    "layout_id": {
      "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
      "type": "string"
    },
    "rotation_degrees": {
      "default": 0,
      "description": "월드 Z축 기준. · 기본값 0",
      "type": "number"
    },
    "scale": {
      "default": 1,
      "description": "균일 배치 축척(0 초과 100 이하). PageSpace에서 1은 페이지 단위로 환산한 원래 크기. · 기본값 1",
      "exclusiveMinimum": 0,
      "maximum": 100,
      "type": "number"
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "x": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    },
    "y": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    },
    "z": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    }
  },
  "required": [
    "connection_id",
    "asset_id",
    "space"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "layout_id": false,
            "space": {
              "const": "ModelSpace",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "space": {
              "const": "PageSpace",
              "type": "string"
            }
          },
          "required": [
            "layout_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_id": {
      "description": "asset_01-get tool이 반환한 asset_id.",
      "type": "string"
    },
    "floor": {
      "description": "3D 자산에만 필수. 미정이면 \"\" 입력. 2D 자산은 생략.",
      "type": "string"
    },
    "layout_id": {
      "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
      "type": "string"
    },
    "rotation_degrees": {
      "default": 0,
      "description": "월드 Z축 기준. · 기본값 0",
      "type": "number"
    },
    "scale": {
      "default": 1,
      "description": "균일 배치 축척(0 초과 100 이하). PageSpace에서 1은 페이지 단위로 환산한 원래 크기. · 기본값 1",
      "exclusiveMinimum": 0,
      "maximum": 100,
      "type": "number"
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "x": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    },
    "y": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    },
    "z": {
      "default": 0,
      "description": "원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0",
      "type": "number"
    }
  },
  "required": [
    "asset_id",
    "space"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "affected_existing_instances": {
          "type": "integer"
        },
        "conversion_target": {
          "const": "3dm",
          "description": "배치 전에 원본을 변환해 등록해야 하는 형식.",
          "type": "string"
        },
        "definition_refreshed": {
          "type": "boolean"
        },
        "imported_guids": {
          "description": "부분 적용 확인에 사용하는 Rhino 객체 GUID.",
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "layout_id": false,
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "rhino_guid": {
          "description": "삽입한 블록 GUID. ModelSpace 배치만 inspect_02-get_objects tool에서 재사용한다.",
          "type": "string"
        },
        "space": {
          "const": "ModelSpace",
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "rhino_guid",
        "space"
      ],
      "type": "object"
    },
    {
      "properties": {
        "affected_existing_instances": {
          "type": "integer"
        },
        "conversion_target": {
          "const": "3dm",
          "description": "배치 전에 원본을 변환해 등록해야 하는 형식.",
          "type": "string"
        },
        "definition_refreshed": {
          "type": "boolean"
        },
        "imported_guids": {
          "description": "부분 적용 확인에 사용하는 Rhino 객체 GUID.",
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "layout_id": {
          "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
          "type": "string"
        },
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "rhino_guid": {
          "description": "삽입한 블록 GUID. ModelSpace 배치만 inspect_02-get_objects tool에서 재사용한다.",
          "type": "string"
        },
        "space": {
          "const": "PageSpace",
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "rhino_guid",
        "space",
        "layout_id"
      ],
      "type": "object"
    },
    {
      "properties": {
        "affected_existing_instances": {
          "type": "integer"
        },
        "conversion_target": {
          "const": "3dm",
          "description": "배치 전에 원본을 변환해 등록해야 하는 형식.",
          "type": "string"
        },
        "definition_refreshed": {
          "type": "boolean"
        },
        "error_code": {
          "type": "string"
        },
        "imported_guids": {
          "description": "부분 적용 확인에 사용하는 Rhino 객체 GUID.",
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "rhino_guid": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "affected_existing_instances": {
      "type": "integer"
    },
    "conversion_target": {
      "const": "3dm",
      "description": "배치 전에 원본을 변환해 등록해야 하는 형식.",
      "type": "string"
    },
    "definition_refreshed": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "imported_guids": {
      "description": "부분 적용 확인에 사용하는 Rhino 객체 GUID.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "layout_id": {
      "anyOf": [
        false,
        {
          "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
          "type": "string"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "null이면 변경 적용 여부 미확인."
    },
    "mutation_state": {
      "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "requires_reconciliation": {
      "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
      "type": "boolean"
    },
    "rhino_guid": {
      "anyOf": [
        {
          "description": "삽입한 블록 GUID. ModelSpace 배치만 inspect_02-get_objects tool에서 재사용한다.",
          "type": "string"
        },
        {
          "type": "string"
        }
      ]
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 9. asset_03-refresh

**beyond · RhinoTerminal**

```txt
등록된 3DM을 편집한 뒤 저장하면, 이 도구가 그 파일을 기준으로 라이브러리의 치수와 도면을 다시 발행한다. 재질과 객체·블록의 표시 상태를 보존해 기존 등록 경로에 저장하고, 전체 형상에서 Top 평면 실루엣을 추출한다. 등록 3DM과 같은 이름의 실물 크기 mm DXF와 1:50 SVG를 각각 1개 발행하며 이전 도면을 보존한다. 내부 가시선과 은선은 그리지 않는다.

갱신할 때 계측한 폭·깊이·높이(mm)를 곱하고 10억으로 나눠 `volume_m3`를 다시 계산한다.

열린 Rhino 문서에 이미 배치된 블록은 그 문서의 연결 정의를 갱신할 때 새 형상을 표시한다. 각 인스턴스의 위치·회전·축척과 배치 당시 메타데이터는 유지된다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "maxLength": 100,
      "minLength": 1,
      "not": {
        "pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"
      },
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "maxLength": 100,
      "minLength": 1,
      "not": {
        "pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"
      },
      "type": "string"
    }
  },
  "required": [
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "model_path": {
          "type": "string"
        },
        "package_dir": {
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "model_path",
        "package_dir"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": false,
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "const": false,
          "type": "boolean"
        },
        "requires_reconciliation": false,
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": {
          "const": false,
          "type": "boolean"
        },
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "const": true,
          "type": "boolean"
        },
        "requires_reconciliation": false,
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message",
        "registration_applied",
        "live_index_refreshed",
        "next_step_guide"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": false,
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "type": "null"
        },
        "requires_reconciliation": {
          "const": true,
          "type": "boolean"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message",
        "registration_applied",
        "requires_reconciliation",
        "next_step_guide"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "error_code": {
      "type": "string"
    },
    "live_index_refreshed": {
      "anyOf": [
        false,
        {
          "const": false,
          "type": "boolean"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "model_path": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "package_dir": {
      "type": "string"
    },
    "registration_applied": {
      "anyOf": [
        {
          "const": false,
          "type": "boolean"
        },
        {
          "const": true,
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "requires_reconciliation": {
      "anyOf": [
        false,
        {
          "const": true,
          "type": "boolean"
        }
      ]
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 10. asset_04-register

**beyond · RhinoTerminal**

```txt
완성한 3DM을 이름, ID, 분류와 함께 등록한다. 입력 도움말은 현재 등록된 분류를 추천한다. 분류는 자유롭게 입력하고, 대소문자만 다른 기존 분류가 있으면 기존 표기를 사용한다. 새 분류는 등록이 발행되면 목록에 추가된다.

입력 파일을 준비할 때 Python `rhino3dm`으로 포함할 부재를 표시한 3DM을 저장하고 다시 열어 검토할 수 있다. 이 도구는 입력한 3DM의 표시 상태를 보존한다.

재질과 객체·블록의 표시 상태를 보존하고 전체 형상에서 치수와 Top 평면 실루엣을 추출한다. 계측한 폭·깊이·높이(mm)를 곱하고 10억으로 나눠 외접 체적 `volume_m3`를 기록한다. 등록 3DM과 같은 기본 이름으로 실물 크기 mm DXF와 1:50 SVG를 각각 1개 저장한다. 내부 가시선과 은선은 그리지 않는다. 3DM은 최대 100 MB, 파생 메시는 최대 250,000개 삼각형이다. 등록 결과는 asset_01-get tool에서 확인한다.

같은 ID가 이미 등록되어 있고 `replace_existing`이 `false`면 `error_code: "asset_id_already_exists"`를 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "description": "영문·숫자·점·밑줄·하이픈 1~100자. 점 한 개와 두 개는 사용 불가.",
      "maxLength": 100,
      "minLength": 1,
      "not": {
        "pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"
      },
      "type": "string"
    },
    "category": {
      "description": "비어 있지 않은 분류명. 입력 도움말에 현재 등록된 분류를 표시한다.",
      "maxLength": 100,
      "pattern": "\\S",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "description": {
      "maxLength": 4000,
      "type": "string"
    },
    "name": {
      "maxLength": 300,
      "pattern": "\\S",
      "type": "string"
    },
    "preparation_job": {
      "description": "기존 준비 작업의 검토 기록을 연결할 job_dir. 검토한 ID·이름·3DM이 일치해야 한다. 관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.",
      "type": "string"
    },
    "replace_existing": {
      "default": false,
      "description": "true일 때만 같은 ID의 기존 자산 교체. · 기본값 false",
      "type": "boolean"
    },
    "source_3dm": {
      "description": "관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.",
      "type": "string"
    },
    "source_url": {
      "maxLength": 2000,
      "type": "string"
    },
    "tags": {
      "anyOf": [
        {
          "items": {
            "maxLength": 80,
            "pattern": "\\S",
            "type": "string"
          },
          "maxItems": 32,
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    }
  },
  "required": [
    "connection_id",
    "asset_id",
    "name",
    "source_3dm",
    "category"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "description": "영문·숫자·점·밑줄·하이픈 1~100자. 점 한 개와 두 개는 사용 불가.",
      "maxLength": 100,
      "minLength": 1,
      "not": {
        "pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"
      },
      "type": "string"
    },
    "category": {
      "description": "비어 있지 않은 분류명. 입력 도움말에 현재 등록된 분류를 표시한다.",
      "maxLength": 100,
      "pattern": "\\S",
      "type": "string"
    },
    "description": {
      "maxLength": 4000,
      "type": "string"
    },
    "name": {
      "maxLength": 300,
      "pattern": "\\S",
      "type": "string"
    },
    "preparation_job": {
      "description": "기존 준비 작업의 검토 기록을 연결할 job_dir. 검토한 ID·이름·3DM이 일치해야 한다. 관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.",
      "type": "string"
    },
    "replace_existing": {
      "default": false,
      "description": "true일 때만 같은 ID의 기존 자산 교체. · 기본값 false",
      "type": "boolean"
    },
    "source_3dm": {
      "description": "관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.",
      "type": "string"
    },
    "source_url": {
      "maxLength": 2000,
      "type": "string"
    },
    "tags": {
      "anyOf": [
        {
          "items": {
            "maxLength": 80,
            "pattern": "\\S",
            "type": "string"
          },
          "maxItems": 32,
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    }
  },
  "required": [
    "asset_id",
    "name",
    "source_3dm",
    "category"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "model_path": {
          "type": "string"
        },
        "package_dir": {
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "model_path",
        "package_dir"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": false,
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "const": false,
          "type": "boolean"
        },
        "requires_reconciliation": false,
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": {
          "const": false,
          "type": "boolean"
        },
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "const": true,
          "type": "boolean"
        },
        "requires_reconciliation": false,
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message",
        "registration_applied",
        "live_index_refreshed",
        "next_step_guide"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "live_index_refreshed": false,
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "registration_applied": {
          "type": "null"
        },
        "requires_reconciliation": {
          "const": true,
          "type": "boolean"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message",
        "registration_applied",
        "requires_reconciliation",
        "next_step_guide"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "error_code": {
      "type": "string"
    },
    "live_index_refreshed": {
      "anyOf": [
        false,
        {
          "const": false,
          "type": "boolean"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "model_path": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "package_dir": {
      "type": "string"
    },
    "registration_applied": {
      "anyOf": [
        {
          "const": false,
          "type": "boolean"
        },
        {
          "const": true,
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "requires_reconciliation": {
      "anyOf": [
        false,
        {
          "const": true,
          "type": "boolean"
        }
      ]
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 11. capture_02-inspection

**beyond · RhinoTerminal**

```txt
작업 화면을 유지하며 여러 시점과 객체 범위를 타일 PNG로 비교한다. 범위는 문서의 표시 상태 기준이며 픽셀 가시성은 이미지에서 확인한다. MCP `ImageContent`를 파일로 오프로드하는 클라이언트(`[Resource offloaded to ...]`)에서는 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "columns": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..뷰 개수. 생략 시 자동 격자(iso_4에서는 기본 2).",
      "maximum": 16,
      "minimum": 1
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "display_mode": {
      "description": "모든 타일의 기본 표시 모드(타일별 display_mode 미지정 시 적용).\ninspect_03-get_document_context tool의 display_modes[].id",
      "maxLength": 512,
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일에 적용할 Rhino 그룹 GUID 1..64개(object_ids/scene_id/holon_ids와 동시 지정 불가).",
      "maxItems": 64,
      "minItems": 1,
      "uniqueItems": true
    },
    "height": {
      "default": 480,
      "description": "타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 480",
      "maximum": 2048,
      "minimum": 128,
      "type": "integer"
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일에 적용할 Holon ID 1..64개(object_ids/scene_id/group_ids와 동시 지정 불가).",
      "maxItems": 64,
      "minItems": 1,
      "uniqueItems": true
    },
    "model_view_id": {
      "description": "활성화 없이 사용할 모델 뷰포트 GUID. Layout·Detail에서도 지정 가능.",
      "type": "string"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일의 최상위 객체 GUID 1..4096개. 블록 인스턴스 포함. 타일별 object_ids와 동시 지정 불가.",
      "maxItems": 4096,
      "minItems": 1,
      "uniqueItems": true
    },
    "preset": {
      "anyOf": [
        {
          "const": "iso_4",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "\"iso_4\" 지정 시 views 생략 가능하며 iso_ne/iso_nw/iso_se/iso_sw 4개 타일(2열)로 자동 확장."
    },
    "scene_id": {
      "description": "모든 타일에 적용할 Scene ID(object_ids/holon_ids/group_ids와 동시 지정 불가).",
      "type": "string"
    },
    "views": {
      "description": "타일 1..16개. preset=\"iso_4\"를 지정하지 않은 경우 필수. 타일별 범위가 비어 있으면 공통 범위 또는 문서 표시 상태를 사용.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "direction": {
            "description": "기본 current",
            "enum": [
              "current",
              "top",
              "bottom",
              "front",
              "back",
              "left",
              "right",
              "iso_ne",
              "iso_nw",
              "iso_se",
              "iso_sw",
              "below_ne",
              "below_nw",
              "below_se",
              "below_sw"
            ],
            "type": "string"
          },
          "display_mode": {
            "description": "inspect_03-get_document_context tool의 display_modes[].id",
            "maxLength": 512,
            "type": "string"
          },
          "frame_objects": {
            "description": "current에서 범위 객체에 맞게 확대. object_ids 필요.",
            "type": "boolean"
          },
          "label": {
            "description": "120자 이하",
            "maxLength": 120,
            "type": "string"
          },
          "object_ids": {
            "description": "최상위 객체 GUID 0..512개. 블록 인스턴스 포함.",
            "items": {
              "type": "string"
            },
            "maxItems": 512,
            "type": "array",
            "uniqueItems": true
          }
        },
        "type": "object"
      },
      "maxItems": 16,
      "minItems": 1,
      "type": "array"
    },
    "width": {
      "default": 640,
      "description": "타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 640",
      "maximum": 2048,
      "minimum": 128,
      "type": "integer"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "columns": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..뷰 개수. 생략 시 자동 격자(iso_4에서는 기본 2).",
      "maximum": 16,
      "minimum": 1
    },
    "display_mode": {
      "description": "모든 타일의 기본 표시 모드(타일별 display_mode 미지정 시 적용).\ninspect_03-get_document_context tool의 display_modes[].id",
      "maxLength": 512,
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일에 적용할 Rhino 그룹 GUID 1..64개(object_ids/scene_id/holon_ids와 동시 지정 불가).",
      "maxItems": 64,
      "minItems": 1,
      "uniqueItems": true
    },
    "height": {
      "default": 480,
      "description": "타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 480",
      "maximum": 2048,
      "minimum": 128,
      "type": "integer"
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일에 적용할 Holon ID 1..64개(object_ids/scene_id/group_ids와 동시 지정 불가).",
      "maxItems": 64,
      "minItems": 1,
      "uniqueItems": true
    },
    "model_view_id": {
      "description": "활성화 없이 사용할 모델 뷰포트 GUID. Layout·Detail에서도 지정 가능.",
      "type": "string"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "모든 타일의 최상위 객체 GUID 1..4096개. 블록 인스턴스 포함. 타일별 object_ids와 동시 지정 불가.",
      "maxItems": 4096,
      "minItems": 1,
      "uniqueItems": true
    },
    "preset": {
      "anyOf": [
        {
          "const": "iso_4",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "\"iso_4\" 지정 시 views 생략 가능하며 iso_ne/iso_nw/iso_se/iso_sw 4개 타일(2열)로 자동 확장."
    },
    "scene_id": {
      "description": "모든 타일에 적용할 Scene ID(object_ids/holon_ids/group_ids와 동시 지정 불가).",
      "type": "string"
    },
    "views": {
      "description": "타일 1..16개. preset=\"iso_4\"를 지정하지 않은 경우 필수. 타일별 범위가 비어 있으면 공통 범위 또는 문서 표시 상태를 사용.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "direction": {
            "description": "기본 current",
            "enum": [
              "current",
              "top",
              "bottom",
              "front",
              "back",
              "left",
              "right",
              "iso_ne",
              "iso_nw",
              "iso_se",
              "iso_sw",
              "below_ne",
              "below_nw",
              "below_se",
              "below_sw"
            ],
            "type": "string"
          },
          "display_mode": {
            "description": "inspect_03-get_document_context tool의 display_modes[].id",
            "maxLength": 512,
            "type": "string"
          },
          "frame_objects": {
            "description": "current에서 범위 객체에 맞게 확대. object_ids 필요.",
            "type": "boolean"
          },
          "label": {
            "description": "120자 이하",
            "maxLength": 120,
            "type": "string"
          },
          "object_ids": {
            "description": "최상위 객체 GUID 0..512개. 블록 인스턴스 포함.",
            "items": {
              "type": "string"
            },
            "maxItems": 512,
            "type": "array",
            "uniqueItems": true
          }
        },
        "type": "object"
      },
      "maxItems": 16,
      "minItems": 1,
      "type": "array"
    },
    "width": {
      "default": 640,
      "description": "타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 640",
      "maximum": 2048,
      "minimum": 128,
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "available_model_views": {
      "description": "`layout_not_supported` 오류 시 즉시 `model_view_id`로 지정할 수 있는 모델 뷰포트 목록.",
      "items": {
        "properties": {
          "id": {
            "type": "string"
          },
          "name": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "name"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "complete": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "image_file": {
      "description": "저장에 실패해도 PNG는 전달될 수 있다.\npath는 프로젝트 상대 경로. temp 파일은 임시 폴더에 저장되고 plan 파일은 Plan captures/에 보관된다.",
      "properties": {
        "bytes": {
          "type": "integer"
        },
        "error_code": {
          "type": "string"
        },
        "lifetime": {
          "enum": [
            "plan",
            "temp"
          ],
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "path": {
          "type": "string"
        },
        "sha256": {
          "type": "string"
        },
        "status": {
          "enum": [
            "saved",
            "error"
          ],
          "type": "string"
        }
      },
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "tiles": {
      "description": "실패한 타일도 포함.",
      "items": {
        "properties": {
          "display_mode": {
            "description": "성공한 타일에 실제로 적용된 모드.",
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "error_code": {
            "type": "string"
          },
          "index": {
            "description": "0부터 시작.",
            "type": "integer"
          },
          "message": {
            "type": "string"
          },
          "scope": {
            "properties": {
              "complete": {
                "type": "boolean"
              },
              "eligible_count": {
                "type": "integer"
              },
              "excluded_requested_ids": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "type": "object"
          },
          "status": {
            "enum": [
              "executed",
              "error"
            ],
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 12. capture_03-current_view

**beyond · RhinoTerminal**

```txt
현재 모델 뷰를 실제 뷰포트 종횡비 그대로 PNG로 캡처한다(왜곡 방지를 위해 임의 픽셀 크기 지정 대신 `scale_percent`로만 균일 배율 조정). `labels=true`를 켜면 화면 위 실제 가시 형상 표면에 번호 배지(#1..)와 GUID 매핑(`labels_legend`)을 함께 제공하는 GUID 태그 시각(vision) 캡처로 동작한다(활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림 반영, 전역 분산 배치). 대상을 지정하면 실제 선택과 카메라가 바뀌며 isolate와 display_mode도 작업 화면에 적용된다.

현재 화면만 캡처하며 객체의 저장 공간을 확인하지 않는다. 응답의 status="executed"는 캡처 실행 성공만 뜻하므로 실제 이미지에서 가림·과도한 축소 여부를 확인한다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다. 활성 Detail을 포함한 Layout 탭은 지원하지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "depth": {
      "default": 1,
      "description": "레이블 확장 깊이 1..8. · 기본값 1",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "display_mode": {
      "description": "inspect_03-get_document_context tool의 display_modes[].id",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "include_usage": {
      "description": "이미지 크기와 픽셀 기준 토큰 추정치 포함.",
      "type": "boolean"
    },
    "isolate": {
      "description": "target_ids가 필요하며 확대 전에 격리.",
      "type": "boolean"
    },
    "labels": {
      "description": "true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.",
      "type": "boolean"
    },
    "max_labels": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택으로 구역별 대표 부재를 고른다. 생략 시 50.",
      "maximum": 200,
      "minimum": 1
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    },
    "scale_percent": {
      "default": 75,
      "description": "1..100. · 기본값 75",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "target_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "선택·확대할 대상 ID를 하나 이상 지정. 생략 시 현재 구도로 캡처. labels=true이면 isolate=false여도 지정 대상이 최우선으로 라벨을 받는다."
    },
    "target_kind": {
      "description": "기본 object. 다른 종류에는 target_ids 필요. block에는 배치 객체 ID, scene에는 Scene ID 사용.",
      "enum": [
        "object",
        "group",
        "block",
        "holon",
        "scene"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "depth": {
      "default": 1,
      "description": "레이블 확장 깊이 1..8. · 기본값 1",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "display_mode": {
      "description": "inspect_03-get_document_context tool의 display_modes[].id",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "include_usage": {
      "description": "이미지 크기와 픽셀 기준 토큰 추정치 포함.",
      "type": "boolean"
    },
    "isolate": {
      "description": "target_ids가 필요하며 확대 전에 격리.",
      "type": "boolean"
    },
    "labels": {
      "description": "true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.",
      "type": "boolean"
    },
    "max_labels": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택으로 구역별 대표 부재를 고른다. 생략 시 50.",
      "maximum": 200,
      "minimum": 1
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    },
    "scale_percent": {
      "default": 75,
      "description": "1..100. · 기본값 75",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "target_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "선택·확대할 대상 ID를 하나 이상 지정. 생략 시 현재 구도로 캡처. labels=true이면 isolate=false여도 지정 대상이 최우선으로 라벨을 받는다."
    },
    "target_kind": {
      "description": "기본 object. 다른 종류에는 target_ids 필요. block에는 배치 객체 ID, scene에는 Scene ID 사용.",
      "enum": [
        "object",
        "group",
        "block",
        "holon",
        "scene"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "failed_stage": {
      "description": "validate, select, isolate, verify_selection, zoom_selected, redraw 중 실패한 단계.",
      "type": "string"
    },
    "focus_observation": {
      "properties": {
        "after_failure": {
          "properties": {
            "camera_location": {
              "description": "좌표와 프러스텀 경계는 문서 단위.",
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "camera_target": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "frustum": {
              "description": "left, right, bottom, top, near, far",
              "items": {
                "type": "number"
              },
              "maxItems": 6,
              "minItems": 6,
              "type": "array"
            },
            "observation_error": {
              "type": "string"
            },
            "parallel_projection": {
              "type": "boolean"
            },
            "viewport_id": {
              "type": "string"
            }
          },
          "type": "object"
        },
        "before_zoom": {
          "properties": {
            "camera_location": {
              "description": "좌표와 프러스텀 경계는 문서 단위.",
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "camera_target": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "frustum": {
              "description": "left, right, bottom, top, near, far",
              "items": {
                "type": "number"
              },
              "maxItems": 6,
              "minItems": 6,
              "type": "array"
            },
            "observation_error": {
              "type": "string"
            },
            "parallel_projection": {
              "type": "boolean"
            },
            "viewport_id": {
              "type": "string"
            }
          },
          "type": "object"
        },
        "target_bounds": {
          "description": "대상 합집합 경계. 좌표는 문서 단위.",
          "properties": {
            "max": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "min": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            }
          },
          "type": "object"
        },
        "target_bounds_error": {
          "type": "string"
        },
        "target_count": {
          "type": "integer"
        },
        "zoom_bounding_box": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "zoom_extents_selected": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "type": "object"
    },
    "image_file": {
      "description": "저장과 PNG 전달은 별개로 확인.\npath는 프로젝트 상대 경로. temp 파일은 임시 폴더에 저장되고 plan 파일은 Plan captures/에 보관된다.",
      "properties": {
        "bytes": {
          "type": "integer"
        },
        "error_code": {
          "type": "string"
        },
        "lifetime": {
          "enum": [
            "plan",
            "temp"
          ],
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "path": {
          "type": "string"
        },
        "sha256": {
          "type": "string"
        },
        "status": {
          "enum": [
            "saved",
            "error"
          ],
          "type": "string"
        }
      },
      "type": "object"
    },
    "labels_legend": {
      "description": "labels=true일 때 시각(vision) 이미지 위 번호 배지(#1..)와 Rhino 객체 GUID·이름·레이어·종류를 연결하는 GUID 태그 범례.",
      "properties": {
        "entries": {
          "description": "이미지 위 배지(#1..#N)와 1:1로 대응하는 범례 목록",
          "items": {
            "properties": {
              "id": {
                "description": "Rhino 객체·그룹·블록의 전체 GUID",
                "type": "string"
              },
              "kind": {
                "description": "객체 종류(예: \"Brep\", \"Extrusion\", \"Group\", \"Block\")",
                "type": "string"
              },
              "layer": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ],
                "description": "전체 레이어 경로(Group 등 레이어가 없으면 null)"
              },
              "name": {
                "description": "객체·그룹·블록 이름(없으면 \"\")",
                "type": "string"
              },
              "tag": {
                "description": "이미지 위 번호 배지(예: \"#1\")",
                "type": "string"
              }
            },
            "required": [
              "tag",
              "id",
              "name",
              "kind"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "max_labels": {
          "description": "적용된 최대 배지 수(기본 50, 최대 200)",
          "type": "integer"
        },
        "shown": {
          "description": "실제로 이미지에 그린 배지 수",
          "type": "integer"
        },
        "total": {
          "description": "근평면·활성 클리핑 평면·(불투명 뷰의) Z-Buffer 가림 필터를 통과한 가시 레이블 후보 수",
          "type": "integer"
        },
        "truncated": {
          "description": "상한·스캔 상한 또는 겹침 방지로 일부 가시 후보가 생략되었는지 여부",
          "type": "boolean"
        }
      },
      "required": [
        "max_labels",
        "total",
        "shown",
        "truncated",
        "entries"
      ],
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "null이면 뷰 변경 적용을 확인하지 못한 상태."
    },
    "requires_reconciliation": {
      "description": "true면 현재 Rhino 상태를 확인한 뒤 다음 작업을 결정.",
      "type": "boolean"
    },
    "status": {
      "type": "string"
    },
    "usage": {
      "properties": {
        "assumption": {
          "type": "string"
        },
        "estimated_image_tokens": {
          "type": "integer"
        },
        "height": {
          "type": "integer"
        },
        "patches_32px": {
          "type": "integer"
        },
        "scale_percent": {
          "type": "integer"
        },
        "width": {
          "type": "integer"
        }
      },
      "required": [
        "width",
        "height",
        "scale_percent",
        "patches_32px",
        "estimated_image_tokens",
        "assumption"
      ],
      "type": "object"
    },
    "view_change": {
      "properties": {
        "display_mode_changed": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "isolated": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "Unisolate로 가시성을 복구. 카메라와 선택은 별도로 확인."
        },
        "selection_changed": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "zoom_method": {
          "description": "bounding_box는 기본 확대 실패 후 대상 경계로 확대한 경우.",
          "enum": [
            "selected",
            "bounding_box"
          ],
          "type": "string"
        },
        "zoom_selected": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "선택 확대 또는 대체 경계 확대를 완료하면 true."
        }
      },
      "type": "object"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 13. capture_04-defined_view

**beyond · RhinoTerminal**

```txt
Named View는 저장된 카메라의 실제 종횡비 그대로 캡처하며(왜곡 방지를 위해 `scale_percent`로만 균일 배율 조정), `labels=true`를 켜면 가시 형상 표면에 번호 배지(#1..)와 GUID 매핑(`labels_legend`)을 함께 제공하는 GUID 태그 시각(vision) 캡처로 동작한다(근평면·활성 클리핑 평면·불투명 뷰 Z-Buffer 가림 반영, 전역 분산 배치). Layout은 용지와 Detail의 인쇄 설정을 사용하므로 표시 모드·Detail 레이블을 생략한다.

Layout은 현재 탭과 관계없이 명시한 시트를 캡처하며, 이미지가 개별 객체의 실제 저장 공간을 증명하지는 않는다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 Detail이 비어 있거나 잘리지 않았는지 실제 픽셀을 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "depth": {
      "default": 1,
      "description": "레이블 깊이 1..8. · 기본값 1",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "display_mode": {
      "description": "Named View 전용, 기본 Shaded\ninspect_03-get_document_context tool의 display_modes[].id",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "include_usage": {
      "description": "이미지 크기와 픽셀 기준 토큰 추정치 포함.",
      "type": "boolean"
    },
    "labels": {
      "description": "Named View 전용. true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.",
      "type": "boolean"
    },
    "max_labels": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "Named View에서 labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택 적용. 생략 시 50.",
      "maximum": 200,
      "minimum": 1
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    },
    "scale_percent": {
      "default": 75,
      "description": "1..100 범위의 상한. 전달 용량에 맞춰 더 작아질 수 있다. · 기본값 75",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "target": {
      "description": "기존 이름 또는 ID. 이름은 대소문자 무시 기준으로 하나만 일치해야 한다.",
      "type": "string"
    },
    "target_kind": {
      "enum": [
        "named_view",
        "layout"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "target",
    "target_kind"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "depth": {
      "default": 1,
      "description": "레이블 깊이 1..8. · 기본값 1",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "display_mode": {
      "description": "Named View 전용, 기본 Shaded\ninspect_03-get_document_context tool의 display_modes[].id",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "include_usage": {
      "description": "이미지 크기와 픽셀 기준 토큰 추정치 포함.",
      "type": "boolean"
    },
    "labels": {
      "description": "Named View 전용. true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.",
      "type": "boolean"
    },
    "max_labels": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "Named View에서 labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택 적용. 생략 시 50.",
      "maximum": 200,
      "minimum": 1
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    },
    "scale_percent": {
      "default": 75,
      "description": "1..100 범위의 상한. 전달 용량에 맞춰 더 작아질 수 있다. · 기본값 75",
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    },
    "target": {
      "description": "기존 이름 또는 ID. 이름은 대소문자 무시 기준으로 하나만 일치해야 한다.",
      "type": "string"
    },
    "target_kind": {
      "enum": [
        "named_view",
        "layout"
      ],
      "type": "string"
    }
  },
  "required": [
    "target",
    "target_kind"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "image_file": {
      "description": "path는 프로젝트 상대 경로. temp 파일은 임시 폴더에 저장되고 plan 파일은 Plan captures/에 보관된다.",
      "properties": {
        "bytes": {
          "type": "integer"
        },
        "error_code": {
          "type": "string"
        },
        "lifetime": {
          "enum": [
            "plan",
            "temp"
          ],
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "path": {
          "type": "string"
        },
        "sha256": {
          "type": "string"
        },
        "status": {
          "enum": [
            "saved",
            "error"
          ],
          "type": "string"
        }
      },
      "type": "object"
    },
    "labels_legend": {
      "description": "Named View에서 labels=true일 때 시각(vision) 이미지 위 번호 배지(#1..)와 Rhino 객체 GUID·이름·레이어·종류를 연결하는 GUID 태그 범례.",
      "properties": {
        "entries": {
          "description": "이미지 위 배지(#1..#N)와 1:1로 대응하는 범례 목록",
          "items": {
            "properties": {
              "id": {
                "description": "Rhino 객체·그룹·블록의 전체 GUID",
                "type": "string"
              },
              "kind": {
                "description": "객체 종류(예: \"Brep\", \"Extrusion\", \"Group\", \"Block\")",
                "type": "string"
              },
              "layer": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ],
                "description": "전체 레이어 경로(Group 등 레이어가 없으면 null)"
              },
              "name": {
                "description": "객체·그룹·블록 이름(없으면 \"\")",
                "type": "string"
              },
              "tag": {
                "description": "이미지 위 번호 배지(예: \"#1\")",
                "type": "string"
              }
            },
            "required": [
              "tag",
              "id",
              "name",
              "kind"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "max_labels": {
          "description": "적용된 최대 배지 수(기본 50, 최대 200)",
          "type": "integer"
        },
        "shown": {
          "description": "실제로 이미지에 그린 배지 수",
          "type": "integer"
        },
        "total": {
          "description": "근평면·활성 클리핑 평면·(불투명 뷰의) Z-Buffer 가림 필터를 통과한 가시 레이블 후보 수",
          "type": "integer"
        },
        "truncated": {
          "description": "상한·스캔 상한 또는 겹침 방지로 일부 가시 후보가 생략되었는지 여부",
          "type": "boolean"
        }
      },
      "required": [
        "max_labels",
        "total",
        "shown",
        "truncated",
        "entries"
      ],
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "usage": {
      "properties": {
        "assumption": {
          "type": "string"
        },
        "estimated_image_tokens": {
          "type": "integer"
        },
        "height": {
          "type": "integer"
        },
        "patches_32px": {
          "type": "integer"
        },
        "scale_percent": {
          "type": "integer"
        },
        "width": {
          "type": "integer"
        }
      },
      "required": [
        "width",
        "height",
        "scale_percent",
        "patches_32px",
        "estimated_image_tokens",
        "assumption"
      ],
      "type": "object"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 14. capture_05-zoom_image

**beyond · RhinoTerminal**

```txt
이미 저장된 캡처 PNG/JPG/WebP/BMP 또는 PDF 도면의 특정 구간을 Rhino 재캡처나 전체 페이지 PNG 변환 없이 로컬에서 바로 잘라 확인한다. PDF는 선택한 영역만 벡터 크롭 렌더링하며, 래스터 이미지는 강제 업스케일 없이 원본 픽셀을 유지한다. `regions`로 여러 부위를, `pages`로 여러 PDF 페이지를 1장 합본으로 묶어 볼 수도 있다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "crop_box": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "정규화 크롭 좌표 `[x0, y0, x1, y1]` (0.0..1.0, `x0 < x1`, `y0 < y1`). `region`·`regions`와 동시 지정 불가.",
      "maxItems": 4,
      "minItems": 4
    },
    "dpi": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "PDF 렌더링 해상도(72..600). PDF가 아니면 지정 불가. 생략·null이면 단일 전체=150, 확대 크롭=300, `pages` 다중 썸네일=120.",
      "maximum": 600,
      "minimum": 72
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "grid_overlay": {
      "default": false,
      "description": "`true`면 A1~D4 4x4 좌표 격자를 겹쳐 표시해 다음 크롭 좌표를 쉽게 정할 수 있다. · 기본값 false",
      "type": "boolean"
    },
    "image_path": {
      "description": "프로젝트 루트 기준 상대 이미지·도면 경로(PNG/JPG/WebP/BMP/PDF).",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "max_dimension": {
      "default": 1280,
      "description": "반환 PNG의 최대 가로·세로 픽셀(256..2048). · 기본값 1280",
      "maximum": 2048,
      "minimum": 256,
      "type": "integer"
    },
    "page": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "확인할 1-based PDF 페이지 번호(1 이상). PDF가 아니면 지정 불가. `pages`와 동시 지정 불가. 생략·null이면 PDF 기본값 1.",
      "minimum": 1
    },
    "pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..16개 PDF 페이지 썸네일을 1장 합본으로 패킹(`page`·`crop_box`·`region`·`regions`와 동시 지정 불가)."
    },
    "region": {
      "anyOf": [
        {
          "enum": [
            "full",
            "top_left",
            "top_right",
            "bottom_left",
            "bottom_right",
            "center"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "미리 정해진 영역 프리셋. `crop_box`·`regions`와 동시 지정 불가. 모두 생략하면 `\"full\"`."
    },
    "regions": {
      "anyOf": [
        {
          "items": {
            "anyOf": [
              {
                "additionalProperties": false,
                "properties": {
                  "crop_box": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 4,
                    "minItems": 4,
                    "type": "array"
                  },
                  "label": {
                    "maxLength": 64,
                    "type": "string"
                  }
                },
                "required": [
                  "crop_box"
                ],
                "type": "object"
              },
              {
                "additionalProperties": false,
                "properties": {
                  "label": {
                    "maxLength": 64,
                    "type": "string"
                  },
                  "region": {
                    "enum": [
                      "full",
                      "top_left",
                      "top_right",
                      "bottom_left",
                      "bottom_right",
                      "center"
                    ],
                    "type": "string"
                  }
                },
                "required": [
                  "region"
                ],
                "type": "object"
              }
            ]
          },
          "maxItems": 9,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..9개 영역을 1장 합본으로 패킹. 각 항목은 crop_box 또는 region(상호 배타)과 선택적 label 지정."
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "image_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "crop_box": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "정규화 크롭 좌표 `[x0, y0, x1, y1]` (0.0..1.0, `x0 < x1`, `y0 < y1`). `region`·`regions`와 동시 지정 불가.",
      "maxItems": 4,
      "minItems": 4
    },
    "dpi": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "PDF 렌더링 해상도(72..600). PDF가 아니면 지정 불가. 생략·null이면 단일 전체=150, 확대 크롭=300, `pages` 다중 썸네일=120.",
      "maximum": 600,
      "minimum": 72
    },
    "file_name": {
      "description": "임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.",
      "type": "string"
    },
    "grid_overlay": {
      "default": false,
      "description": "`true`면 A1~D4 4x4 좌표 격자를 겹쳐 표시해 다음 크롭 좌표를 쉽게 정할 수 있다. · 기본값 false",
      "type": "boolean"
    },
    "image_path": {
      "description": "프로젝트 루트 기준 상대 이미지·도면 경로(PNG/JPG/WebP/BMP/PDF).",
      "type": "string"
    },
    "include_image": {
      "description": "true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).",
      "type": "boolean"
    },
    "max_dimension": {
      "default": 1280,
      "description": "반환 PNG의 최대 가로·세로 픽셀(256..2048). · 기본값 1280",
      "maximum": 2048,
      "minimum": 256,
      "type": "integer"
    },
    "page": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "확인할 1-based PDF 페이지 번호(1 이상). PDF가 아니면 지정 불가. `pages`와 동시 지정 불가. 생략·null이면 PDF 기본값 1.",
      "minimum": 1
    },
    "pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..16개 PDF 페이지 썸네일을 1장 합본으로 패킹(`page`·`crop_box`·`region`·`regions`와 동시 지정 불가)."
    },
    "region": {
      "anyOf": [
        {
          "enum": [
            "full",
            "top_left",
            "top_right",
            "bottom_left",
            "bottom_right",
            "center"
          ],
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "미리 정해진 영역 프리셋. `crop_box`·`regions`와 동시 지정 불가. 모두 생략하면 `\"full\"`."
    },
    "regions": {
      "anyOf": [
        {
          "items": {
            "anyOf": [
              {
                "additionalProperties": false,
                "properties": {
                  "crop_box": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 4,
                    "minItems": 4,
                    "type": "array"
                  },
                  "label": {
                    "maxLength": 64,
                    "type": "string"
                  }
                },
                "required": [
                  "crop_box"
                ],
                "type": "object"
              },
              {
                "additionalProperties": false,
                "properties": {
                  "label": {
                    "maxLength": 64,
                    "type": "string"
                  },
                  "region": {
                    "enum": [
                      "full",
                      "top_left",
                      "top_right",
                      "bottom_left",
                      "bottom_right",
                      "center"
                    ],
                    "type": "string"
                  }
                },
                "required": [
                  "region"
                ],
                "type": "object"
              }
            ]
          },
          "maxItems": 9,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "1..9개 영역을 1장 합본으로 패킹. 각 항목은 crop_box 또는 region(상호 배타)과 선택적 label 지정."
    },
    "save_mode": {
      "description": "temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).",
      "enum": [
        "temp",
        "save"
      ],
      "type": "string"
    }
  },
  "required": [
    "image_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "crop_pixels": {
      "items": {
        "type": "integer"
      },
      "maxItems": 4,
      "minItems": 4,
      "type": "array"
    },
    "effective_dpi": {
      "type": "number"
    },
    "elapsed_ms": {
      "type": "integer"
    },
    "error_code": {
      "type": "string"
    },
    "grid_overlay": {
      "type": "boolean"
    },
    "image_file": {
      "description": "path는 프로젝트 상대 경로. temp 파일은 임시 폴더에 저장되고 plan 파일은 Plan captures/에 보관된다.",
      "properties": {
        "bytes": {
          "type": "integer"
        },
        "error_code": {
          "type": "string"
        },
        "lifetime": {
          "enum": [
            "plan",
            "temp"
          ],
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "path": {
          "type": "string"
        },
        "sha256": {
          "type": "string"
        },
        "status": {
          "enum": [
            "saved",
            "error"
          ],
          "type": "string"
        }
      },
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "normalized_box": {
      "items": {
        "type": "number"
      },
      "maxItems": 4,
      "minItems": 4,
      "type": "array"
    },
    "output_size": {
      "items": {
        "type": "integer"
      },
      "maxItems": 2,
      "minItems": 2,
      "type": "array"
    },
    "page": {
      "type": "integer"
    },
    "page_count": {
      "type": "integer"
    },
    "pages": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "render_dpi": {
      "type": "integer"
    },
    "source_path": {
      "type": "string"
    },
    "source_size": {
      "items": {
        "type": "integer"
      },
      "maxItems": 2,
      "minItems": 2,
      "type": "array"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "tiles": {
      "items": {
        "properties": {
          "crop_pixels": {
            "items": {
              "type": "integer"
            },
            "maxItems": 4,
            "minItems": 4,
            "type": "array"
          },
          "effective_dpi": {
            "type": "number"
          },
          "index": {
            "type": "integer"
          },
          "label": {
            "type": "string"
          },
          "normalized_box": {
            "items": {
              "type": "number"
            },
            "maxItems": 4,
            "minItems": 4,
            "type": "array"
          },
          "page": {
            "type": "integer"
          },
          "tile_size": {
            "items": {
              "type": "integer"
            },
            "maxItems": 2,
            "minItems": 2,
            "type": "array"
          }
        },
        "required": [
          "index",
          "label",
          "crop_pixels",
          "normalized_box",
          "tile_size"
        ],
        "type": "object"
      },
      "type": "array"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 15. connect_01-list_up

**beyond**

```txt
열린 Rhino 문서와 연결 상태를 조회한다. 이미 작업 문서의 유효한 connection_id가 있으면 매 턴 다시 호출하지 않고 그대로 재사용한다. available이면 host_id와 model_path로 connect_02-session tool에 연결을 요청한다. ready이면 connection_id로 바로 작업한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {},
  "type": "object"
}
```

</details>

<details><summary>beyond 출력 스키마</summary>

```json
{
  "properties": {
    "targets": {
      "items": {
        "properties": {
          "connection_id": {
            "type": "string"
          },
          "host_id": {
            "type": "string"
          },
          "model_path": {
            "type": "string"
          },
          "owner_busy": {
            "type": "boolean"
          },
          "owner_client": {
            "type": "string"
          },
          "owner_idle_seconds": {
            "type": "number"
          },
          "owner_pid": {
            "type": "integer"
          },
          "reason": {
            "type": "string"
          },
          "state": {
            "description": "recovering·unconfirmed이면 이전 실행 결과부터 확인한다.",
            "type": "string"
          },
          "takeover_eligible": {
            "type": "boolean"
          }
        },
        "required": [
          "state"
        ],
        "type": "object"
      },
      "type": "array"
    }
  },
  "required": [
    "targets"
  ],
  "type": "object"
}
```

</details>


### 16. connect_02-session

**beyond**

```txt
connect_01-list_up tool에서 고른 문서의 host_id와 model_path로 연결한다. 같은 문서에 이미 연결되어 있으면 기존 connection_id를 반환한다. 대상이 유휴 상태의 `in_use`(`owner_busy=false`)일 때 `takeover=true`로 안전하게 인계받을 수 있다(작업 중 `owner_busy=true`는 거부).
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "host_id": {
      "type": "string"
    },
    "model_path": {
      "type": "string"
    },
    "takeover": {
      "default": false,
      "description": "true면 다른 클라이언트가 유휴(owner_busy=false) 점유 중일 때 안전하게 인계받는다(작업 중이면 거부). · 기본값 false",
      "type": "boolean"
    }
  },
  "required": [
    "host_id",
    "model_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond 출력 스키마</summary>

```json
{
  "properties": {
    "connection_id": {
      "type": "string"
    },
    "reason": {
      "type": "string"
    },
    "state": {
      "enum": [
        "ready",
        "recovering",
        "unconfirmed"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "state"
  ],
  "type": "object"
}
```

</details>


### 17. connect_03-start_session

**beyond**

```txt
저장된 .3dm을 새 Rhino 창에서 연다. 시작을 기다리는 중이면 같은 경로와 request_id로 조회한다. 독립 실행이 거부되면 Rhino에서 파일을 직접 연 뒤 connect_01-list_up tool과 connect_02-session tool로 연결한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "model_path": {
      "description": "로컬 .3dm 파일의 절대 경로.",
      "type": "string"
    },
    "request_id": {
      "description": "새 창을 열 때마다 정하는 1~128자 고유 문자열.",
      "maxLength": 128,
      "minLength": 1,
      "type": "string"
    }
  },
  "required": [
    "model_path",
    "request_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond 출력 스키마</summary>

```json
{
  "properties": {
    "connection_id": {
      "type": "string"
    },
    "reason": {
      "type": "string"
    },
    "state": {
      "enum": [
        "ready",
        "recovering",
        "unconfirmed"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "state"
  ],
  "type": "object"
}
```

</details>


### 18. connect_04-disconnect

**beyond**

```txt
연결 슬롯을 해제하고 Rhino 문서는 열어 둔다. 실행 중인 호출이 끝나야 해제할 수 있다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond 출력 스키마</summary>

```json
{
  "properties": {
    "reason": {
      "description": "연결은 해제됐지만 내부 정리 중 오류가 생긴 경우.",
      "type": "string"
    },
    "released": {
      "const": true,
      "type": "boolean"
    }
  },
  "required": [
    "released"
  ],
  "type": "object"
}
```

</details>


### 19. connect_05-close_session

**beyond**

```txt
Rhino 문서를 저장한 뒤 해당 Rhino 창을 닫는다. 같은 connection_id와 request_id로 다시 호출하면 이전 결과를 조회한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "request_id": {
      "description": "종료 요청마다 새로 정하는 1~128자 문자열.",
      "maxLength": 128,
      "minLength": 1,
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "request_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond 출력 스키마</summary>

```json
{
  "properties": {
    "reason": {
      "type": "string"
    },
    "save_request_id": {
      "description": "저장 결과가 불확실할 때 script_03-get_execution tool에 전달할 request_id.",
      "type": "string"
    },
    "status": {
      "description": "completed이면 저장, Rhino 종료, 연결 해제가 모두 끝났다.\nunconfirmed이면 먼저 같은 connection_id·request_id로 결과를 조회한다. 팝업이나 종료의 증거는 아니다. 시험 Worksession의 저장 팝업은 저장소 루트 tests/README.md#worksession-종료-확인 절차를 따른다.",
      "enum": [
        "completed",
        "closing",
        "rejected",
        "save_failed",
        "unconfirmed"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 20. context_01-get_policy

**beyond · RhinoTerminal**

```txt
Rhino 기술 자료를 조회한다. `basic`(기본값)은 공개 도구명(`beyond`는 `connect_*` 포함)·한줄 요약(`tools_summary`)과 자료 목록, `metadata`는 메타데이터 키·저장 위치·값 형식·레이어/재질 규칙, `about-rhino`는 Rhino의 Group·Block·편집 맥락과 작업 활용, `script_preset`은 작업 유형별 검증된 RhinoCode 스크립트 프리셋과 입력 규격, `rhinocode`는 RhinoCode 코드·커맨드 실행·RhinoCommon/rhinoscriptsyntax 참고 지침이다.

단일 조회(`policy`) 또는 일괄 조회(`policies`, `1`개 이상) 중 하나만 지정한다(둘 다 생략하면 `policy="basic"`). 원문 또는 구조화 JSON과 `source_refs`·`guide_version`을 반환한다.
```

<details><summary>beyond · RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "policies": false
          }
        }
      },
      {
        "not": {
          "properties": {
            "policy": false
          },
          "required": [
            "policies"
          ]
        }
      }
    ]
  },
  "properties": {
    "policies": {
      "items": {
        "enum": [
          "basic",
          "metadata",
          "about-rhino",
          "script_preset",
          "rhinocode"
        ],
        "type": "string"
      },
      "minItems": 1,
      "type": "array"
    },
    "policy": {
      "enum": [
        "basic",
        "metadata",
        "about-rhino",
        "script_preset",
        "rhinocode"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "available_policies": {
          "additionalProperties": false,
          "properties": {
            "about-rhino": {
              "type": "string"
            },
            "basic": {
              "type": "string"
            },
            "metadata": {
              "type": "string"
            },
            "rhinocode": {
              "type": "string"
            },
            "script_preset": {
              "type": "string"
            }
          },
          "required": [
            "basic",
            "metadata",
            "about-rhino",
            "script_preset",
            "rhinocode"
          ],
          "type": "object"
        },
        "guide_version": {
          "type": "string"
        },
        "selected_policy": {
          "const": "basic",
          "type": "string"
        },
        "tools": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "tools_summary": {
          "additionalProperties": {
            "type": "string"
          },
          "type": "object"
        }
      },
      "required": [
        "guide_version",
        "selected_policy",
        "available_policies",
        "tools",
        "tools_summary"
      ],
      "type": "object"
    },
    {
      "properties": {
        "guide_version": {
          "type": "string"
        },
        "policy": {
          "additionalProperties": true,
          "type": "object"
        },
        "selected_policy": {
          "const": "metadata",
          "type": "string"
        },
        "source_refs": {
          "items": {
            "properties": {
              "path": {
                "type": "string"
              },
              "sha256": {
                "type": "string"
              }
            },
            "required": [
              "path",
              "sha256"
            ],
            "type": "object"
          },
          "type": "array"
        }
      },
      "required": [
        "guide_version",
        "selected_policy",
        "policy",
        "source_refs"
      ],
      "type": "object"
    },
    {
      "properties": {
        "guide_version": {
          "type": "string"
        },
        "selected_policy": {
          "const": "about-rhino",
          "type": "string"
        },
        "source_refs": {
          "items": {
            "properties": {
              "path": {
                "type": "string"
              },
              "sha256": {
                "type": "string"
              }
            },
            "required": [
              "path",
              "sha256"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "text": {
          "type": "string"
        }
      },
      "required": [
        "guide_version",
        "selected_policy",
        "text",
        "source_refs"
      ],
      "type": "object"
    },
    {
      "properties": {
        "guide_version": {
          "type": "string"
        },
        "selected_policy": {
          "const": "script_preset",
          "type": "string"
        },
        "source_refs": {
          "items": {
            "properties": {
              "path": {
                "type": "string"
              },
              "sha256": {
                "type": "string"
              }
            },
            "required": [
              "path",
              "sha256"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "text": {
          "type": "string"
        }
      },
      "required": [
        "guide_version",
        "selected_policy",
        "text",
        "source_refs"
      ],
      "type": "object"
    },
    {
      "properties": {
        "guide_version": {
          "type": "string"
        },
        "selected_policy": {
          "const": "rhinocode",
          "type": "string"
        },
        "source_refs": {
          "items": {
            "properties": {
              "path": {
                "type": "string"
              },
              "sha256": {
                "type": "string"
              }
            },
            "required": [
              "path",
              "sha256"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "text": {
          "type": "string"
        }
      },
      "required": [
        "guide_version",
        "selected_policy",
        "text",
        "source_refs"
      ],
      "type": "object"
    },
    {
      "properties": {
        "guide_version": {
          "type": "string"
        },
        "policies": {
          "additionalProperties": false,
          "properties": {
            "about-rhino": {
              "anyOf": [
                {
                  "properties": {
                    "available_policies": {
                      "additionalProperties": false,
                      "properties": {
                        "about-rhino": {
                          "type": "string"
                        },
                        "basic": {
                          "type": "string"
                        },
                        "metadata": {
                          "type": "string"
                        },
                        "rhinocode": {
                          "type": "string"
                        },
                        "script_preset": {
                          "type": "string"
                        }
                      },
                      "required": [
                        "basic",
                        "metadata",
                        "about-rhino",
                        "script_preset",
                        "rhinocode"
                      ],
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "basic",
                      "type": "string"
                    },
                    "tools": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "tools_summary": {
                      "additionalProperties": {
                        "type": "string"
                      },
                      "type": "object"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "available_policies",
                    "tools",
                    "tools_summary"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "policy": {
                      "additionalProperties": true,
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "metadata",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "policy",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "about-rhino",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "script_preset",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "rhinocode",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                }
              ]
            },
            "basic": {
              "anyOf": [
                {
                  "properties": {
                    "available_policies": {
                      "additionalProperties": false,
                      "properties": {
                        "about-rhino": {
                          "type": "string"
                        },
                        "basic": {
                          "type": "string"
                        },
                        "metadata": {
                          "type": "string"
                        },
                        "rhinocode": {
                          "type": "string"
                        },
                        "script_preset": {
                          "type": "string"
                        }
                      },
                      "required": [
                        "basic",
                        "metadata",
                        "about-rhino",
                        "script_preset",
                        "rhinocode"
                      ],
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "basic",
                      "type": "string"
                    },
                    "tools": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "tools_summary": {
                      "additionalProperties": {
                        "type": "string"
                      },
                      "type": "object"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "available_policies",
                    "tools",
                    "tools_summary"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "policy": {
                      "additionalProperties": true,
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "metadata",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "policy",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "about-rhino",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "script_preset",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "rhinocode",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                }
              ]
            },
            "metadata": {
              "anyOf": [
                {
                  "properties": {
                    "available_policies": {
                      "additionalProperties": false,
                      "properties": {
                        "about-rhino": {
                          "type": "string"
                        },
                        "basic": {
                          "type": "string"
                        },
                        "metadata": {
                          "type": "string"
                        },
                        "rhinocode": {
                          "type": "string"
                        },
                        "script_preset": {
                          "type": "string"
                        }
                      },
                      "required": [
                        "basic",
                        "metadata",
                        "about-rhino",
                        "script_preset",
                        "rhinocode"
                      ],
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "basic",
                      "type": "string"
                    },
                    "tools": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "tools_summary": {
                      "additionalProperties": {
                        "type": "string"
                      },
                      "type": "object"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "available_policies",
                    "tools",
                    "tools_summary"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "policy": {
                      "additionalProperties": true,
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "metadata",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "policy",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "about-rhino",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "script_preset",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "rhinocode",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                }
              ]
            },
            "rhinocode": {
              "anyOf": [
                {
                  "properties": {
                    "available_policies": {
                      "additionalProperties": false,
                      "properties": {
                        "about-rhino": {
                          "type": "string"
                        },
                        "basic": {
                          "type": "string"
                        },
                        "metadata": {
                          "type": "string"
                        },
                        "rhinocode": {
                          "type": "string"
                        },
                        "script_preset": {
                          "type": "string"
                        }
                      },
                      "required": [
                        "basic",
                        "metadata",
                        "about-rhino",
                        "script_preset",
                        "rhinocode"
                      ],
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "basic",
                      "type": "string"
                    },
                    "tools": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "tools_summary": {
                      "additionalProperties": {
                        "type": "string"
                      },
                      "type": "object"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "available_policies",
                    "tools",
                    "tools_summary"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "policy": {
                      "additionalProperties": true,
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "metadata",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "policy",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "about-rhino",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "script_preset",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "rhinocode",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                }
              ]
            },
            "script_preset": {
              "anyOf": [
                {
                  "properties": {
                    "available_policies": {
                      "additionalProperties": false,
                      "properties": {
                        "about-rhino": {
                          "type": "string"
                        },
                        "basic": {
                          "type": "string"
                        },
                        "metadata": {
                          "type": "string"
                        },
                        "rhinocode": {
                          "type": "string"
                        },
                        "script_preset": {
                          "type": "string"
                        }
                      },
                      "required": [
                        "basic",
                        "metadata",
                        "about-rhino",
                        "script_preset",
                        "rhinocode"
                      ],
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "basic",
                      "type": "string"
                    },
                    "tools": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "tools_summary": {
                      "additionalProperties": {
                        "type": "string"
                      },
                      "type": "object"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "available_policies",
                    "tools",
                    "tools_summary"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "policy": {
                      "additionalProperties": true,
                      "type": "object"
                    },
                    "selected_policy": {
                      "const": "metadata",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "policy",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "about-rhino",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "script_preset",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                },
                {
                  "properties": {
                    "selected_policy": {
                      "const": "rhinocode",
                      "type": "string"
                    },
                    "source_refs": {
                      "items": {
                        "properties": {
                          "path": {
                            "type": "string"
                          },
                          "sha256": {
                            "type": "string"
                          }
                        },
                        "required": [
                          "path",
                          "sha256"
                        ],
                        "type": "object"
                      },
                      "type": "array"
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "selected_policy",
                    "text",
                    "source_refs"
                  ],
                  "type": "object"
                }
              ]
            }
          },
          "type": "object"
        },
        "selected_policies": {
          "items": {
            "enum": [
              "basic",
              "metadata",
              "about-rhino",
              "script_preset",
              "rhinocode"
            ],
            "type": "string"
          },
          "type": "array"
        }
      },
      "required": [
        "guide_version",
        "selected_policies",
        "policies"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "const": "invalid_arguments",
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "available_policies": {
      "additionalProperties": false,
      "properties": {
        "about-rhino": {
          "type": "string"
        },
        "basic": {
          "type": "string"
        },
        "metadata": {
          "type": "string"
        },
        "rhinocode": {
          "type": "string"
        },
        "script_preset": {
          "type": "string"
        }
      },
      "required": [
        "basic",
        "metadata",
        "about-rhino",
        "script_preset",
        "rhinocode"
      ],
      "type": "object"
    },
    "error_code": {
      "enum": [
        "invalid_arguments"
      ],
      "type": "string"
    },
    "guide_version": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "policies": {
      "additionalProperties": false,
      "properties": {
        "about-rhino": {
          "anyOf": [
            {
              "properties": {
                "available_policies": {
                  "additionalProperties": false,
                  "properties": {
                    "about-rhino": {
                      "type": "string"
                    },
                    "basic": {
                      "type": "string"
                    },
                    "metadata": {
                      "type": "string"
                    },
                    "rhinocode": {
                      "type": "string"
                    },
                    "script_preset": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "basic",
                    "metadata",
                    "about-rhino",
                    "script_preset",
                    "rhinocode"
                  ],
                  "type": "object"
                },
                "selected_policy": {
                  "const": "basic",
                  "type": "string"
                },
                "tools": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "tools_summary": {
                  "additionalProperties": {
                    "type": "string"
                  },
                  "type": "object"
                }
              },
              "required": [
                "selected_policy",
                "available_policies",
                "tools",
                "tools_summary"
              ],
              "type": "object"
            },
            {
              "properties": {
                "policy": {
                  "additionalProperties": true,
                  "type": "object"
                },
                "selected_policy": {
                  "const": "metadata",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                }
              },
              "required": [
                "selected_policy",
                "policy",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "about-rhino",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "script_preset",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "rhinocode",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            }
          ]
        },
        "basic": {
          "anyOf": [
            {
              "properties": {
                "available_policies": {
                  "additionalProperties": false,
                  "properties": {
                    "about-rhino": {
                      "type": "string"
                    },
                    "basic": {
                      "type": "string"
                    },
                    "metadata": {
                      "type": "string"
                    },
                    "rhinocode": {
                      "type": "string"
                    },
                    "script_preset": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "basic",
                    "metadata",
                    "about-rhino",
                    "script_preset",
                    "rhinocode"
                  ],
                  "type": "object"
                },
                "selected_policy": {
                  "const": "basic",
                  "type": "string"
                },
                "tools": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "tools_summary": {
                  "additionalProperties": {
                    "type": "string"
                  },
                  "type": "object"
                }
              },
              "required": [
                "selected_policy",
                "available_policies",
                "tools",
                "tools_summary"
              ],
              "type": "object"
            },
            {
              "properties": {
                "policy": {
                  "additionalProperties": true,
                  "type": "object"
                },
                "selected_policy": {
                  "const": "metadata",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                }
              },
              "required": [
                "selected_policy",
                "policy",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "about-rhino",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "script_preset",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "rhinocode",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            }
          ]
        },
        "metadata": {
          "anyOf": [
            {
              "properties": {
                "available_policies": {
                  "additionalProperties": false,
                  "properties": {
                    "about-rhino": {
                      "type": "string"
                    },
                    "basic": {
                      "type": "string"
                    },
                    "metadata": {
                      "type": "string"
                    },
                    "rhinocode": {
                      "type": "string"
                    },
                    "script_preset": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "basic",
                    "metadata",
                    "about-rhino",
                    "script_preset",
                    "rhinocode"
                  ],
                  "type": "object"
                },
                "selected_policy": {
                  "const": "basic",
                  "type": "string"
                },
                "tools": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "tools_summary": {
                  "additionalProperties": {
                    "type": "string"
                  },
                  "type": "object"
                }
              },
              "required": [
                "selected_policy",
                "available_policies",
                "tools",
                "tools_summary"
              ],
              "type": "object"
            },
            {
              "properties": {
                "policy": {
                  "additionalProperties": true,
                  "type": "object"
                },
                "selected_policy": {
                  "const": "metadata",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                }
              },
              "required": [
                "selected_policy",
                "policy",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "about-rhino",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "script_preset",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "rhinocode",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            }
          ]
        },
        "rhinocode": {
          "anyOf": [
            {
              "properties": {
                "available_policies": {
                  "additionalProperties": false,
                  "properties": {
                    "about-rhino": {
                      "type": "string"
                    },
                    "basic": {
                      "type": "string"
                    },
                    "metadata": {
                      "type": "string"
                    },
                    "rhinocode": {
                      "type": "string"
                    },
                    "script_preset": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "basic",
                    "metadata",
                    "about-rhino",
                    "script_preset",
                    "rhinocode"
                  ],
                  "type": "object"
                },
                "selected_policy": {
                  "const": "basic",
                  "type": "string"
                },
                "tools": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "tools_summary": {
                  "additionalProperties": {
                    "type": "string"
                  },
                  "type": "object"
                }
              },
              "required": [
                "selected_policy",
                "available_policies",
                "tools",
                "tools_summary"
              ],
              "type": "object"
            },
            {
              "properties": {
                "policy": {
                  "additionalProperties": true,
                  "type": "object"
                },
                "selected_policy": {
                  "const": "metadata",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                }
              },
              "required": [
                "selected_policy",
                "policy",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "about-rhino",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "script_preset",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "rhinocode",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            }
          ]
        },
        "script_preset": {
          "anyOf": [
            {
              "properties": {
                "available_policies": {
                  "additionalProperties": false,
                  "properties": {
                    "about-rhino": {
                      "type": "string"
                    },
                    "basic": {
                      "type": "string"
                    },
                    "metadata": {
                      "type": "string"
                    },
                    "rhinocode": {
                      "type": "string"
                    },
                    "script_preset": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "basic",
                    "metadata",
                    "about-rhino",
                    "script_preset",
                    "rhinocode"
                  ],
                  "type": "object"
                },
                "selected_policy": {
                  "const": "basic",
                  "type": "string"
                },
                "tools": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "tools_summary": {
                  "additionalProperties": {
                    "type": "string"
                  },
                  "type": "object"
                }
              },
              "required": [
                "selected_policy",
                "available_policies",
                "tools",
                "tools_summary"
              ],
              "type": "object"
            },
            {
              "properties": {
                "policy": {
                  "additionalProperties": true,
                  "type": "object"
                },
                "selected_policy": {
                  "const": "metadata",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                }
              },
              "required": [
                "selected_policy",
                "policy",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "about-rhino",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "script_preset",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            },
            {
              "properties": {
                "selected_policy": {
                  "const": "rhinocode",
                  "type": "string"
                },
                "source_refs": {
                  "items": {
                    "properties": {
                      "path": {
                        "type": "string"
                      },
                      "sha256": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "path",
                      "sha256"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                "text": {
                  "type": "string"
                }
              },
              "required": [
                "selected_policy",
                "text",
                "source_refs"
              ],
              "type": "object"
            }
          ]
        }
      },
      "type": "object"
    },
    "policy": {
      "additionalProperties": true,
      "type": "object"
    },
    "selected_policies": {
      "items": {
        "enum": [
          "basic",
          "metadata",
          "about-rhino",
          "script_preset",
          "rhinocode"
        ],
        "type": "string"
      },
      "type": "array"
    },
    "selected_policy": {
      "enum": [
        "basic",
        "metadata",
        "about-rhino",
        "script_preset",
        "rhinocode"
      ],
      "type": "string"
    },
    "source_refs": {
      "items": {
        "properties": {
          "path": {
            "type": "string"
          },
          "sha256": {
            "type": "string"
          }
        },
        "required": [
          "path",
          "sha256"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "text": {
      "type": "string"
    },
    "tools": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "tools_summary": {
      "additionalProperties": {
        "type": "string"
      },
      "type": "object"
    }
  },
  "type": "object"
}
```

</details>


### 21. context_04-get_project_info

**beyond · RhinoTerminal**

```txt
연결한 문서와 프로젝트를 조회한다. 조회 옵션(`option`)은 `project`, `document`, `layer_tree`, `named_views`, `layouts`, `current_working_plan`, `runtime`까지 7개가 있다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "files_limit": {
      "description": "등록 파일만 페이지로 읽는다. 기본 50개, 범위 1~500. offset에 읽은 개수를 더해 total까지 조회한다.",
      "maximum": 500,
      "minimum": 1,
      "type": "integer"
    },
    "files_offset": {
      "minimum": 0,
      "type": "integer"
    },
    "include_ids": {
      "description": "Plan ID, 문서 실행 번호와 RhinoCode pipe ID도 조회한다.",
      "type": "boolean"
    },
    "option": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "project",
              "document",
              "layer_tree",
              "named_views",
              "layouts",
              "current_working_plan",
              "runtime"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "세션 시작 시, `document`조회를 강력히 권한다."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "files_limit": {
      "description": "등록 파일만 페이지로 읽는다. 기본 50개, 범위 1~500. offset에 읽은 개수를 더해 total까지 조회한다.",
      "maximum": 500,
      "minimum": 1,
      "type": "integer"
    },
    "files_offset": {
      "minimum": 0,
      "type": "integer"
    },
    "include_ids": {
      "description": "Plan ID, 문서 실행 번호와 RhinoCode pipe ID도 조회한다.",
      "type": "boolean"
    },
    "option": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "project",
              "document",
              "layer_tree",
              "named_views",
              "layouts",
              "current_working_plan",
              "runtime"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "세션 시작 시, `document`조회를 강력히 권한다."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "current_working_plan": {
          "description": "현재 작업 중인 Plan·버전과 산출물 저장 경로를 함께 반환한다. Plan ID는 include_ids=true일 때 제공한다.",
          "properties": {
            "database": {
              "type": "string"
            },
            "plan": {
              "anyOf": [
                {
                  "properties": {
                    "design_rationale": {
                      "type": "string"
                    },
                    "feedback": {
                      "type": "string"
                    },
                    "goal": {
                      "type": "string"
                    },
                    "grounding": {
                      "type": "string"
                    },
                    "id": {
                      "type": "string"
                    },
                    "name": {
                      "type": "string"
                    },
                    "takeaways": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "name",
                    "grounding",
                    "goal",
                    "takeaways",
                    "design_rationale",
                    "feedback"
                  ],
                  "type": "object"
                },
                {
                  "type": "null"
                }
              ],
              "description": "선택된 Plan이 없으면 null이다."
            },
            "produced_location": {
              "properties": {
                "artifact_dir": {
                  "anyOf": [
                    {
                      "type": "string"
                    },
                    {
                      "type": "null"
                    }
                  ],
                  "description": "선택된 버전의 산출물 폴더"
                },
                "plan_artifact_dir": {
                  "anyOf": [
                    {
                      "type": "string"
                    },
                    {
                      "type": "null"
                    }
                  ],
                  "description": "Plan 전체 폴더"
                }
              },
              "required": [
                "plan_artifact_dir",
                "artifact_dir"
              ],
              "type": "object"
            },
            "read_only": {
              "type": "boolean"
            },
            "version_no": {
              "type": "integer"
            }
          },
          "required": [
            "database",
            "plan",
            "produced_location"
          ],
          "type": "object"
        },
        "document": {
          "properties": {
            "absolute_tolerance": {
              "anyOf": [
                {
                  "type": "number"
                },
                {
                  "type": "null"
                }
              ]
            },
            "angle_tolerance_radians": {
              "anyOf": [
                {
                  "type": "number"
                },
                {
                  "type": "null"
                }
              ]
            },
            "layer_count": {
              "anyOf": [
                {
                  "type": "integer"
                },
                {
                  "type": "null"
                }
              ]
            },
            "modified": {
              "anyOf": [
                {
                  "type": "boolean"
                },
                {
                  "type": "null"
                }
              ]
            },
            "object_count": {
              "anyOf": [
                {
                  "type": "integer"
                },
                {
                  "type": "null"
                }
              ]
            },
            "runtime_serial_number": {
              "anyOf": [
                {
                  "type": "integer"
                },
                {
                  "type": "null"
                }
              ]
            },
            "units": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            }
          },
          "required": [
            "units",
            "absolute_tolerance",
            "angle_tolerance_radians",
            "modified",
            "layer_count",
            "object_count"
          ],
          "type": "object"
        },
        "layer_tree": {
          "anyOf": [
            {
              "additionalProperties": {
                "additionalProperties": true,
                "type": "object"
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "document를 명시하면 레이어 트리와 이름만 담은 Named View·Layout 목록도 반환한다. 레이어 이름을 키로 쓰고 하위 레이어를 중첩한다. 말단은 {}이며 조회 실패 시 null이다. inspect_02-get_objects tool의 레이어 필터에는 부모부터 이름을 ::로 이은 전체 경로를 쓴다."
        },
        "layouts": {
          "anyOf": [
            {
              "items": {
                "properties": {
                  "id": {
                    "type": "string"
                  },
                  "name": {
                    "type": "string"
                  }
                },
                "required": [
                  "name"
                ],
                "type": "object"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "Named View와 같은 ID 규칙을 적용한다."
        },
        "named_views": {
          "anyOf": [
            {
              "items": {
                "properties": {
                  "id": {
                    "type": "string"
                  },
                  "name": {
                    "type": "string"
                  }
                },
                "required": [
                  "name"
                ],
                "type": "object"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "option을 생략하거나 document 없이 이 목록을 요청하면 ID를 포함한다. 이름과 ID는 capture_04-defined_view tool의 target에 쓸 수 있다."
        },
        "next_step_guide": {
          "type": "string"
        },
        "project": {
          "properties": {
            "file_name": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            },
            "file_path": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            },
            "files": {
              "description": "Plan·Scene에서 참조하는 프로젝트 등록 파일.",
              "items": {
                "properties": {
                  "description": {
                    "anyOf": [
                      {
                        "type": "string"
                      },
                      {
                        "type": "null"
                      }
                    ]
                  },
                  "file_id": {
                    "type": "string"
                  },
                  "file_name": {
                    "type": "string"
                  },
                  "notes": {
                    "anyOf": [
                      {
                        "type": "string"
                      },
                      {
                        "type": "null"
                      }
                    ]
                  },
                  "required_attachments": {
                    "items": {
                      "type": "string"
                    },
                    "type": "array"
                  }
                },
                "required": [
                  "file_name",
                  "description",
                  "required_attachments",
                  "notes"
                ],
                "type": "object"
              },
              "type": "array"
            },
            "files_page": {
              "properties": {
                "offset": {
                  "type": "integer"
                },
                "total": {
                  "type": "integer"
                }
              },
              "required": [
                "total",
                "offset"
              ],
              "type": "object"
            },
            "is_bound_document": {
              "type": "boolean"
            },
            "missing_required_attachments": {
              "anyOf": [
                {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "현재 열린 문서의 필수 worksession 첨부 중 누락된 목록. []는 누락 없음, null은 worksession_files 조회 실패."
            },
            "project_root": {
              "type": "string"
            },
            "worksession_files": {
              "anyOf": [
                {
                  "items": {
                    "properties": {
                      "file_path": {
                        "type": "string"
                      }
                    },
                    "required": [
                      "file_path"
                    ],
                    "type": "object"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "현재 Rhino에 첨부한 파일. []는 첨부 없음, null은 조회 실패."
            }
          },
          "required": [
            "project_root",
            "file_name",
            "file_path",
            "is_bound_document",
            "files",
            "files_page",
            "worksession_files",
            "missing_required_attachments"
          ],
          "type": "object"
        },
        "runtime": {
          "properties": {
            "python_executable": {
              "type": "string"
            },
            "rhinocode": {
              "properties": {
                "available": {
                  "type": "boolean"
                },
                "executable": {
                  "type": "string"
                },
                "languages": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "message": {
                  "type": "string"
                },
                "pipe_id": {
                  "type": "string"
                },
                "version": {}
              },
              "required": [
                "available",
                "languages"
              ],
              "type": "object"
            },
            "scratch_root": {
              "type": "string"
            },
            "slot": {
              "type": "string"
            }
          },
          "required": [
            "slot",
            "scratch_root",
            "python_executable",
            "rhinocode"
          ],
          "type": "object"
        },
        "status": {
          "const": "executed",
          "type": "string"
        },
        "warnings": {
          "description": "조회 실패나 뷰 목록 잘림을 알린다. Named View와 Layout은 각각 최대 128개다.",
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        },
        "warnings": {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      },
      "required": [
        "status",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "current_working_plan": {
      "description": "현재 작업 중인 Plan·버전과 산출물 저장 경로를 함께 반환한다. Plan ID는 include_ids=true일 때 제공한다.",
      "properties": {
        "database": {
          "type": "string"
        },
        "plan": {
          "anyOf": [
            {
              "properties": {
                "design_rationale": {
                  "type": "string"
                },
                "feedback": {
                  "type": "string"
                },
                "goal": {
                  "type": "string"
                },
                "grounding": {
                  "type": "string"
                },
                "id": {
                  "type": "string"
                },
                "name": {
                  "type": "string"
                },
                "takeaways": {
                  "type": "string"
                }
              },
              "required": [
                "name",
                "grounding",
                "goal",
                "takeaways",
                "design_rationale",
                "feedback"
              ],
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "선택된 Plan이 없으면 null이다."
        },
        "produced_location": {
          "properties": {
            "artifact_dir": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "선택된 버전의 산출물 폴더"
            },
            "plan_artifact_dir": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "Plan 전체 폴더"
            }
          },
          "required": [
            "plan_artifact_dir",
            "artifact_dir"
          ],
          "type": "object"
        },
        "read_only": {
          "type": "boolean"
        },
        "version_no": {
          "type": "integer"
        }
      },
      "required": [
        "database",
        "plan",
        "produced_location"
      ],
      "type": "object"
    },
    "document": {
      "properties": {
        "absolute_tolerance": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ]
        },
        "angle_tolerance_radians": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ]
        },
        "layer_count": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "modified": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "object_count": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "runtime_serial_number": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "units": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "units",
        "absolute_tolerance",
        "angle_tolerance_radians",
        "modified",
        "layer_count",
        "object_count"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "layer_tree": {
      "anyOf": [
        {
          "additionalProperties": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "document를 명시하면 레이어 트리와 이름만 담은 Named View·Layout 목록도 반환한다. 레이어 이름을 키로 쓰고 하위 레이어를 중첩한다. 말단은 {}이며 조회 실패 시 null이다. inspect_02-get_objects tool의 레이어 필터에는 부모부터 이름을 ::로 이은 전체 경로를 쓴다."
    },
    "layouts": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "name"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "Named View와 같은 ID 규칙을 적용한다."
    },
    "message": {
      "type": "string"
    },
    "named_views": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "name"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "option을 생략하거나 document 없이 이 목록을 요청하면 ID를 포함한다. 이름과 ID는 capture_04-defined_view tool의 target에 쓸 수 있다."
    },
    "next_step_guide": {
      "type": "string"
    },
    "project": {
      "properties": {
        "file_name": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "file_path": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "files": {
          "description": "Plan·Scene에서 참조하는 프로젝트 등록 파일.",
          "items": {
            "properties": {
              "description": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "file_id": {
                "type": "string"
              },
              "file_name": {
                "type": "string"
              },
              "notes": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "required_attachments": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "required": [
              "file_name",
              "description",
              "required_attachments",
              "notes"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "files_page": {
          "properties": {
            "offset": {
              "type": "integer"
            },
            "total": {
              "type": "integer"
            }
          },
          "required": [
            "total",
            "offset"
          ],
          "type": "object"
        },
        "is_bound_document": {
          "type": "boolean"
        },
        "missing_required_attachments": {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "현재 열린 문서의 필수 worksession 첨부 중 누락된 목록. []는 누락 없음, null은 worksession_files 조회 실패."
        },
        "project_root": {
          "type": "string"
        },
        "worksession_files": {
          "anyOf": [
            {
              "items": {
                "properties": {
                  "file_path": {
                    "type": "string"
                  }
                },
                "required": [
                  "file_path"
                ],
                "type": "object"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "현재 Rhino에 첨부한 파일. []는 첨부 없음, null은 조회 실패."
        }
      },
      "required": [
        "project_root",
        "file_name",
        "file_path",
        "is_bound_document",
        "files",
        "files_page",
        "worksession_files",
        "missing_required_attachments"
      ],
      "type": "object"
    },
    "runtime": {
      "properties": {
        "python_executable": {
          "type": "string"
        },
        "rhinocode": {
          "properties": {
            "available": {
              "type": "boolean"
            },
            "executable": {
              "type": "string"
            },
            "languages": {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            "message": {
              "type": "string"
            },
            "pipe_id": {
              "type": "string"
            },
            "version": {}
          },
          "required": [
            "available",
            "languages"
          ],
          "type": "object"
        },
        "scratch_root": {
          "type": "string"
        },
        "slot": {
          "type": "string"
        }
      },
      "required": [
        "slot",
        "scratch_root",
        "python_executable",
        "rhinocode"
      ],
      "type": "object"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "warnings": {
      "anyOf": [
        {
          "description": "조회 실패나 뷰 목록 잘림을 알린다. Named View와 Layout은 각각 최대 128개다.",
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      ]
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 22. context_05-upsert_project_file

**beyond · RhinoTerminal**

```txt
프로젝트에 파일명과 설명, 필수 worksession 첨부 파일 목록, 메모를 등록하거나 갱신한다. 기존 파일은 등록된 대소문자와 실제 저장된 필드를 돌려준다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 설명을 유지하고, 빈 문자열이면 지운다."
    },
    "file_name": {
      "description": "폴더를 제외한 파일명",
      "type": "string"
    },
    "notes": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 메모를 유지하고, 빈 문자열이면 지운다."
    },
    "required_attachments": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 목록을 유지하고, 빈 배열이면 지운다."
    }
  },
  "required": [
    "connection_id",
    "file_name"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 설명을 유지하고, 빈 문자열이면 지운다."
    },
    "file_name": {
      "description": "폴더를 제외한 파일명",
      "type": "string"
    },
    "notes": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 메모를 유지하고, 빈 문자열이면 지운다."
    },
    "required_attachments": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 기존 목록을 유지하고, 빈 배열이면 지운다."
    }
  },
  "required": [
    "file_name"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "description": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "file_id": {
          "type": "string"
        },
        "file_name": {
          "type": "string"
        },
        "notes": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "required_attachments": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "file_name",
        "description",
        "required_attachments",
        "notes"
      ],
      "type": "object"
    },
    {
      "properties": {
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "file_id": {
      "type": "string"
    },
    "file_name": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "notes": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "required_attachments": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 23. context_06-attach_references

**beyond · RhinoTerminal**

```txt
현재 Rhino worksession에 참조 `.3dm` 파일을 첨부한다. `context_04-get_project_info` tool에서 `missing_required_attachments`가 보고되면 `attach_missing_required=true`(기본값)로 호출해 필수 참조 파일을 먼저 연결한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "attach_missing_required": {
      "default": true,
      "description": "`true`면 현재 활성 문서의 `required_attachments` 중 누락된 파일을 자동으로 함께 첨부. · 기본값 true",
      "type": "boolean"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_paths": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "추가 첨부할 `.3dm` 파일 경로 배열(프로젝트 루트 기준 상대경로 또는 절대경로). 생략·null이면 필수 첨부만 처리."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "attach_missing_required": {
      "default": true,
      "description": "`true`면 현재 활성 문서의 `required_attachments` 중 누락된 파일을 자동으로 함께 첨부. · 기본값 true",
      "type": "boolean"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "file_paths": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "추가 첨부할 `.3dm` 파일 경로 배열(프로젝트 루트 기준 상대경로 또는 절대경로). 생략·null이면 필수 첨부만 처리."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "already_attached": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "attached": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "failed": {
          "items": {
            "properties": {
              "file_path": {
                "type": "string"
              },
              "message": {
                "type": "string"
              },
              "path": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "missing_on_disk": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "missing_required_attachments": {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ]
        },
        "requested_paths": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "status": {
          "const": "executed",
          "type": "string"
        },
        "worksession_files": {
          "anyOf": [
            {
              "items": {
                "properties": {
                  "file_path": {
                    "type": "string"
                  }
                },
                "required": [
                  "file_path"
                ],
                "type": "object"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "required": [
        "status",
        "requested_paths",
        "attached",
        "already_attached",
        "missing_on_disk",
        "failed",
        "worksession_files",
        "missing_required_attachments"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "next_step_guide": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "already_attached": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "attached": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "failed": {
      "items": {
        "properties": {
          "file_path": {
            "type": "string"
          },
          "message": {
            "type": "string"
          },
          "path": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "missing_on_disk": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "missing_required_attachments": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "next_step_guide": {
      "type": "string"
    },
    "requested_paths": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "worksession_files": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "file_path": {
                "type": "string"
              }
            },
            "required": [
              "file_path"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 24. diagram_01-get

**beyond · RhinoTerminal**

```txt
다이어그램의 등록 정보와 원본 유무 조회. 치수는 `dimensions`, 경로는 `paths` 그룹으로 요청한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "description": "diagram_02-list tool 또는 diagram_04-search tool의 ID를 그대로 사용.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    }
  },
  "required": [
    "connection_id",
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "description": "diagram_02-list tool 또는 diagram_04-search tool의 ID를 그대로 사용.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    }
  },
  "required": [
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "asset": {
      "properties": {
        "category": {
          "type": "string"
        },
        "dimensions_mm": {
          "properties": {
            "depth": {
              "type": "number"
            },
            "height": {
              "type": "number"
            },
            "width": {
              "type": "number"
            }
          },
          "type": "object"
        },
        "file": {
          "description": "라이브러리 기준 원본 상대 경로.",
          "type": "string"
        },
        "file_available": {
          "type": "boolean"
        },
        "name": {
          "type": "string"
        },
        "product": {
          "type": "string"
        },
        "source": {
          "additionalProperties": true,
          "type": "object"
        },
        "variant": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 25. diagram_02-list

**beyond · RhinoTerminal**

```txt
등록된 2D 다이어그램 목록. asset_id는 상세 조회와 배치에 사용한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류 전체 일치, 대소문자 무시. 기본값은 전체.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 20,
      "description": "1..50으로 보정. · 기본값 20",
      "type": "integer"
    },
    "offset": {
      "description": "다음 페이지에는 `next_offset` 사용. 기본값 0.",
      "type": "integer"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류 전체 일치, 대소문자 무시. 기본값은 전체.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 20,
      "description": "1..50으로 보정. · 기본값 20",
      "type": "integer"
    },
    "offset": {
      "description": "다음 페이지에는 `next_offset` 사용. 기본값 0.",
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "assets": {
      "items": {
        "properties": {
          "asset_id": {
            "type": "string"
          },
          "category": {
            "type": "string"
          },
          "dimensions_mm": {
            "properties": {
              "depth": {
                "type": "number"
              },
              "height": {
                "type": "number"
              },
              "width": {
                "type": "number"
              }
            },
            "type": "object"
          },
          "file_available": {
            "type": "boolean"
          },
          "name": {
            "type": "string"
          },
          "product": {
            "type": "string"
          },
          "variant": {
            "type": "string"
          }
        },
        "required": [
          "asset_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "next_offset": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ]
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 26. diagram_03-place

**beyond · RhinoTerminal**

```txt
도면 라이브러리의 SVG·DWG·DXF를 Rhino 블록으로 배치한다. 결과는 `object_guid`와 `bounds`로 확인한다.

`space`를 반드시 지정한다. 지정 공간의 좌표·문서 단위를 그대로 쓰며 현재 탭을 목적지로 쓰거나 Detail을 통해 변환하지 않는다. 응답은 같은 객체 ID에서 확인한 `space`와 PageSpace의 `layout_id`를 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "layout_id": false,
            "space": {
              "const": "ModelSpace",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "space": {
              "const": "PageSpace",
              "type": "string"
            }
          },
          "required": [
            "layout_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_id": {
      "description": "목록·검색이 반환한 asset_id.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "layout_id": {
      "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
      "type": "string"
    },
    "rotation_degrees": {
      "description": "월드 Z축 기준 각도. 기본값 0°.",
      "type": "number"
    },
    "scale": {
      "description": "양수인 균일 축척. PageSpace에서 1은 페이지 단위로 환산한 원래 크기. 기본값 1.",
      "type": "number"
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "x": {
      "description": "삽입점 x·y·z는 지정 공간의 좌표와 문서 단위. 기본값은 원점.",
      "type": "number"
    },
    "y": {
      "type": "number"
    },
    "z": {
      "type": "number"
    }
  },
  "required": [
    "connection_id",
    "asset_id",
    "space"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "layout_id": false,
            "space": {
              "const": "ModelSpace",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "space": {
              "const": "PageSpace",
              "type": "string"
            }
          },
          "required": [
            "layout_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "asset_id": {
      "description": "목록·검색이 반환한 asset_id.",
      "type": "string"
    },
    "layout_id": {
      "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
      "type": "string"
    },
    "rotation_degrees": {
      "description": "월드 Z축 기준 각도. 기본값 0°.",
      "type": "number"
    },
    "scale": {
      "description": "양수인 균일 축척. PageSpace에서 1은 페이지 단위로 환산한 원래 크기. 기본값 1.",
      "type": "number"
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "x": {
      "description": "삽입점 x·y·z는 지정 공간의 좌표와 문서 단위. 기본값은 원점.",
      "type": "number"
    },
    "y": {
      "type": "number"
    },
    "z": {
      "type": "number"
    }
  },
  "required": [
    "asset_id",
    "space"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "block_definition": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "bounds": {
          "anyOf": [
            {
              "properties": {
                "max": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                },
                "min": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                }
              },
              "required": [
                "min",
                "max"
              ],
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "definition_created": {
          "type": "boolean"
        },
        "error_code": {
          "description": "삽입·소속 미확인이고 더 구체적인 사유가 없으면 asset_placement_unconfirmed.",
          "type": "string"
        },
        "layout_id": false,
        "message": {
          "type": "string"
        },
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "object_guid": {
          "type": "string"
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "space": {
          "const": "ModelSpace",
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "object_guid",
        "space"
      ],
      "type": "object"
    },
    {
      "properties": {
        "block_definition": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "bounds": {
          "anyOf": [
            {
              "properties": {
                "max": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                },
                "min": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                }
              },
              "required": [
                "min",
                "max"
              ],
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "definition_created": {
          "type": "boolean"
        },
        "error_code": {
          "description": "삽입·소속 미확인이고 더 구체적인 사유가 없으면 asset_placement_unconfirmed.",
          "type": "string"
        },
        "layout_id": {
          "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "object_guid": {
          "type": "string"
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "space": {
          "const": "PageSpace",
          "type": "string"
        },
        "status": {
          "const": "executed",
          "type": "string"
        }
      },
      "required": [
        "status",
        "object_guid",
        "space",
        "layout_id"
      ],
      "type": "object"
    },
    {
      "properties": {
        "block_definition": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "bounds": {
          "anyOf": [
            {
              "properties": {
                "max": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                },
                "min": {
                  "items": {
                    "type": "number"
                  },
                  "maxItems": 3,
                  "minItems": 3,
                  "type": "array"
                }
              },
              "required": [
                "min",
                "max"
              ],
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "definition_created": {
          "type": "boolean"
        },
        "error_code": {
          "description": "삽입·소속 미확인이고 더 구체적인 사유가 없으면 asset_placement_unconfirmed.",
          "type": "string"
        },
        "message": {
          "type": "string"
        },
        "mutation_applied": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "null이면 변경 적용 여부 미확인."
        },
        "mutation_state": {
          "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
          "type": "string"
        },
        "object_guid": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "requires_reconciliation": {
          "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
          "type": "boolean"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "block_definition": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "bounds": {
      "anyOf": [
        {
          "properties": {
            "max": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "min": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            }
          },
          "required": [
            "min",
            "max"
          ],
          "type": "object"
        },
        {
          "type": "null"
        }
      ]
    },
    "definition_created": {
      "type": "boolean"
    },
    "error_code": {
      "description": "삽입·소속 미확인이고 더 구체적인 사유가 없으면 asset_placement_unconfirmed.",
      "type": "string"
    },
    "layout_id": {
      "anyOf": [
        false,
        {
          "description": "PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.",
          "type": "string"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "null이면 변경 적용 여부 미확인."
    },
    "mutation_state": {
      "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
      "type": "string"
    },
    "object_guid": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "requires_reconciliation": {
      "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
      "type": "boolean"
    },
    "space": {
      "enum": [
        "ModelSpace",
        "PageSpace"
      ],
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 27. diagram_04-search

**beyond · RhinoTerminal**

```txt
등록된 2D 다이어그램을 키워드·분류·최대 치수로 검색한다. asset_id는 상세 조회와 배치에 사용한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류 전체 일치, 대소문자 무시. 기본값은 전체.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 10,
      "description": "1..50으로 보정. · 기본값 10",
      "type": "integer"
    },
    "max_depth_mm": {
      "description": "등록 치수는 추정치일 수 있다. 각 한계가 0 이하면 해당 치수 필터 해제.",
      "type": "number"
    },
    "max_height_mm": {
      "type": "number"
    },
    "max_width_mm": {
      "type": "number"
    },
    "offset": {
      "description": "다음 페이지에는 같은 필터와 `next_offset` 사용. 기본값 0.",
      "type": "integer"
    },
    "query": {
      "description": "여러 검색어는 OR로 결합. 비워 두면 키워드 조건 없이 검색.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류 전체 일치, 대소문자 무시. 기본값은 전체.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "dimensions",
              "drawing",
              "metadata",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 10,
      "description": "1..50으로 보정. · 기본값 10",
      "type": "integer"
    },
    "max_depth_mm": {
      "description": "등록 치수는 추정치일 수 있다. 각 한계가 0 이하면 해당 치수 필터 해제.",
      "type": "number"
    },
    "max_height_mm": {
      "type": "number"
    },
    "max_width_mm": {
      "type": "number"
    },
    "offset": {
      "description": "다음 페이지에는 같은 필터와 `next_offset` 사용. 기본값 0.",
      "type": "integer"
    },
    "query": {
      "description": "여러 검색어는 OR로 결합. 비워 두면 키워드 조건 없이 검색.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "assets": {
      "items": {
        "properties": {
          "asset_id": {
            "type": "string"
          },
          "category": {
            "type": "string"
          },
          "dimensions_mm": {
            "properties": {
              "depth": {
                "type": "number"
              },
              "height": {
                "type": "number"
              },
              "width": {
                "type": "number"
              }
            },
            "type": "object"
          },
          "file_available": {
            "type": "boolean"
          },
          "name": {
            "type": "string"
          },
          "product": {
            "type": "string"
          },
          "variant": {
            "type": "string"
          }
        },
        "required": [
          "asset_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "next_offset": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ]
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 28. drawing_01-apply_style

**beyond · RhinoTerminal**

```txt
수동 2D 작도에 사용할 표준 D 레이어와 속성을 적용한다. 작도 전에 용도에 맞는 layer_path를 선택하고, 반환된 레이어에서 객체의 선종을 ByLayer로 사용한다. D::PlanSection은 별도다. 다른 레시피를 지정한 경우에는 layer_path를 생략한다. print_display_review가 있으면 현재 연결과 일치하는 RhinoCode에서 Document 범위의 Model·Layout 인쇄 표시를 확인하고 필요할 때 macro를 실행한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "layer_path": {
      "enum": [
        "D::Section",
        "D::Elev",
        "D::Line",
        "D::Line::Hidden",
        "D::Line::Axis",
        "D::Dim",
        "D::Annotation",
        "D::Note",
        "D::Symbol",
        "D::Hatch"
      ],
      "type": "string"
    },
    "overwrite": {
      "description": "true로 표준 D 기존 정의 덮어쓰기. 생략하면 표준 D는 보존하고 다른 레이어는 덮어쓴다.",
      "type": "boolean"
    },
    "recipe_id": {
      "description": "기본 standard_d",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "layer_path": {
      "enum": [
        "D::Section",
        "D::Elev",
        "D::Line",
        "D::Line::Hidden",
        "D::Line::Axis",
        "D::Dim",
        "D::Annotation",
        "D::Note",
        "D::Symbol",
        "D::Hatch"
      ],
      "type": "string"
    },
    "overwrite": {
      "description": "true로 표준 D 기존 정의 덮어쓰기. 생략하면 표준 D는 보존하고 다른 레이어는 덮어쓴다.",
      "type": "boolean"
    },
    "recipe_id": {
      "description": "기본 standard_d",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "layers": {
      "items": {
        "properties": {
          "linetype": {
            "type": "string"
          },
          "path": {
            "description": "inspect_02-get_objects tool의 filters.layer.include에 재사용 가능.",
            "type": "string"
          },
          "plot_weight_mm": {
            "type": "number"
          },
          "role": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "description": "unknown·partial이면 문서에 변경이 남아 있을 수 있음.",
      "type": "string"
    },
    "print_display_review": {
      "description": "연결 모델의 Document PrintDisplay 확인이 필요할 때 반환",
      "properties": {
        "macro": {
          "type": "string"
        }
      },
      "required": [
        "macro"
      ],
      "type": "object"
    },
    "requires_reconciliation": {
      "description": "true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.",
      "type": "boolean"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 29. drawing_02-get_recipe

**beyond · RhinoTerminal**

```txt
도면 스타일 레시피 조회. field_groups=["scales","parameters"]로 권장 축척·레이어·출력 설정을 확인한 뒤 같은 recipe_id를 drawing_01-apply_style tool에 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "items": {
        "enum": [
          "scales",
          "parameters",
          "source",
          "audit",
          "all"
        ],
        "type": "string"
      },
      "type": "array"
    },
    "recipe_id": {
      "description": "이미 확인한 레시피 ID 또는 drawing_05-list_recipes tool의 recipe_id.",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "recipe_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "items": {
        "enum": [
          "scales",
          "parameters",
          "source",
          "audit",
          "all"
        ],
        "type": "string"
      },
      "type": "array"
    },
    "recipe_id": {
      "description": "이미 확인한 레시피 ID 또는 drawing_05-list_recipes tool의 recipe_id.",
      "type": "string"
    }
  },
  "required": [
    "recipe_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "recipe": {
      "properties": {
        "annotations": {},
        "created_at": {},
        "description": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "display": {},
        "hatches": {},
        "layers": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "layout": {},
        "license": {},
        "linework": {},
        "name": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "output": {
          "additionalProperties": true,
          "type": "object"
        },
        "parameters": {},
        "projection": {
          "allOf": [
            {
              "properties": {
                "type": {
                  "type": "string"
                }
              },
              "type": "object"
            },
            {
              "additionalProperties": true,
              "type": "object"
            }
          ]
        },
        "recommended_scales": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "references": {},
        "review_preparation": {},
        "scales": {},
        "source": {},
        "style": {},
        "units": {},
        "updated_at": {},
        "views": {}
      },
      "type": "object"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 30. drawing_04-import_hatches

**beyond · RhinoTerminal**

```txt
등록된 PAT의 패턴 정의를 가져오고 이름 목록을 반환한다. 같은 이름이 이미 있으면 기존 정의를 재사용한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "asset_id": {
      "type": "string"
    }
  },
  "required": [
    "asset_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "patterns": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 31. drawing_05-list_recipes

**beyond · RhinoTerminal**

```txt
로드된 도면 스타일 레시피 목록. recipe_id는 drawing_02-get_recipe tool과 drawing_01-apply_style tool에서 사용.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "items": {
        "enum": [
          "scales",
          "parameters",
          "source",
          "audit",
          "all"
        ],
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "items": {
        "enum": [
          "scales",
          "parameters",
          "source",
          "audit",
          "all"
        ],
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "recipes": {
      "items": {
        "properties": {
          "annotations": {},
          "created_at": {},
          "description": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "display": {},
          "hatches": {},
          "layers": {
            "items": {
              "additionalProperties": true,
              "type": "object"
            },
            "type": "array"
          },
          "layout": {},
          "license": {},
          "linework": {},
          "name": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "output": {
            "additionalProperties": true,
            "type": "object"
          },
          "parameters": {},
          "projection": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "recipe_id": {
            "type": "string"
          },
          "recommended_scales": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "references": {},
          "review_preparation": {},
          "scales": {},
          "source": {},
          "style": {},
          "units": {},
          "updated_at": {},
          "views": {}
        },
        "required": [
          "recipe_id"
        ],
        "type": "object"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 32. drawing_06-generate_plan_section

**beyond · RhinoTerminal**

```txt
클리핑 평면에서 도면을 생성·갱신·이동한다. 단면 계산에 첨부 참조 파일의 모델 형상을 포함하거나 제외할 수 있다. Update는 기존 위치를 유지하고 Move는 원점만 바꾼다. points는 클리핑 GUID별 문서 단위 절대 좌표다. 일부 클리핑만 끝날 수 있으므로 cuts와 unconfirmed_clipping_ids를 확인한다. Move에서는 모든 클리핑의 새 원점을 지정한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "operation": {
          "const": "Create",
          "type": "string"
        }
      }
    },
    {
      "properties": {
        "operation": {
          "const": "Update",
          "type": "string"
        },
        "points": false
      }
    },
    {
      "properties": {
        "far_dark": false,
        "far_width": false,
        "hatch": false,
        "include_attachments": false,
        "near_dark": false,
        "near_width": false,
        "operation": {
          "const": "Move",
          "type": "string"
        },
        "section_width_source": false
      },
      "required": [
        "points"
      ]
    }
  ],
  "properties": {
    "clipping_ids": {
      "description": "절단 위치를 지정하는 클리핑 평면 Rhino 객체 UUID(최소 1개, 중복은 한 번만 처리). inspect_03-get_document_context tool(sections=[\"clipping_planes\"]) 또는 inspect_02-get_objects tool(filters={\"object_type\": \"ClippingPlane\"})로 조회한다.",
      "items": {
        "type": "string"
      },
      "minItems": 1,
      "type": "array"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "far_dark": {
      "description": "기본 45%, near_dark 이하",
      "type": "number"
    },
    "far_width": {
      "description": "기본 0.04 mm, near_width 이하",
      "type": "number"
    },
    "hatch": {
      "description": "기본 true, 원본 채움·형상에 따라 생성",
      "type": "boolean"
    },
    "include_attachments": {
      "description": "true: 첨부 참조 형상 포함. false: 제외. 생략하면 Create는 제외, Update는 기존 설정 유지.",
      "type": "boolean"
    },
    "near_dark": {
      "description": "기본 80%",
      "type": "number"
    },
    "near_width": {
      "description": "기본 0.09 mm",
      "type": "number"
    },
    "operation": {
      "enum": [
        "Create",
        "Update",
        "Move"
      ],
      "type": "string"
    },
    "points": {
      "additionalProperties": {
        "anyOf": [
          {
            "items": {
              "type": "number"
            },
            "maxItems": 2,
            "minItems": 2,
            "type": "array"
          },
          {
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          }
        ]
      },
      "type": "object"
    },
    "section_width_source": {
      "description": "기본 source(원본 선폭), output_layer는 D::PlanSection::Section 선폭. Update 시 선폭이 다시 계산되므로 가독성을 확인.",
      "enum": [
        "source",
        "output_layer"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "clipping_ids",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "operation": {
          "const": "Create",
          "type": "string"
        }
      }
    },
    {
      "properties": {
        "operation": {
          "const": "Update",
          "type": "string"
        },
        "points": false
      }
    },
    {
      "properties": {
        "far_dark": false,
        "far_width": false,
        "hatch": false,
        "include_attachments": false,
        "near_dark": false,
        "near_width": false,
        "operation": {
          "const": "Move",
          "type": "string"
        },
        "section_width_source": false
      },
      "required": [
        "points"
      ]
    }
  ],
  "properties": {
    "clipping_ids": {
      "description": "절단 위치를 지정하는 클리핑 평면 Rhino 객체 UUID(최소 1개, 중복은 한 번만 처리). inspect_03-get_document_context tool(sections=[\"clipping_planes\"]) 또는 inspect_02-get_objects tool(filters={\"object_type\": \"ClippingPlane\"})로 조회한다.",
      "items": {
        "type": "string"
      },
      "minItems": 1,
      "type": "array"
    },
    "far_dark": {
      "description": "기본 45%, near_dark 이하",
      "type": "number"
    },
    "far_width": {
      "description": "기본 0.04 mm, near_width 이하",
      "type": "number"
    },
    "hatch": {
      "description": "기본 true, 원본 채움·형상에 따라 생성",
      "type": "boolean"
    },
    "include_attachments": {
      "description": "true: 첨부 참조 형상 포함. false: 제외. 생략하면 Create는 제외, Update는 기존 설정 유지.",
      "type": "boolean"
    },
    "near_dark": {
      "description": "기본 80%",
      "type": "number"
    },
    "near_width": {
      "description": "기본 0.09 mm",
      "type": "number"
    },
    "operation": {
      "enum": [
        "Create",
        "Update",
        "Move"
      ],
      "type": "string"
    },
    "points": {
      "additionalProperties": {
        "anyOf": [
          {
            "items": {
              "type": "number"
            },
            "maxItems": 2,
            "minItems": 2,
            "type": "array"
          },
          {
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          }
        ]
      },
      "type": "object"
    },
    "section_width_source": {
      "description": "기본 source(원본 선폭), output_layer는 D::PlanSection::Section 선폭. Update 시 선폭이 다시 계산되므로 가독성을 확인.",
      "enum": [
        "source",
        "output_layer"
      ],
      "type": "string"
    }
  },
  "required": [
    "clipping_ids",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "completed": {
      "type": "integer"
    },
    "cuts": {
      "items": {
        "properties": {
          "cleanup_error": {
            "type": "string"
          },
          "clipping_id": {
            "type": "string"
          },
          "draw_plane": {
            "description": "원점과 축으로 표현한 실제 배치 평면",
            "properties": {
              "origin": {
                "items": {
                  "type": "number"
                },
                "maxItems": 3,
                "minItems": 3,
                "type": "array"
              },
              "xaxis": {
                "items": {
                  "type": "number"
                },
                "maxItems": 3,
                "minItems": 3,
                "type": "array"
              },
              "yaxis": {
                "items": {
                  "type": "number"
                },
                "maxItems": 3,
                "minItems": 3,
                "type": "array"
              }
            },
            "required": [
              "origin",
              "xaxis",
              "yaxis"
            ],
            "type": "object"
          },
          "error": {
            "type": "string"
          },
          "extraction": {
            "description": "Create·Update에서 실제 계산에 사용한 추출 조건",
            "properties": {
              "include_attachments": {
                "description": "Worksession 첨부 형상을 계산 범위에 허용했는지 표시",
                "type": "boolean"
              },
              "include_hidden": {
                "type": "boolean"
              },
              "include_locked": {
                "type": "boolean"
              },
              "layers": {
                "description": "계산에 사용한 원본 레이어 전체 경로",
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "source_object_count": {
                "type": "integer"
              }
            },
            "type": "object"
          },
          "mutation_state": {
            "description": "변경 후 최종 결과 미확인 시 unknown",
            "type": "string"
          },
          "name": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "object_ids": {
            "description": "생성·갱신·이동에서 관찰한 객체 GUID. unconfirmed이면 최종 문서에 남았는지 대조 필요",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "recovery": {
            "description": "추적한 변경에 대한 보상 결과. 성공해도 원자적 롤백은 보장되지 않음.",
            "properties": {
              "attempts": {
                "items": {
                  "properties": {
                    "action": {
                      "type": "string"
                    },
                    "error": {
                      "type": "string"
                    },
                    "status": {
                      "type": "string"
                    },
                    "target": {
                      "type": "string"
                    }
                  },
                  "type": "object"
                },
                "type": "array"
              },
              "mutation_state": {
                "type": "string"
              },
              "requires_reconciliation": {
                "type": "boolean"
              },
              "tracked_changes_restored": {
                "type": "boolean"
              }
            },
            "type": "object"
          },
          "report": {
            "additionalProperties": true,
            "description": "계산 단계와 제외·정리한 형상에 대한 기록",
            "type": "object"
          },
          "status": {
            "enum": [
              "completed",
              "failed",
              "skipped",
              "cancelled",
              "not_started",
              "unconfirmed"
            ],
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "requested": {
      "description": "중복을 제외한 클리핑 수",
      "type": "integer"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "description": "timeout은 120초 취소 요청 뒤 중단·정리가 확인된 경우.",
      "enum": [
        "executed",
        "partial",
        "cancelled",
        "timeout",
        "error"
      ],
      "type": "string"
    },
    "stop_reason": {
      "enum": [
        "deadline",
        "user"
      ],
      "type": "string"
    },
    "unconfirmed_clipping_ids": {
      "description": "최종 변경 상태를 확인할 수 없는 클리핑 GUID",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 33. drawing_07-export_layouts_pdf

**beyond · RhinoTerminal**

```txt
현재 문서의 Layout(RhinoPageView)을 탭 순서 또는 지정한 목록으로 일괄 PDF로 내보낸다(기본 전체 시트 래스터 출력 `raster_mode=true`, 300 dpi). 각 페이지의 용지 크기(mm)·방향·Detail 수와 빈 Detail 경고를 함께 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "layout_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "내보낼 Layout MainViewport GUID 목록(layout_names와 동시 지정 불가).",
      "minItems": 1,
      "uniqueItems": true
    },
    "layout_names": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "내보낼 Layout 이름 목록(layout_ids와 동시 지정 불가).",
      "minItems": 1,
      "uniqueItems": true
    },
    "output_path": {
      "description": "`.rhinobeyond/produced/` 또는 `.rhinobeyond/tmp/` 내부의 .pdf 저장 경로. 상대경로는 활성 Plan 폴더(미지정 시 `.rhinobeyond/tmp/exports/`) 기준. 생략 시 활성 Plan/연결 임시 폴더에 저장.",
      "type": "string"
    },
    "raster_mode": {
      "description": "true이면 전체 페이지를 래스터(300 dpi)로 출력(기본값 true). false이면 벡터 출력(음영 Detail은 Rhino가 자동 래스터화).",
      "type": "boolean"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "layout_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "내보낼 Layout MainViewport GUID 목록(layout_names와 동시 지정 불가).",
      "minItems": 1,
      "uniqueItems": true
    },
    "layout_names": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "내보낼 Layout 이름 목록(layout_ids와 동시 지정 불가).",
      "minItems": 1,
      "uniqueItems": true
    },
    "output_path": {
      "description": "`.rhinobeyond/produced/` 또는 `.rhinobeyond/tmp/` 내부의 .pdf 저장 경로. 상대경로는 활성 Plan 폴더(미지정 시 `.rhinobeyond/tmp/exports/`) 기준. 생략 시 활성 Plan/연결 임시 폴더에 저장.",
      "type": "string"
    },
    "raster_mode": {
      "description": "true이면 전체 페이지를 래스터(300 dpi)로 출력(기본값 true). false이면 벡터 출력(음영 Detail은 Rhino가 자동 래스터화).",
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "byte_size": {
      "type": "integer"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "output_path": {
      "type": "string"
    },
    "page_count": {
      "type": "integer"
    },
    "pages": {
      "items": {
        "properties": {
          "detail_count": {
            "type": "integer"
          },
          "empty_detail_warnings": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "height_mm": {
            "type": "number"
          },
          "layout_id": {
            "type": "string"
          },
          "layout_name": {
            "type": "string"
          },
          "orientation": {
            "enum": [
              "landscape",
              "portrait"
            ],
            "type": "string"
          },
          "width_mm": {
            "type": "number"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "raster_mode": {
      "type": "boolean"
    },
    "sha256": {
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 34. drawing_08-resolve_plan_section_sources

**beyond · RhinoTerminal**

```txt
PlanSection 2D 도면 객체의 `UserDictionary["ps:sources"]`를 읽어 현재 문서의 살아 있는 3D 원본 객체 GUID·이름·레이어와 누락된 원본 GUID를 조회하고, 요청 시 Rhino에서 선택한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "object_ids": {
      "description": "조회할 PlanSection 2D 도면 객체 GUID 1..4096개.",
      "items": {
        "type": "string"
      },
      "maxItems": 4096,
      "minItems": 1,
      "type": "array",
      "uniqueItems": true
    },
    "select": {
      "default": false,
      "description": "true이면 찾은 3D 원본 객체를 Rhino에서 선택한다. · 기본값 false",
      "type": "boolean"
    }
  },
  "required": [
    "connection_id",
    "object_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "object_ids": {
      "description": "조회할 PlanSection 2D 도면 객체 GUID 1..4096개.",
      "items": {
        "type": "string"
      },
      "maxItems": 4096,
      "minItems": 1,
      "type": "array",
      "uniqueItems": true
    },
    "select": {
      "default": false,
      "description": "true이면 찾은 3D 원본 객체를 Rhino에서 선택한다. · 기본값 false",
      "type": "boolean"
    }
  },
  "required": [
    "object_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "drawing_object_count": {
      "type": "integer"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "missing_source_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "selected": {
      "type": "boolean"
    },
    "source_object_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "sources": {
      "items": {
        "properties": {
          "layer_path": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "object_id": {
            "type": "string"
          },
          "source_paths": {
            "items": {
              "type": "string"
            },
            "type": "array"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 35. drawing_09-manage_layout

**beyond · RhinoTerminal**

```txt
Rhino Layout 페이지를 생성·수정·삭제한다. 작업은 Rhino Undo 기록으로 감싸며, 용지 크기·방향과 최종 레이아웃 메타데이터를 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용.",
      "type": "string"
    },
    "height_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "사용자 지정 용지 높이(mm). width_mm와 함께 지정."
    },
    "layout_id": {
      "description": "대상 Layout의 메인 뷰포트 GUID. update/delete에서 지정.",
      "type": "string"
    },
    "layout_name": {
      "description": "대상 Layout 이름(create에서는 생성 이름).",
      "type": "string"
    },
    "new_name": {
      "description": "update 시 새 Layout 이름.",
      "type": "string"
    },
    "operation": {
      "description": "수행할 작업.",
      "enum": [
        "create",
        "update",
        "delete"
      ],
      "type": "string"
    },
    "orientation": {
      "anyOf": [
        {
          "const": "landscape",
          "type": "string"
        },
        {
          "const": "portrait",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "용지 방향."
    },
    "paper_preset": {
      "anyOf": [
        {
          "const": "A4",
          "type": "string"
        },
        {
          "const": "A3",
          "type": "string"
        },
        {
          "const": "A2",
          "type": "string"
        },
        {
          "const": "A1",
          "type": "string"
        },
        {
          "const": "A0",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "ISO 용지 규격 프리셋(생략 시 기본 A4). width_mm/height_mm와 동시에 지정할 수 없다."
    },
    "width_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "사용자 지정 용지 너비(mm). height_mm와 함께 지정."
    }
  },
  "required": [
    "connection_id",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용.",
      "type": "string"
    },
    "height_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "사용자 지정 용지 높이(mm). width_mm와 함께 지정."
    },
    "layout_id": {
      "description": "대상 Layout의 메인 뷰포트 GUID. update/delete에서 지정.",
      "type": "string"
    },
    "layout_name": {
      "description": "대상 Layout 이름(create에서는 생성 이름).",
      "type": "string"
    },
    "new_name": {
      "description": "update 시 새 Layout 이름.",
      "type": "string"
    },
    "operation": {
      "description": "수행할 작업.",
      "enum": [
        "create",
        "update",
        "delete"
      ],
      "type": "string"
    },
    "orientation": {
      "anyOf": [
        {
          "const": "landscape",
          "type": "string"
        },
        {
          "const": "portrait",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "용지 방향."
    },
    "paper_preset": {
      "anyOf": [
        {
          "const": "A4",
          "type": "string"
        },
        {
          "const": "A3",
          "type": "string"
        },
        {
          "const": "A2",
          "type": "string"
        },
        {
          "const": "A1",
          "type": "string"
        },
        {
          "const": "A0",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "ISO 용지 규격 프리셋(생략 시 기본 A4). width_mm/height_mm와 동시에 지정할 수 없다."
    },
    "width_mm": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "사용자 지정 용지 너비(mm). height_mm와 함께 지정."
    }
  },
  "required": [
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "height_mm": {
      "type": "number"
    },
    "layout_id": {
      "type": "string"
    },
    "layout_name": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "orientation": {
      "enum": [
        "landscape",
        "portrait"
      ],
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "width_mm": {
      "type": "number"
    }
  },
  "type": "object"
}
```

</details>


### 36. drawing_10-manage_detail

**beyond · RhinoTerminal**

```txt
Layout 위의 Detail 뷰포트를 생성·수정·삭제한다. 용지 경계(mm)·축척·Named View·표시 모드·클리핑 평면·잠금 상태를 Rhino Undo 기록 안에서 적용하고 갱신된 Detail 메타데이터를 반환한다. `create`에서 `clipping_plane_ids`가 비어 있지 않고 `display_mode`를 생략하면 설치된 `AGENT_Section`을 사용할 수 있으면 자동 적용한다. 사용할 수 없으면 Rhino 기본 모드를 유지하고 경고를 반환한다. PlanSection 2D 도면에는 해당 문서에서 사용 가능한 Recipe 표시 모드 이름 또는 ID를 지정한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "bounds_mm": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "용지 단위(mm) Detail 경계 [x_min, y_min, x_max, y_max]."
    },
    "clipping_plane_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "Detail에 적용할 클리핑 평면 GUID 목록. []이면 Detail의 모든 클리핑을 해제."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "detail_id": {
      "description": "대상 Detail 객체 GUID. update/delete에서 필수.",
      "type": "string"
    },
    "display_mode": {
      "description": "적용할 표시 모드 이름 또는 ID. PlanSection 2D는 해당 문서에 설치된 Recipe 표시 모드, 비-PlanSection 클리핑/3D는 `AGENT_Section` 권장(`create`에서 `clipping_plane_ids` 지정 시 사용 가능한 경우 자동 적용).",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용.",
      "type": "string"
    },
    "layout_target": {
      "description": "대상 Layout의 ID 또는 이름.",
      "type": "string"
    },
    "locked": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "Detail 투영 잠금 여부."
    },
    "named_view": {
      "description": "적용할 Named View 이름 또는 ID.",
      "type": "string"
    },
    "operation": {
      "description": "수행할 작업.",
      "enum": [
        "create",
        "update",
        "delete"
      ],
      "type": "string"
    },
    "scale": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "축척 분모(예: 1:50이면 50). 평행 투영 Detail에서 적용."
    }
  },
  "required": [
    "connection_id",
    "operation",
    "layout_target"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "bounds_mm": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "용지 단위(mm) Detail 경계 [x_min, y_min, x_max, y_max]."
    },
    "clipping_plane_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "Detail에 적용할 클리핑 평면 GUID 목록. []이면 Detail의 모든 클리핑을 해제."
    },
    "detail_id": {
      "description": "대상 Detail 객체 GUID. update/delete에서 필수.",
      "type": "string"
    },
    "display_mode": {
      "description": "적용할 표시 모드 이름 또는 ID. PlanSection 2D는 해당 문서에 설치된 Recipe 표시 모드, 비-PlanSection 클리핑/3D는 `AGENT_Section` 권장(`create`에서 `clipping_plane_ids` 지정 시 사용 가능한 경우 자동 적용).",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용.",
      "type": "string"
    },
    "layout_target": {
      "description": "대상 Layout의 ID 또는 이름.",
      "type": "string"
    },
    "locked": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "Detail 투영 잠금 여부."
    },
    "named_view": {
      "description": "적용할 Named View 이름 또는 ID.",
      "type": "string"
    },
    "operation": {
      "description": "수행할 작업.",
      "enum": [
        "create",
        "update",
        "delete"
      ],
      "type": "string"
    },
    "scale": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "축척 분모(예: 1:50이면 50). 평행 투영 Detail에서 적용."
    }
  },
  "required": [
    "operation",
    "layout_target"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "bounds_mm": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 4,
          "minItems": 4,
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "camera_direction": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 3,
          "minItems": 3,
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "camera_target": {
      "anyOf": [
        {
          "items": {
            "type": "number"
          },
          "maxItems": 3,
          "minItems": 3,
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "clipping_plane_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "default_display_mode_applied": {
      "type": "string"
    },
    "detail_id": {
      "type": "string"
    },
    "display_mode": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "error_code": {
      "type": "string"
    },
    "layout_id": {
      "type": "string"
    },
    "layout_name": {
      "type": "string"
    },
    "locked": {
      "type": "boolean"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "projection": {
      "type": "string"
    },
    "scale": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 37. grasshopper_01-get_logic

**beyond · RhinoTerminal**

```txt
색인된 로직의 물리 컴포넌트·설명·메타데이터 조회. JSON 단독 항목은 메타데이터를 반환한다. 연결 관계와 실행 가능성은 별도 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "logic_id": {
      "description": "grasshopper_03-list_library tool의 `logic_names`에서 선택.",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "logic_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "logic_id": {
      "description": "grasshopper_03-list_library tool의 `logic_names`에서 선택.",
      "type": "string"
    }
  },
  "required": [
    "logic_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "all_descriptions": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "components": {
      "items": {
        "properties": {
          "category": {
            "type": "string"
          },
          "descriptions": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "name": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "error": {
      "description": "로직 미등록 시 grasshopper_03-list_library tool로 이름 조회.",
      "type": "string"
    },
    "error_code": {
      "type": "string"
    },
    "file_name": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "metadata": {
      "additionalProperties": true,
      "type": "object"
    },
    "source": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 38. grasshopper_02-list_capsules

**beyond · RhinoTerminal**

```txt
등록 캡슐의 기능과 실행 감사 상태를 최대 50개 조회한다. capsule_id로 실행한다. 포트 이름과 타입은 `field_groups: ["ports"]`로 확인한다. 정의 파일의 존재와 실행 결과는 별도 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "audited_only": {
      "type": "boolean"
    },
    "capability": {
      "description": "analyze, generate, form_find, aggregate. 대소문자 구분 없음.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "audited_only": {
      "type": "boolean"
    },
    "capability": {
      "description": "analyze, generate, form_find, aggregate. 대소문자 구분 없음.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "capsules": {
      "items": {
        "properties": {
          "audited": {
            "type": "boolean"
          },
          "capability": {
            "type": "string"
          },
          "capsule_id": {
            "description": "`audited: true`인 ID를 grasshopper_04-run_definition tool에 전달.",
            "type": "string"
          },
          "definition_file": {
            "type": "string"
          },
          "input_ports": {
            "description": "포트 이름은 실행의 `inputs`·`outputs` 키. 입력은 `required: false`일 때만 선택.",
            "items": {
              "properties": {
                "description": {
                  "type": "string"
                },
                "name": {
                  "type": "string"
                },
                "required": {
                  "type": "boolean"
                },
                "type": {
                  "description": "[] 접미사는 배열.",
                  "type": "string"
                },
                "units": {
                  "type": "string"
                }
              },
              "type": "object"
            },
            "type": "array"
          },
          "output_ports": {
            "items": {
              "properties": {
                "description": {
                  "type": "string"
                },
                "name": {
                  "type": "string"
                },
                "type": {
                  "description": "[] 접미사는 배열.",
                  "type": "string"
                },
                "units": {
                  "type": "string"
                }
              },
              "type": "object"
            },
            "type": "array"
          },
          "structure_type": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "title": {
            "type": "string"
          }
        },
        "required": [
          "capsule_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 39. grasshopper_03-list_library

**beyond · RhinoTerminal**

```txt
색인된 로직 이름 목록. `logic_names`를 grasshopper_01-get_logic tool에 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "`paths` 또는 `all`로 라이브러리 경로 포함."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "ports",
              "definition",
              "source",
              "paths",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "`paths` 또는 `all`로 라이브러리 경로 포함."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "library_dir": {
      "type": "string"
    },
    "logic_names": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "total_entries": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 40. grasshopper_04-run_definition

**beyond · RhinoTerminal**

```txt
실행 감사를 통과한 캡슐을 Rhino에서 계산한다. 출력 포트를 확인한 뒤 정의에 따라 하나의 Undo 기록으로 형상을 베이크한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "capsule_id": {
      "description": "grasshopper_02-list_capsules tool의 감사 통과 ID.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "inputs": {
      "additionalProperties": {
        "anyOf": [
          {
            "type": "number"
          },
          {
            "type": "string"
          },
          {
            "type": "boolean"
          },
          {
            "items": {
              "type": "number"
            },
            "type": "array"
          },
          {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          {
            "additionalProperties": false,
            "properties": {
              "guids": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "required": [
              "guids"
            ],
            "type": "object"
          }
        ]
      },
      "description": "기존 감사 대상 정의의 `ALMOND_IN_` 포트 이름과 `input_ports`의 타입·단위·필수 조건을 사용한다.",
      "type": "object"
    },
    "seed": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "확률적 정의에만 정수 시드 사용"
    },
    "timeout_s": {
      "default": 60,
      "description": "솔버 시간 한도(초). 0 초과, 600 이하. · 기본값 60.0",
      "type": "number"
    }
  },
  "required": [
    "connection_id",
    "capsule_id",
    "inputs"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "capsule_id": {
      "description": "grasshopper_02-list_capsules tool의 감사 통과 ID.",
      "type": "string"
    },
    "inputs": {
      "additionalProperties": {
        "anyOf": [
          {
            "type": "number"
          },
          {
            "type": "string"
          },
          {
            "type": "boolean"
          },
          {
            "items": {
              "type": "number"
            },
            "type": "array"
          },
          {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          {
            "additionalProperties": false,
            "properties": {
              "guids": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "required": [
              "guids"
            ],
            "type": "object"
          }
        ]
      },
      "description": "기존 감사 대상 정의의 `ALMOND_IN_` 포트 이름과 `input_ports`의 타입·단위·필수 조건을 사용한다.",
      "type": "object"
    },
    "seed": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "확률적 정의에만 정수 시드 사용"
    },
    "timeout_s": {
      "default": 60,
      "description": "솔버 시간 한도(초). 0 초과, 600 이하. · 기본값 60.0",
      "type": "number"
    }
  },
  "required": [
    "capsule_id",
    "inputs"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "analysis_method": {
      "type": "string"
    },
    "available_capsules": {
      "description": "미등록 ID 요청 시 반환. 감사 상태는 목록에서 확인.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "baked_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "confidence": {
      "description": "매니페스트 선언 기준: api/high, template/medium, rule_based/low",
      "type": "string"
    },
    "error": {},
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "description": "`unknown`이면 문서에 변경이 남을 수 있음.",
      "enum": [
        "none",
        "completed",
        "rolled_back",
        "unknown"
      ],
      "type": "string"
    },
    "outputs": {
      "additionalProperties": true,
      "description": "값의 의미·타입·단위는 캡슐 포트 계약을 따름",
      "type": "object"
    },
    "requires_reconciliation": {
      "description": "true 또는 응답 유실 시 `baked_guids`와 실제 문서 확인 후 재시도 판단.",
      "type": "boolean"
    },
    "status": {
      "type": "string"
    },
    "valid_inputs": {
      "description": "입력 검증 실패 시 유효한 입력 포트 이름.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 41. inspect_01-analyze_nested_blocks

**beyond · RhinoTerminal**

```txt
outline은 중첩 블록 구조를 조회한다. resolve-block은 경로 끝의 블록 인스턴스가 사용하는 공유 정의의 영향 범위와 참조·링크 제한을 조회한다. 후속 조회에 ID가 필요하면 include_ids=true를 지정한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.",
      "type": "string"
    },
    "include_ids": {
      "type": "boolean"
    },
    "mode": {
      "enum": [
        "outline",
        "resolve-block"
      ],
      "type": "string"
    },
    "options": {
      "additionalProperties": true,
      "description": "outline은 최상위 객체 GUID 목록 ids 또는 최상위부터 이어지는 경로 path를 받는다. 둘 다 생략하면 scope=selected(기본)·viewport·document 중 사용.\ndepth 0..64(기본 64), max_items 1..5000(기본 200), max_bytes 2048..262144(기본 48000).\nfield_groups: summary(기본), objects, annotations, transforms. annotation_layer는 TextDot 레이어 필터. field_groups 생략 시 include_geometry·annotations로 상세 조회.\nresolve-block의 options에는 최상위부터 대상 블록 인스턴스까지 GUID 1..65개를 담은 path만 지정.\n예를 들어 최상위 블록 A 안의 블록 B에 솔리드 C가 있으면 A·B·C는 각 객체 GUID다.\nC의 outline 경로는 [A, B, C]다. field_groups=[\"objects\"], include_ids=true로 경로를 조회한다.\ninspect_02-get_objects tool의 hierarchy에서 C는 root_object_id=A, block_path_ids=[B, C]다.\nintersect_02-resolve tool이 include_block=true 검토에서 C를 반환하면 handle은 {object_id: A, path: [B, C]}다.\nC를 담은 블록 B의 정의 영향을 확인하려면 resolve-block에 path=[A, B]를 전달한다.",
      "type": "object"
    }
  },
  "required": [
    "connection_id",
    "mode",
    "options"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.",
      "type": "string"
    },
    "include_ids": {
      "type": "boolean"
    },
    "mode": {
      "enum": [
        "outline",
        "resolve-block"
      ],
      "type": "string"
    },
    "options": {
      "additionalProperties": true,
      "description": "outline은 최상위 객체 GUID 목록 ids 또는 최상위부터 이어지는 경로 path를 받는다. 둘 다 생략하면 scope=selected(기본)·viewport·document 중 사용.\ndepth 0..64(기본 64), max_items 1..5000(기본 200), max_bytes 2048..262144(기본 48000).\nfield_groups: summary(기본), objects, annotations, transforms. annotation_layer는 TextDot 레이어 필터. field_groups 생략 시 include_geometry·annotations로 상세 조회.\nresolve-block의 options에는 최상위부터 대상 블록 인스턴스까지 GUID 1..65개를 담은 path만 지정.\n예를 들어 최상위 블록 A 안의 블록 B에 솔리드 C가 있으면 A·B·C는 각 객체 GUID다.\nC의 outline 경로는 [A, B, C]다. field_groups=[\"objects\"], include_ids=true로 경로를 조회한다.\ninspect_02-get_objects tool의 hierarchy에서 C는 root_object_id=A, block_path_ids=[B, C]다.\nintersect_02-resolve tool이 include_block=true 검토에서 C를 반환하면 handle은 {object_id: A, path: [B, C]}다.\nC를 담은 블록 B의 정의 영향을 확인하려면 resolve-block에 path=[A, B]를 전달한다.",
      "type": "object"
    }
  },
  "required": [
    "mode",
    "options"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "data": {
      "properties": {
        "block_path_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "candidate_count": {
          "type": "integer"
        },
        "candidate_object_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "candidates_truncated": {
          "type": "boolean"
        },
        "definition": {
          "description": "resolve-block에서 확인한 조회 대상. 정의 배치 행렬은 행 우선 4×4 배열.",
          "type": "string"
        },
        "definition_impact": {
          "properties": {
            "affected_root_count": {
              "anyOf": [
                {
                  "type": "integer"
                },
                {
                  "type": "null"
                }
              ]
            },
            "complete": {
              "description": "영향 범위 계수 완료 여부와 반환 목록의 잘림 여부",
              "type": "boolean"
            },
            "container_definitions": {
              "items": {
                "additionalProperties": true,
                "type": "object"
              },
              "type": "array"
            },
            "container_definitions_truncated": {
              "type": "boolean"
            },
            "definition_is_reference": {
              "type": "boolean"
            },
            "limits": {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            "observed_affected_root_count": {
              "type": "integer"
            },
            "observed_occurrence_count": {
              "type": "integer"
            },
            "occurrence_count": {
              "anyOf": [
                {
                  "type": "integer"
                },
                {
                  "type": "null"
                }
              ]
            },
            "occurrences": {
              "items": {
                "additionalProperties": true,
                "type": "object"
              },
              "type": "array"
            },
            "occurrences_truncated": {
              "type": "boolean"
            },
            "source_archive_present": {
              "type": "boolean"
            },
            "update_type": {
              "type": "string"
            }
          },
          "type": "object"
        },
        "definition_to_world": {
          "items": {
            "type": "number"
          },
          "type": "array"
        },
        "depth_limited": {
          "type": "boolean"
        },
        "document_object": {
          "type": "boolean"
        },
        "editing_permission": {
          "type": "string"
        },
        "editor_owner_verified": {
          "type": "boolean"
        },
        "id": {
          "type": "string"
        },
        "items": {
          "type": "integer"
        },
        "layer": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "name": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "reason": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "records": {
          "items": {
            "properties": {
              "definition": {
                "type": "string"
              },
              "definition_to_world": {
                "description": "transforms의 행 우선 4×4 배열",
                "items": {
                  "type": "number"
                },
                "type": "array"
              },
              "geometry_to_world": {
                "items": {
                  "type": "number"
                },
                "type": "array"
              },
              "hidden": {
                "type": "boolean"
              },
              "id": {
                "description": "배치 객체 또는 정의 구성원의 ID. 편집 가능한 문서 객체 ID는 inspect_02-get_objects tool로 확인.",
                "type": "string"
              },
              "kind": {
                "enum": [
                  "summary",
                  "occurrence",
                  "owner",
                  "note",
                  "note_target"
                ],
                "type": "string"
              },
              "layer": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "locked": {
                "type": "boolean"
              },
              "member_types": {
                "additionalProperties": {
                  "type": "integer"
                },
                "type": "object"
              },
              "name": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "names": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "names_truncated": {
                "type": "boolean"
              },
              "note_id": {
                "type": "string"
              },
              "owner": {
                "description": "annotations의 소유 범위와 TextDot",
                "type": "string"
              },
              "path": {
                "description": "최상위부터 이 객체까지의 GUID. 끝이 블록 인스턴스인 경로는 resolve-block의 options.path에 재사용.",
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "point_local": {
                "items": {
                  "type": "number"
                },
                "maxItems": 3,
                "minItems": 3,
                "type": "array"
              },
              "root_count": {
                "description": "summary의 선택 범위 집계",
                "type": "integer"
              },
              "text": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "text_limited": {
                "type": "boolean"
              },
              "type": {
                "type": "string"
              },
              "types": {
                "additionalProperties": {
                  "type": "integer"
                },
                "type": "object"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "root_object_id": {
          "type": "string"
        },
        "selectable_now": {
          "type": "boolean"
        },
        "truncated": {
          "type": "boolean"
        },
        "type": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "document": {
      "properties": {
        "absolute_tolerance": {
          "description": "문서 길이 단위",
          "type": "number"
        },
        "units": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 42. inspect_02-get_objects

**beyond · RhinoTerminal**

```txt
objects는 최상위 객체 행, hierarchy는 그룹·블록 계층, summary는 레이어·객체 유형·형상 유형별 개수를 반환한다. 다음 행 페이지에는 snapshot과 next_offset, 면 편집에는 최상위 객체 ID·geometry_crc·face_index를 사용한다.

활성 뷰나 Layout의 Detail은 화면 기준 범위에 영향을 주지만, 조회 대상은 모델 객체이며 해당 Layout의 PageSpace 객체는 포함하지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "depth": {
      "description": "1..8, 루트=1(기본). 하위 깊이에는 recursive=true 필요.",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "expected_geometry_crcs": {
      "anyOf": [
        {
          "additionalProperties": {
            "maximum": 4294967295,
            "minimum": 0,
            "type": "integer"
          },
          "maxProperties": 4096,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 GUID별 CRC. 면을 이어서 조회할 때 형상이 바뀌면 거부."
    },
    "expected_model_path": {
      "description": "생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.",
      "type": "string"
    },
    "expected_snapshot": {
      "description": "offset > 0이면 첫 페이지의 snapshot 필요",
      "pattern": "^(?:[0-9a-f]{64})?$",
      "type": "string"
    },
    "face_limit": {
      "default": 128,
      "description": "1..128. objects 모드에서 사용. · 기본값 128",
      "maximum": 128,
      "minimum": 1,
      "type": "integer"
    },
    "face_offset": {
      "default": 0,
      "description": "양수이면 scope=document, object_ids 및 객체별 expected_geometry_crcs 필요 · 기본값 0",
      "maximum": 100000,
      "minimum": 0,
      "type": "integer"
    },
    "fields": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "id",
              "name",
              "layer_path",
              "object_type",
              "geometry_kind",
              "geometry_crc",
              "visible",
              "selected",
              "hidden",
              "locked",
              "bounds",
              "groups",
              "user_dictionary",
              "user_text",
              "geometry_valid",
              "solid",
              "manifold",
              "volume",
              "faces",
              "face_count"
            ],
            "type": "string"
          },
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "서로 다른 필드를 1개 이상 선택. geometry_valid, solid, manifold, volume, faces, face_count는 objects 전용. summary에서는 생략."
    },
    "filters": {
      "anyOf": [
        {
          "additionalProperties": false,
          "properties": {
            "block": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "group": {
              "additionalProperties": false,
              "allOf": [
                {
                  "if": {
                    "properties": {
                      "include": {
                        "minItems": 2
                      }
                    },
                    "required": [
                      "include"
                    ]
                  },
                  "then": {
                    "required": [
                      "include_mode"
                    ]
                  }
                },
                {
                  "if": {
                    "properties": {
                      "exclude": {
                        "minItems": 2
                      }
                    },
                    "required": [
                      "exclude"
                    ]
                  },
                  "then": {
                    "required": [
                      "exclude_mode"
                    ]
                  }
                }
              ],
              "minProperties": 1,
              "properties": {
                "exclude": {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                },
                "exclude_mode": {
                  "enum": [
                    "any",
                    "all"
                  ],
                  "type": "string"
                },
                "include": {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                },
                "include_mode": {
                  "enum": [
                    "any",
                    "all"
                  ],
                  "type": "string"
                }
              },
              "type": "object"
            },
            "layer": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "material": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "name": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "name_contains": {
              "description": "객체 이름의 부분 문자열. 256자 이하.",
              "maxLength": 256,
              "type": "string"
            },
            "object_type": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "user_dictionary": {
              "anyOf": [
                {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 16,
                  "type": "array"
                },
                {
                  "additionalProperties": false,
                  "allOf": [
                    {
                      "if": {
                        "properties": {
                          "include": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "include"
                        ]
                      },
                      "then": {
                        "required": [
                          "include_mode"
                        ]
                      }
                    },
                    {
                      "if": {
                        "properties": {
                          "exclude": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "exclude"
                        ]
                      },
                      "then": {
                        "required": [
                          "exclude_mode"
                        ]
                      }
                    }
                  ],
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "anyOf": [
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "any_of": {
                                "items": {
                                  "anyOf": [
                                    {
                                      "type": "string"
                                    },
                                    {
                                      "type": "boolean"
                                    },
                                    {
                                      "type": "number"
                                    }
                                  ]
                                },
                                "maxItems": 64,
                                "minItems": 1,
                                "type": "array"
                              },
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key",
                              "any_of"
                            ],
                            "type": "object"
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "exclude_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    },
                    "include": {
                      "anyOf": [
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "any_of": {
                                "items": {
                                  "anyOf": [
                                    {
                                      "type": "string"
                                    },
                                    {
                                      "type": "boolean"
                                    },
                                    {
                                      "type": "number"
                                    }
                                  ]
                                },
                                "maxItems": 64,
                                "minItems": 1,
                                "type": "array"
                              },
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key",
                              "any_of"
                            ],
                            "type": "object"
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "include_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    }
                  },
                  "type": "object"
                }
              ],
              "description": "속성 Floor 키 부재 예시는 exclude: [{source: \"attributes\", key: \"Floor\"}]. 빈값 비교에는 any_of: [\"\"]를 붙인다."
            },
            "user_text": {
              "anyOf": [
                {
                  "items": {
                    "anyOf": [
                      {
                        "additionalProperties": false,
                        "properties": {
                          "any_of": {
                            "items": {
                              "type": "string"
                            },
                            "maxItems": 64,
                            "minItems": 1,
                            "type": "array"
                          },
                          "key": {
                            "minLength": 1,
                            "type": "string"
                          }
                        },
                        "required": [
                          "key",
                          "any_of"
                        ],
                        "type": "object"
                      },
                      {
                        "additionalProperties": false,
                        "properties": {
                          "key": {
                            "minLength": 1,
                            "type": "string"
                          },
                          "value_state": {
                            "enum": [
                              "missing",
                              "blank",
                              "populated"
                            ],
                            "type": "string"
                          }
                        },
                        "required": [
                          "key",
                          "value_state"
                        ],
                        "type": "object"
                      }
                    ]
                  },
                  "maxItems": 16,
                  "type": "array"
                },
                {
                  "additionalProperties": false,
                  "allOf": [
                    {
                      "if": {
                        "properties": {
                          "include": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "include"
                        ]
                      },
                      "then": {
                        "required": [
                          "include_mode"
                        ]
                      }
                    },
                    {
                      "if": {
                        "properties": {
                          "exclude": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "exclude"
                        ]
                      },
                      "then": {
                        "required": [
                          "exclude_mode"
                        ]
                      }
                    }
                  ],
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "anyOf": [
                        {
                          "items": {
                            "anyOf": [
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "any_of": {
                                    "items": {
                                      "type": "string"
                                    },
                                    "maxItems": 64,
                                    "minItems": 1,
                                    "type": "array"
                                  },
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "any_of"
                                ],
                                "type": "object"
                              },
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  },
                                  "value_state": {
                                    "enum": [
                                      "missing",
                                      "blank",
                                      "populated"
                                    ],
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "value_state"
                                ],
                                "type": "object"
                              }
                            ]
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              }
                            },
                            "required": [
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "exclude_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    },
                    "include": {
                      "anyOf": [
                        {
                          "items": {
                            "anyOf": [
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "any_of": {
                                    "items": {
                                      "type": "string"
                                    },
                                    "maxItems": 64,
                                    "minItems": 1,
                                    "type": "array"
                                  },
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "any_of"
                                ],
                                "type": "object"
                              },
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  },
                                  "value_state": {
                                    "enum": [
                                      "missing",
                                      "blank",
                                      "populated"
                                    ],
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "value_state"
                                ],
                                "type": "object"
                              }
                            ]
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              }
                            },
                            "required": [
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "include_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    }
                  },
                  "type": "object"
                }
              ],
              "description": "키만 쓰면 값과 관계없이 존재를 확인한다. any_of는 공백까지 정확히 비교한다.\n예: [{key: \"construction_detail\", value_state: \"populated\"}]. missing은 키 없음, blank는 빈 문자열 또는 공백·탭·줄바꿈뿐, populated는 공백 아닌 문자가 있음."
            }
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "layer·name·object_type·block·material은 {include, exclude} 외에 단일 문자열 또는 문자열 배열 축약(include로 정규화)도 허용한다. layer는 전체 경로 또는 GUID, object_type은 Rhino ObjectType 이름과 별칭(ClippingPlane·Block·Text)을 지원한다. group과 메타데이터의 키 존재 조건은 include·exclude 각각 1..64개다.\n한쪽에 2개 이상이면 해당 mode any(하나 이상) 또는 all(모두)이 필수이며 1개일 때도 지정할 수 있다. exclude는 조건을 충족한 객체를 뺀다.\n기존 메타데이터 값 배열은 최대 16개 조건을 모두 검사한다. include·exclude의 값 비교는 각각 조건 하나를 받는다."
    },
    "group_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "maxItems": 64,
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "서로 다른 Rhino 그룹 GUID 1..64개. 현재 scope를 지정한 그룹의 멤버 합집합으로 제한한다. 숨김·잠금 멤버도 보려면 scope=document. object_ids와 함께 지정할 수 없다."
    },
    "include_geometry": {
      "description": "fields를 생략한 objects 모드에서 형상 상세를 포함. fields를 명시하면 그 목록 우선.",
      "type": "boolean"
    },
    "include_ids": {
      "type": "boolean"
    },
    "inside_window": {
      "description": "current 전용. 활성 뷰포트 경계에 걸친 바운딩 박스 포함. 클리핑 평면과 픽셀 가림은 고려하지 않으며 selected와 동시 지정 불가.",
      "type": "boolean"
    },
    "limit": {
      "default": 50,
      "description": "1..200 · 기본값 50",
      "maximum": 200,
      "minimum": 1,
      "type": "integer"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "maxItems": 4096,
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "scope=document 전용. 서로 다른 최상위 객체 GUID 1..4096개. group_ids와 동시 지정 불가."
    },
    "offset": {
      "description": "0..100000, 기본 0",
      "maximum": 100000,
      "minimum": 0,
      "type": "integer"
    },
    "recursive": {
      "description": "true이면 hierarchy로 조회하고 depth까지 블록·그룹 하위를 펼친다. summary와 함께 사용할 수 없다.",
      "type": "boolean"
    },
    "result_mode": {
      "default": "objects",
      "description": "objects는 최상위 객체의 필드와 형상 상세, hierarchy는 계층과 배치 경로, summary는 레이어·객체 유형·형상 유형별 전체·표시 개수. · 기본값 \"objects\"",
      "enum": [
        "objects",
        "hierarchy",
        "summary"
      ],
      "type": "string"
    },
    "scope": {
      "default": "current",
      "description": "기본값 \"current\". document는 숨김·잠금 포함. inside_viewport는 current 중 활성 뷰 또는 Detail과 경계 상자가 교차하는 객체.",
      "enum": [
        "current",
        "document",
        "inside_viewport"
      ],
      "type": "string"
    },
    "selected": {
      "description": "current 전용. 화면 밖에서 선택된 객체도 포함. inside_window와 동시 지정 불가.",
      "type": "boolean"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "depth": {
      "description": "1..8, 루트=1(기본). 하위 깊이에는 recursive=true 필요.",
      "maximum": 8,
      "minimum": 1,
      "type": "integer"
    },
    "expected_geometry_crcs": {
      "anyOf": [
        {
          "additionalProperties": {
            "maximum": 4294967295,
            "minimum": 0,
            "type": "integer"
          },
          "maxProperties": 4096,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 GUID별 CRC. 면을 이어서 조회할 때 형상이 바뀌면 거부."
    },
    "expected_model_path": {
      "description": "생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.",
      "type": "string"
    },
    "expected_snapshot": {
      "description": "offset > 0이면 첫 페이지의 snapshot 필요",
      "pattern": "^(?:[0-9a-f]{64})?$",
      "type": "string"
    },
    "face_limit": {
      "default": 128,
      "description": "1..128. objects 모드에서 사용. · 기본값 128",
      "maximum": 128,
      "minimum": 1,
      "type": "integer"
    },
    "face_offset": {
      "default": 0,
      "description": "양수이면 scope=document, object_ids 및 객체별 expected_geometry_crcs 필요 · 기본값 0",
      "maximum": 100000,
      "minimum": 0,
      "type": "integer"
    },
    "fields": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "id",
              "name",
              "layer_path",
              "object_type",
              "geometry_kind",
              "geometry_crc",
              "visible",
              "selected",
              "hidden",
              "locked",
              "bounds",
              "groups",
              "user_dictionary",
              "user_text",
              "geometry_valid",
              "solid",
              "manifold",
              "volume",
              "faces",
              "face_count"
            ],
            "type": "string"
          },
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "서로 다른 필드를 1개 이상 선택. geometry_valid, solid, manifold, volume, faces, face_count는 objects 전용. summary에서는 생략."
    },
    "filters": {
      "anyOf": [
        {
          "additionalProperties": false,
          "properties": {
            "block": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "group": {
              "additionalProperties": false,
              "allOf": [
                {
                  "if": {
                    "properties": {
                      "include": {
                        "minItems": 2
                      }
                    },
                    "required": [
                      "include"
                    ]
                  },
                  "then": {
                    "required": [
                      "include_mode"
                    ]
                  }
                },
                {
                  "if": {
                    "properties": {
                      "exclude": {
                        "minItems": 2
                      }
                    },
                    "required": [
                      "exclude"
                    ]
                  },
                  "then": {
                    "required": [
                      "exclude_mode"
                    ]
                  }
                }
              ],
              "minProperties": 1,
              "properties": {
                "exclude": {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                },
                "exclude_mode": {
                  "enum": [
                    "any",
                    "all"
                  ],
                  "type": "string"
                },
                "include": {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                },
                "include_mode": {
                  "enum": [
                    "any",
                    "all"
                  ],
                  "type": "string"
                }
              },
              "type": "object"
            },
            "layer": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "material": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "name": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "name_contains": {
              "description": "객체 이름의 부분 문자열. 256자 이하.",
              "maxLength": 256,
              "type": "string"
            },
            "object_type": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    },
                    "include": {
                      "items": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "maxItems": 64,
                      "minItems": 1,
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "minLength": 1,
                  "type": "string"
                },
                {
                  "items": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "maxItems": 64,
                  "minItems": 1,
                  "type": "array"
                }
              ]
            },
            "user_dictionary": {
              "anyOf": [
                {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 16,
                  "type": "array"
                },
                {
                  "additionalProperties": false,
                  "allOf": [
                    {
                      "if": {
                        "properties": {
                          "include": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "include"
                        ]
                      },
                      "then": {
                        "required": [
                          "include_mode"
                        ]
                      }
                    },
                    {
                      "if": {
                        "properties": {
                          "exclude": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "exclude"
                        ]
                      },
                      "then": {
                        "required": [
                          "exclude_mode"
                        ]
                      }
                    }
                  ],
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "anyOf": [
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "any_of": {
                                "items": {
                                  "anyOf": [
                                    {
                                      "type": "string"
                                    },
                                    {
                                      "type": "boolean"
                                    },
                                    {
                                      "type": "number"
                                    }
                                  ]
                                },
                                "maxItems": 64,
                                "minItems": 1,
                                "type": "array"
                              },
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key",
                              "any_of"
                            ],
                            "type": "object"
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "exclude_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    },
                    "include": {
                      "anyOf": [
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "any_of": {
                                "items": {
                                  "anyOf": [
                                    {
                                      "type": "string"
                                    },
                                    {
                                      "type": "boolean"
                                    },
                                    {
                                      "type": "number"
                                    }
                                  ]
                                },
                                "maxItems": 64,
                                "minItems": 1,
                                "type": "array"
                              },
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key",
                              "any_of"
                            ],
                            "type": "object"
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              },
                              "source": {
                                "enum": [
                                  "attributes",
                                  "geometry"
                                ],
                                "type": "string"
                              }
                            },
                            "required": [
                              "source",
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "include_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    }
                  },
                  "type": "object"
                }
              ],
              "description": "속성 Floor 키 부재 예시는 exclude: [{source: \"attributes\", key: \"Floor\"}]. 빈값 비교에는 any_of: [\"\"]를 붙인다."
            },
            "user_text": {
              "anyOf": [
                {
                  "items": {
                    "anyOf": [
                      {
                        "additionalProperties": false,
                        "properties": {
                          "any_of": {
                            "items": {
                              "type": "string"
                            },
                            "maxItems": 64,
                            "minItems": 1,
                            "type": "array"
                          },
                          "key": {
                            "minLength": 1,
                            "type": "string"
                          }
                        },
                        "required": [
                          "key",
                          "any_of"
                        ],
                        "type": "object"
                      },
                      {
                        "additionalProperties": false,
                        "properties": {
                          "key": {
                            "minLength": 1,
                            "type": "string"
                          },
                          "value_state": {
                            "enum": [
                              "missing",
                              "blank",
                              "populated"
                            ],
                            "type": "string"
                          }
                        },
                        "required": [
                          "key",
                          "value_state"
                        ],
                        "type": "object"
                      }
                    ]
                  },
                  "maxItems": 16,
                  "type": "array"
                },
                {
                  "additionalProperties": false,
                  "allOf": [
                    {
                      "if": {
                        "properties": {
                          "include": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "include"
                        ]
                      },
                      "then": {
                        "required": [
                          "include_mode"
                        ]
                      }
                    },
                    {
                      "if": {
                        "properties": {
                          "exclude": {
                            "minItems": 2
                          }
                        },
                        "required": [
                          "exclude"
                        ]
                      },
                      "then": {
                        "required": [
                          "exclude_mode"
                        ]
                      }
                    }
                  ],
                  "minProperties": 1,
                  "properties": {
                    "exclude": {
                      "anyOf": [
                        {
                          "items": {
                            "anyOf": [
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "any_of": {
                                    "items": {
                                      "type": "string"
                                    },
                                    "maxItems": 64,
                                    "minItems": 1,
                                    "type": "array"
                                  },
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "any_of"
                                ],
                                "type": "object"
                              },
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  },
                                  "value_state": {
                                    "enum": [
                                      "missing",
                                      "blank",
                                      "populated"
                                    ],
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "value_state"
                                ],
                                "type": "object"
                              }
                            ]
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              }
                            },
                            "required": [
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "exclude_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    },
                    "include": {
                      "anyOf": [
                        {
                          "items": {
                            "anyOf": [
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "any_of": {
                                    "items": {
                                      "type": "string"
                                    },
                                    "maxItems": 64,
                                    "minItems": 1,
                                    "type": "array"
                                  },
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "any_of"
                                ],
                                "type": "object"
                              },
                              {
                                "additionalProperties": false,
                                "properties": {
                                  "key": {
                                    "minLength": 1,
                                    "type": "string"
                                  },
                                  "value_state": {
                                    "enum": [
                                      "missing",
                                      "blank",
                                      "populated"
                                    ],
                                    "type": "string"
                                  }
                                },
                                "required": [
                                  "key",
                                  "value_state"
                                ],
                                "type": "object"
                              }
                            ]
                          },
                          "maxItems": 1,
                          "minItems": 1,
                          "type": "array"
                        },
                        {
                          "items": {
                            "additionalProperties": false,
                            "properties": {
                              "key": {
                                "minLength": 1,
                                "type": "string"
                              }
                            },
                            "required": [
                              "key"
                            ],
                            "type": "object"
                          },
                          "maxItems": 64,
                          "minItems": 1,
                          "type": "array"
                        }
                      ]
                    },
                    "include_mode": {
                      "enum": [
                        "any",
                        "all"
                      ],
                      "type": "string"
                    }
                  },
                  "type": "object"
                }
              ],
              "description": "키만 쓰면 값과 관계없이 존재를 확인한다. any_of는 공백까지 정확히 비교한다.\n예: [{key: \"construction_detail\", value_state: \"populated\"}]. missing은 키 없음, blank는 빈 문자열 또는 공백·탭·줄바꿈뿐, populated는 공백 아닌 문자가 있음."
            }
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "layer·name·object_type·block·material은 {include, exclude} 외에 단일 문자열 또는 문자열 배열 축약(include로 정규화)도 허용한다. layer는 전체 경로 또는 GUID, object_type은 Rhino ObjectType 이름과 별칭(ClippingPlane·Block·Text)을 지원한다. group과 메타데이터의 키 존재 조건은 include·exclude 각각 1..64개다.\n한쪽에 2개 이상이면 해당 mode any(하나 이상) 또는 all(모두)이 필수이며 1개일 때도 지정할 수 있다. exclude는 조건을 충족한 객체를 뺀다.\n기존 메타데이터 값 배열은 최대 16개 조건을 모두 검사한다. include·exclude의 값 비교는 각각 조건 하나를 받는다."
    },
    "group_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "maxItems": 64,
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "서로 다른 Rhino 그룹 GUID 1..64개. 현재 scope를 지정한 그룹의 멤버 합집합으로 제한한다. 숨김·잠금 멤버도 보려면 scope=document. object_ids와 함께 지정할 수 없다."
    },
    "include_geometry": {
      "description": "fields를 생략한 objects 모드에서 형상 상세를 포함. fields를 명시하면 그 목록 우선.",
      "type": "boolean"
    },
    "include_ids": {
      "type": "boolean"
    },
    "inside_window": {
      "description": "current 전용. 활성 뷰포트 경계에 걸친 바운딩 박스 포함. 클리핑 평면과 픽셀 가림은 고려하지 않으며 selected와 동시 지정 불가.",
      "type": "boolean"
    },
    "limit": {
      "default": 50,
      "description": "1..200 · 기본값 50",
      "maximum": 200,
      "minimum": 1,
      "type": "integer"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "maxItems": 4096,
          "minItems": 1,
          "type": "array",
          "uniqueItems": true
        },
        {
          "type": "null"
        }
      ],
      "description": "scope=document 전용. 서로 다른 최상위 객체 GUID 1..4096개. group_ids와 동시 지정 불가."
    },
    "offset": {
      "description": "0..100000, 기본 0",
      "maximum": 100000,
      "minimum": 0,
      "type": "integer"
    },
    "recursive": {
      "description": "true이면 hierarchy로 조회하고 depth까지 블록·그룹 하위를 펼친다. summary와 함께 사용할 수 없다.",
      "type": "boolean"
    },
    "result_mode": {
      "default": "objects",
      "description": "objects는 최상위 객체의 필드와 형상 상세, hierarchy는 계층과 배치 경로, summary는 레이어·객체 유형·형상 유형별 전체·표시 개수. · 기본값 \"objects\"",
      "enum": [
        "objects",
        "hierarchy",
        "summary"
      ],
      "type": "string"
    },
    "scope": {
      "default": "current",
      "description": "기본값 \"current\". document는 숨김·잠금 포함. inside_viewport는 current 중 활성 뷰 또는 Detail과 경계 상자가 교차하는 객체.",
      "enum": [
        "current",
        "document",
        "inside_viewport"
      ],
      "type": "string"
    },
    "selected": {
      "description": "current 전용. 화면 밖에서 선택된 객체도 포함. inside_window와 동시 지정 불가.",
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "complete": {
      "description": "계층 하위의 관찰 상태는 각 children_state 참조",
      "type": "boolean"
    },
    "cycle_limited": {
      "type": "boolean"
    },
    "depth_limited": {
      "type": "boolean"
    },
    "editing": {
      "properties": {
        "mode": {
          "type": "string"
        },
        "stable": {
          "type": "boolean"
        },
        "target": {},
        "warnings": {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "limitations": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "matched_count": {
      "type": "integer"
    },
    "membership_complete": {
      "type": "boolean"
    },
    "message": {
      "type": "string"
    },
    "next_offset": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ]
    },
    "nodes": {
      "items": {
        "properties": {
          "all_members_in_scope": {
            "anyOf": [
              {
                "type": "boolean"
              },
              {
                "type": "null"
              }
            ]
          },
          "block_path_ids": {
            "description": "최상위 아래에서 이 객체에 이르는 구성원 GUID. 최상위는 빈 배열.",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "bounds": {
            "anyOf": [
              {
                "properties": {
                  "max": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 3,
                    "minItems": 3,
                    "type": "array"
                  },
                  "min": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 3,
                    "minItems": 3,
                    "type": "array"
                  }
                },
                "required": [
                  "min",
                  "max"
                ],
                "type": "object"
              },
              {
                "type": "null"
              }
            ]
          },
          "children_state": {
            "type": "string"
          },
          "depth": {
            "type": "integer"
          },
          "document_object": {
            "type": "boolean"
          },
          "entity_kind": {
            "type": "string"
          },
          "geometry_crc": {
            "type": "integer"
          },
          "geometry_kind": {
            "type": "string"
          },
          "groups": {
            "items": {
              "additionalProperties": true,
              "type": "object"
            },
            "type": "array"
          },
          "groups_truncated": {
            "type": "boolean"
          },
          "hidden": {
            "type": "boolean"
          },
          "id": {
            "type": "string"
          },
          "layer_path": {
            "type": "string"
          },
          "locked": {
            "type": "boolean"
          },
          "matched_member_count": {
            "type": "integer"
          },
          "member_count": {
            "anyOf": [
              {
                "type": "integer"
              },
              {
                "type": "null"
              }
            ],
            "description": "전체 그룹 개수와 전체 포함 여부는 멤버십을 확인하지 못하면 null."
          },
          "membership_complete": {
            "type": "boolean"
          },
          "name": {
            "type": "string"
          },
          "number": {
            "type": "integer"
          },
          "object_type": {
            "type": "string"
          },
          "observed_member_count": {
            "type": "integer"
          },
          "parent_number": {
            "anyOf": [
              {
                "type": "integer"
              },
              {
                "type": "null"
              }
            ]
          },
          "root_object_id": {
            "description": "배치 경로의 최상위 객체 GUID. 경로 ID는 include_ids=true로 요청.",
            "type": "string"
          },
          "selected": {
            "type": "boolean"
          },
          "user_dictionary": {
            "properties": {
              "attributes": {
                "properties": {
                  "total_keys": {
                    "type": "integer"
                  },
                  "truncated": {
                    "type": "boolean"
                  },
                  "values": {
                    "additionalProperties": true,
                    "type": "object"
                  }
                },
                "type": "object"
              },
              "geometry": {
                "properties": {
                  "total_keys": {
                    "type": "integer"
                  },
                  "truncated": {
                    "type": "boolean"
                  },
                  "values": {
                    "additionalProperties": true,
                    "type": "object"
                  }
                },
                "type": "object"
              }
            },
            "type": "object"
          },
          "user_text": {
            "properties": {
              "total_keys": {
                "type": "integer"
              },
              "truncated": {
                "type": "boolean"
              },
              "values": {
                "additionalProperties": true,
                "type": "object"
              }
            },
            "type": "object"
          },
          "visible": {
            "type": "boolean"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "objects": {
      "items": {
        "properties": {
          "bounds": {
            "anyOf": [
              {
                "properties": {
                  "max": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 3,
                    "minItems": 3,
                    "type": "array"
                  },
                  "min": {
                    "items": {
                      "type": "number"
                    },
                    "maxItems": 3,
                    "minItems": 3,
                    "type": "array"
                  }
                },
                "required": [
                  "min",
                  "max"
                ],
                "type": "object"
              },
              {
                "type": "null"
              }
            ]
          },
          "face_count": {
            "type": "integer"
          },
          "face_edit_supported": {
            "type": "boolean"
          },
          "face_page": {
            "properties": {
              "complete": {
                "type": "boolean"
              },
              "next_offset": {
                "anyOf": [
                  {
                    "type": "integer"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "returned": {
                "type": "integer"
              }
            },
            "type": "object"
          },
          "faces": {
            "items": {
              "properties": {
                "bounds": {
                  "anyOf": [
                    {
                      "properties": {
                        "max": {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        },
                        "min": {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        }
                      },
                      "required": [
                        "min",
                        "max"
                      ],
                      "type": "object"
                    },
                    {
                      "type": "null"
                    }
                  ]
                },
                "face_edit_supported": {
                  "description": "기본 편집 조건만 확인한 값. 실제 편집 전에 형상 버전을 다시 검사.",
                  "type": "boolean"
                },
                "face_index": {
                  "description": "같은 관찰의 id·geometry_crc와 묶어 model_03-edit_planar_faces tool의 edits 항목에 전달",
                  "type": "integer"
                },
                "normal": {
                  "anyOf": [
                    {
                      "items": {
                        "type": "number"
                      },
                      "maxItems": 3,
                      "minItems": 3,
                      "type": "array"
                    },
                    {
                      "type": "null"
                    }
                  ]
                },
                "planar": {
                  "type": "boolean"
                },
                "plane_origin": {
                  "anyOf": [
                    {
                      "items": {
                        "type": "number"
                      },
                      "maxItems": 3,
                      "minItems": 3,
                      "type": "array"
                    },
                    {
                      "type": "null"
                    }
                  ]
                }
              },
              "type": "object"
            },
            "type": "array"
          },
          "faces_truncated": {
            "type": "boolean"
          },
          "geometry_crc": {
            "description": "면 편집과 후속 면 조회에 사용할 형상 버전",
            "type": "number"
          },
          "geometry_kind": {
            "type": "string"
          },
          "geometry_valid": {
            "type": "boolean"
          },
          "groups": {
            "items": {
              "additionalProperties": true,
              "type": "object"
            },
            "type": "array"
          },
          "groups_truncated": {
            "type": "boolean"
          },
          "hidden": {
            "type": "boolean"
          },
          "id": {
            "type": "string"
          },
          "layer_path": {
            "type": "string"
          },
          "locked": {
            "type": "boolean"
          },
          "manifold": {
            "type": "boolean"
          },
          "name": {
            "type": "string"
          },
          "object_type": {
            "type": "string"
          },
          "selected": {
            "type": "boolean"
          },
          "solid": {
            "type": "boolean"
          },
          "user_dictionary": {
            "properties": {
              "attributes": {
                "properties": {
                  "total_keys": {
                    "type": "integer"
                  },
                  "truncated": {
                    "type": "boolean"
                  },
                  "values": {
                    "additionalProperties": true,
                    "type": "object"
                  }
                },
                "type": "object"
              },
              "geometry": {
                "properties": {
                  "total_keys": {
                    "type": "integer"
                  },
                  "truncated": {
                    "type": "boolean"
                  },
                  "values": {
                    "additionalProperties": true,
                    "type": "object"
                  }
                },
                "type": "object"
              }
            },
            "type": "object"
          },
          "user_text": {
            "properties": {
              "total_keys": {
                "type": "integer"
              },
              "truncated": {
                "type": "boolean"
              },
              "values": {
                "additionalProperties": true,
                "type": "object"
              }
            },
            "type": "object"
          },
          "visible": {
            "type": "boolean"
          },
          "volume": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ],
            "description": "문서 길이 단위의 세제곱. null은 계산 실패."
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "page_complete": {
      "type": "boolean"
    },
    "snapshot": {
      "description": "후속 행 조회의 expected_snapshot에 그대로 전달",
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "summary": {
      "items": {
        "properties": {
          "geometry_kind": {
            "type": "string"
          },
          "layer_path": {
            "type": "string"
          },
          "object_count": {
            "type": "integer"
          },
          "object_type": {
            "type": "string"
          },
          "visible_count": {
            "type": "integer"
          }
        },
        "type": "object"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 43. inspect_03-get_document_context

**beyond · RhinoTerminal**

```txt
연결 문서의 상태와 Named View·Layout·레이어 계층·표시 모드를 조회한다. Named View·Layout·표시 모드는 목록별 최대 128개이며 항상 ID를 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_editor_details": {
      "description": "editor 요청 시 공급자·명령·Undo 근거 포함",
      "type": "boolean"
    },
    "include_ids": {
      "description": "뷰포트 등 선택적으로 ID를 반환하는 항목에 적용",
      "type": "boolean"
    },
    "sections": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "document",
              "viewport",
              "editor",
              "viewports",
              "named_views",
              "layouts",
              "layout_details",
              "layer_tree",
              "display_modes",
              "clipping_planes"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "기본값: document, named_views, layouts, layer_tree, display_modes. []이면 조회 항목 없음."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "include_editor_details": {
      "description": "editor 요청 시 공급자·명령·Undo 근거 포함",
      "type": "boolean"
    },
    "include_ids": {
      "description": "뷰포트 등 선택적으로 ID를 반환하는 항목에 적용",
      "type": "boolean"
    },
    "sections": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "document",
              "viewport",
              "editor",
              "viewports",
              "named_views",
              "layouts",
              "layout_details",
              "layer_tree",
              "display_modes",
              "clipping_planes"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "기본값: document, named_views, layouts, layer_tree, display_modes. []이면 조회 항목 없음."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "clipping_planes": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "clipped_viewport_ids": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "id": {
                "type": "string"
              },
              "layer_path": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "display_modes": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "description": {
                "description": "내장 모드의 기본값 기준 용도와 읽을 수 있는 현재 표시 설정. 사용자 정의 모드는 관측된 설정만 안내.",
                "type": "string"
              },
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "description"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "document": {
      "properties": {
        "absolute_tolerance": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "description": "문서 길이 단위"
        },
        "angle_tolerance": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "description": "라디안"
        },
        "layer_count": {
          "anyOf": [
            {
              "type": "number"
            },
            {
              "type": "null"
            }
          ]
        },
        "modified": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "object_count": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "units": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "type": "object"
    },
    "editor": {
      "properties": {
        "evidence": {
          "additionalProperties": true,
          "type": "object"
        },
        "mode": {
          "type": "string"
        },
        "stable": {
          "type": "boolean"
        },
        "target": {},
        "warnings": {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "layer_tree": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "layout_details": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "details": {
                "items": {
                  "properties": {
                    "bounds_mm": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 4,
                          "minItems": 4,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "camera_direction": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "camera_target": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "clipping_plane_count": {
                      "description": "`layouts` 요약 섹션에서는 반복 UUID 배열 대신 활성 클리핑 평면 개수만 반환.",
                      "type": "integer"
                    },
                    "clipping_plane_ids": {
                      "description": "`layout_details` 섹션에서 전체 클리핑 평면 GUID 배열 반환.",
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "detail_id": {
                      "type": "string"
                    },
                    "display_mode": {
                      "anyOf": [
                        {
                          "type": "string"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "locked": {
                      "type": "boolean"
                    },
                    "projection": {
                      "type": "string"
                    },
                    "scale": {
                      "anyOf": [
                        {
                          "type": "number"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    }
                  },
                  "required": [
                    "detail_id",
                    "scale",
                    "projection",
                    "display_mode",
                    "locked",
                    "bounds_mm",
                    "camera_target",
                    "camera_direction"
                  ],
                  "type": "object"
                },
                "type": "array"
              },
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "page_annotation_counts": {
                "properties": {
                  "curve_count": {
                    "type": "integer"
                  },
                  "dimension_count": {
                    "type": "integer"
                  },
                  "text_count": {
                    "type": "integer"
                  }
                },
                "required": [
                  "text_count",
                  "dimension_count",
                  "curve_count"
                ],
                "type": "object"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "layouts": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "details": {
                "items": {
                  "properties": {
                    "bounds_mm": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 4,
                          "minItems": 4,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "camera_direction": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "camera_target": {
                      "anyOf": [
                        {
                          "items": {
                            "type": "number"
                          },
                          "maxItems": 3,
                          "minItems": 3,
                          "type": "array"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "clipping_plane_count": {
                      "description": "`layouts` 요약 섹션에서는 반복 UUID 배열 대신 활성 클리핑 평면 개수만 반환.",
                      "type": "integer"
                    },
                    "clipping_plane_ids": {
                      "description": "`layout_details` 섹션에서 전체 클리핑 평면 GUID 배열 반환.",
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "detail_id": {
                      "type": "string"
                    },
                    "display_mode": {
                      "anyOf": [
                        {
                          "type": "string"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    },
                    "locked": {
                      "type": "boolean"
                    },
                    "projection": {
                      "type": "string"
                    },
                    "scale": {
                      "anyOf": [
                        {
                          "type": "number"
                        },
                        {
                          "type": "null"
                        }
                      ]
                    }
                  },
                  "required": [
                    "detail_id",
                    "scale",
                    "projection",
                    "display_mode",
                    "locked",
                    "bounds_mm",
                    "camera_target",
                    "camera_direction"
                  ],
                  "type": "object"
                },
                "type": "array"
              },
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "page_annotation_counts": {
                "properties": {
                  "curve_count": {
                    "type": "integer"
                  },
                  "dimension_count": {
                    "type": "integer"
                  },
                  "text_count": {
                    "type": "integer"
                  }
                },
                "required": [
                  "text_count",
                  "dimension_count",
                  "curve_count"
                ],
                "type": "object"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "named_views": {
      "anyOf": [
        {
          "items": {
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "type": "string"
    },
    "viewport": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ]
    },
    "viewports": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 44. intersect_01-find

**beyond · RhinoTerminal**

```txt
닫힌 솔리드에서 양의 부피가 겹치는 쌍과 형상이 완전히 동일한 쌍을 각각 센다. 완전 중복 판정은 레이어와 메타데이터에 관계없다. assessment=incomplete여도 확인된 건수는 표시하며, intersections.number=0이어도 unassessed_pairs > 0이거나 assessment=incomplete이면 간섭 없음으로 판정하지 않는다.

블록 내부를 검사하려면 RhinoCode에서 블록 인스턴스를 선택하고 BlockEditNew를 실행한다. inspect_02-get_objects tool을 scope=current, include_ids=true로 호출하고, 현재 편집 레벨의 직속 솔리드 작업 GUID만 object_ids에 전달한다. 하위 블록을 펼치지 않는다. 블록 편집기에서 intersect_02-resolve tool은 사용할 수 없다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_block": {
      "description": "true이면 배치 변환을 적용해 중첩 블록 구성원까지 검사.",
      "type": "boolean"
    },
    "object_ids": {
      "description": "서로 다른 최상위 객체 또는 편집 중인 블록의 직속 솔리드 작업 GUID 1..512개",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "connection_id",
    "object_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "include_block": {
      "description": "true이면 배치 변환을 적용해 중첩 블록 구성원까지 검사.",
      "type": "boolean"
    },
    "object_ids": {
      "description": "서로 다른 최상위 객체 또는 편집 중인 블록의 직속 솔리드 작업 GUID 1..512개",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "object_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "assessment": {
      "const": "incomplete",
      "type": "string"
    },
    "document_units": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "미판정 검사에서 확인한 문서 길이 단위"
    },
    "duplicates": {
      "properties": {
        "number": {
          "description": "형상이 완전히 같은 객체 쌍의 수",
          "type": "integer"
        }
      },
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "intersections": {
      "properties": {
        "number": {
          "description": "완전 중복을 제외하고 양의 부피가 겹치는 객체 쌍의 수",
          "type": "integer"
        }
      },
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "tolerance_model_units": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "미판정 검사에서 확인한 모델 길이 공차"
    },
    "unassessed_pairs": {
      "description": "검사했으나 판정할 수 없던 쌍의 수",
      "type": "integer"
    },
    "unsupported_objects": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "검사할 수 없는 객체와 사유"
    }
  },
  "type": "object"
}
```

</details>


### 45. intersect_02-resolve

**beyond · RhinoTerminal**

```txt
같은 검사 범위의 간섭과 완전 중복을 한 쌍씩 검토한다. 미판정 쌍은 건너뛰고 검토가 끝날 때 건수를 알린다. 간섭은 왼쪽에 주변 상황, 오른쪽에 Isolate 후 두 객체를 다시 선택해 Zoom Selected와 축소 두 번을 적용한 모습을 보여준다. 완전 중복은 왼쪽 위 0, 아래 1의 레이어·메타데이터·소속과 오른쪽 이미지를 함께 보여준다. 잠금이나 숨김으로 격리할 수 없는 경우에는 가능한 범위의 캡처와 객체 정보로 비교한다. 완전 중복의 삭제 대상은 직접 선택한다. Scene이나 Holon이 직접 참조하는 객체는 참조처를 표시하고 삭제를 차단한다. 비교 시 실제 카메라와 선택이 바뀔 수 있다. 절삭한 쌍은 같은 응답의 `previous_result.recheck`에서 확인한다. 재검사를 확인하지 못하면 `previous_result`의 편집 증거와 응답의 오류를 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "choice": {
      "anyOf": [
        {
          "const": 0,
          "type": "number"
        },
        {
          "const": 1,
          "type": "number"
        },
        {
          "const": 2,
          "type": "number"
        },
        {
          "const": "skip",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "review_id와 함께 지정. overlap은 1·2에서 겹친 부분 절삭, duplicate는 0·1 중 선택한 객체 제거. skip은 두 객체 유지."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_block": {
      "description": "true이면 중첩 블록 구성원도 비교하고 절삭 기준으로 사용한다. 블록 정의와 배치는 보존한다.",
      "type": "boolean"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토에만 서로 다른 최상위 객체 GUID 1..512개 지정."
    },
    "review_id": {
      "description": "choice 제출에 사용할 현재 비교 ID. 이미 처리된 ID는 재사용 불가.",
      "type": "string"
    },
    "user_dictionary": {
      "anyOf": [
        {
          "anyOf": [
            {
              "items": {
                "additionalProperties": false,
                "properties": {
                  "any_of": {
                    "items": {
                      "anyOf": [
                        {
                          "type": "string"
                        },
                        {
                          "type": "boolean"
                        },
                        {
                          "type": "number"
                        }
                      ]
                    },
                    "maxItems": 64,
                    "minItems": 1,
                    "type": "array"
                  },
                  "key": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "source": {
                    "enum": [
                      "attributes",
                      "geometry"
                    ],
                    "type": "string"
                  }
                },
                "required": [
                  "source",
                  "key",
                  "any_of"
                ],
                "type": "object"
              },
              "maxItems": 16,
              "type": "array"
            },
            {
              "additionalProperties": false,
              "minProperties": 1,
              "properties": {
                "exclude": {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 1,
                  "minItems": 1,
                  "type": "array"
                },
                "include": {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 1,
                  "minItems": 1,
                  "type": "array"
                }
              },
              "type": "object"
            }
          ],
          "description": "배열은 최대 16개 조건을 모두 만족해야 한다. include·exclude는 각각 조건 하나다."
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토의 UserDictionary 조건. 한 객체가 User Text와 UserDictionary 조건을 모두 충족해야 해당 쌍 표시."
    },
    "user_text": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": false,
            "properties": {
              "any_of": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "key": {
                "type": "string"
              }
            },
            "required": [
              "key",
              "any_of"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토의 객체 속성 User Text 조건. 중첩 블록은 정의 구성원 속성 기준."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "choice": {
      "anyOf": [
        {
          "const": 0,
          "type": "number"
        },
        {
          "const": 1,
          "type": "number"
        },
        {
          "const": 2,
          "type": "number"
        },
        {
          "const": "skip",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "review_id와 함께 지정. overlap은 1·2에서 겹친 부분 절삭, duplicate는 0·1 중 선택한 객체 제거. skip은 두 객체 유지."
    },
    "include_block": {
      "description": "true이면 중첩 블록 구성원도 비교하고 절삭 기준으로 사용한다. 블록 정의와 배치는 보존한다.",
      "type": "boolean"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토에만 서로 다른 최상위 객체 GUID 1..512개 지정."
    },
    "review_id": {
      "description": "choice 제출에 사용할 현재 비교 ID. 이미 처리된 ID는 재사용 불가.",
      "type": "string"
    },
    "user_dictionary": {
      "anyOf": [
        {
          "anyOf": [
            {
              "items": {
                "additionalProperties": false,
                "properties": {
                  "any_of": {
                    "items": {
                      "anyOf": [
                        {
                          "type": "string"
                        },
                        {
                          "type": "boolean"
                        },
                        {
                          "type": "number"
                        }
                      ]
                    },
                    "maxItems": 64,
                    "minItems": 1,
                    "type": "array"
                  },
                  "key": {
                    "minLength": 1,
                    "type": "string"
                  },
                  "source": {
                    "enum": [
                      "attributes",
                      "geometry"
                    ],
                    "type": "string"
                  }
                },
                "required": [
                  "source",
                  "key",
                  "any_of"
                ],
                "type": "object"
              },
              "maxItems": 16,
              "type": "array"
            },
            {
              "additionalProperties": false,
              "minProperties": 1,
              "properties": {
                "exclude": {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 1,
                  "minItems": 1,
                  "type": "array"
                },
                "include": {
                  "items": {
                    "additionalProperties": false,
                    "properties": {
                      "any_of": {
                        "items": {
                          "anyOf": [
                            {
                              "type": "string"
                            },
                            {
                              "type": "boolean"
                            },
                            {
                              "type": "number"
                            }
                          ]
                        },
                        "maxItems": 64,
                        "minItems": 1,
                        "type": "array"
                      },
                      "key": {
                        "minLength": 1,
                        "type": "string"
                      },
                      "source": {
                        "enum": [
                          "attributes",
                          "geometry"
                        ],
                        "type": "string"
                      }
                    },
                    "required": [
                      "source",
                      "key",
                      "any_of"
                    ],
                    "type": "object"
                  },
                  "maxItems": 1,
                  "minItems": 1,
                  "type": "array"
                }
              },
              "type": "object"
            }
          ],
          "description": "배열은 최대 16개 조건을 모두 만족해야 한다. include·exclude는 각각 조건 하나다."
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토의 UserDictionary 조건. 한 객체가 User Text와 UserDictionary 조건을 모두 충족해야 해당 쌍 표시."
    },
    "user_text": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": false,
            "properties": {
              "any_of": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "key": {
                "type": "string"
              }
            },
            "required": [
              "key",
              "any_of"
            ],
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "새 검토의 객체 속성 User Text 조건. 중첩 블록은 정의 구성원 속성 기준."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "assessment": {
      "const": "incomplete",
      "type": "string"
    },
    "direct_references": {
      "properties": {
        "holons": {
          "items": {
            "properties": {
              "holon_id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "holon_id"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "scenes": {
          "items": {
            "properties": {
              "name": {
                "type": "string"
              },
              "scene_id": {
                "type": "string"
              }
            },
            "required": [
              "scene_id"
            ],
            "type": "object"
          },
          "type": "array"
        }
      },
      "type": "object"
    },
    "document_units": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "미판정 검사에서 확인한 문서 길이 단위"
    },
    "error_code": {
      "type": "string"
    },
    "failed_pairs": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "비교 또는 절삭 후 같은 쌍을 재검증하지 못했을 때의 근거"
    },
    "geometry_change_possible": {
      "type": "boolean"
    },
    "image_file": {
      "properties": {
        "path": {
          "type": "string"
        },
        "status": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "next_step_guide": {
      "description": "적용한 절삭의 동일 쌍을 재검사하지 못했을 때 현재 형상 확인 방법",
      "type": "string"
    },
    "objects": {
      "items": {
        "properties": {
          "attributes": {
            "properties": {
              "user_strings": {
                "properties": {
                  "total_keys": {
                    "type": "integer"
                  },
                  "truncated": {
                    "type": "boolean"
                  },
                  "values": {
                    "additionalProperties": true,
                    "type": "object"
                  }
                },
                "type": "object"
              }
            },
            "type": "object"
          },
          "blocks": {
            "items": {
              "properties": {
                "instance_id": {
                  "type": "string"
                },
                "name": {
                  "type": "string"
                }
              },
              "required": [
                "instance_id"
              ],
              "type": "object"
            },
            "type": "array"
          },
          "direct_references": {
            "properties": {
              "holons": {
                "items": {
                  "properties": {
                    "holon_id": {
                      "type": "string"
                    },
                    "name": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "holon_id"
                  ],
                  "type": "object"
                },
                "type": "array"
              },
              "scenes": {
                "items": {
                  "properties": {
                    "name": {
                      "type": "string"
                    },
                    "scene_id": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "scene_id"
                  ],
                  "type": "object"
                },
                "type": "array"
              }
            },
            "type": "object"
          },
          "groups": {
            "items": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            },
            "type": "array"
          },
          "guid": {
            "type": "string"
          },
          "handle": {
            "properties": {
              "object_id": {
                "type": "string"
              },
              "path": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "required": [
              "object_id",
              "path"
            ],
            "type": "object"
          },
          "layer": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "member_id": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "number": {
            "type": "integer"
          },
          "user_dictionary": {
            "additionalProperties": true,
            "description": "객체 속성과 형상의 UserDictionary를 구분",
            "type": "object"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "overlap": {
      "properties": {
        "method": {
          "type": "string"
        },
        "status": {
          "type": "string"
        },
        "volume_model_units3": {
          "type": "number"
        }
      },
      "type": "object"
    },
    "pair_kind": {
      "enum": [
        "overlap",
        "duplicate"
      ],
      "type": "string"
    },
    "previous_result": {
      "properties": {
        "edited": {
          "type": "boolean"
        },
        "geometry_crc": {
          "type": "integer"
        },
        "keep_id": {
          "type": "string"
        },
        "recheck": {
          "description": "절삭 직후 같은 쌍의 확인된 판정. 최상위 overlap은 다음 검토 쌍에 대한 값이다.",
          "properties": {
            "a": {
              "properties": {
                "geometry_crc": {
                  "type": "integer"
                },
                "handle": {
                  "properties": {
                    "object_id": {
                      "type": "string"
                    },
                    "path": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "object_id",
                    "path"
                  ],
                  "type": "object"
                }
              },
              "required": [
                "handle",
                "geometry_crc"
              ],
              "type": "object"
            },
            "b": {
              "properties": {
                "geometry_crc": {
                  "type": "integer"
                },
                "handle": {
                  "properties": {
                    "object_id": {
                      "type": "string"
                    },
                    "path": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "required": [
                    "object_id",
                    "path"
                  ],
                  "type": "object"
                }
              },
              "required": [
                "handle",
                "geometry_crc"
              ],
              "type": "object"
            },
            "overlap": {
              "properties": {
                "method": {
                  "type": "string"
                },
                "status": {
                  "enum": [
                    "zero_volume",
                    "positive_volume"
                  ],
                  "type": "string"
                },
                "volume_model_units3": {
                  "type": "number"
                }
              },
              "required": [
                "status"
              ],
              "type": "object"
            }
          },
          "required": [
            "a",
            "b",
            "overlap"
          ],
          "type": "object"
        },
        "removed_id": {
          "type": "string"
        },
        "status": {
          "enum": [
            "resolved",
            "skipped",
            "removed"
          ],
          "type": "string"
        },
        "trim_id": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "regions": {
      "items": {
        "properties": {
          "bounds": {
            "items": {
              "items": {
                "type": "number"
              },
              "type": "array"
            },
            "type": "array"
          },
          "centroid": {
            "anyOf": [
              {
                "items": {
                  "type": "number"
                },
                "type": "array"
              },
              {
                "type": "null"
              }
            ]
          },
          "region_index": {
            "type": "integer"
          },
          "volume_model_units3": {
            "anyOf": [
              {
                "type": "number"
              },
              {
                "type": "null"
              }
            ]
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "review_id": {
      "type": "string"
    },
    "skipped_pairs": {
      "type": "number"
    },
    "state": {
      "enum": [
        "awaiting_choice",
        "completed"
      ],
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "tolerance_model_units": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "미판정 검사에서 확인한 모델 길이 공차"
    },
    "unassessed_pairs": {
      "description": "검토 중 판정할 수 없어서 건너뛴 쌍의 수",
      "type": "integer"
    },
    "unsupported_objects": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "검사할 수 없는 객체와 사유"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 46. judge_01-review

**beyond · RhinoTerminal**

```txt
OpenGateway `/v1/decisions` 엔드포인트(`sionic-ai/decider-4b` 또는 `sionic-ai/jev-omni`)에 구조화 질문(1~64개)과 선택적 프로젝트 상대 이미지(최대 8장)·프레임(최대 16장)을 전달해 평가한다. 표준 PDF·피드백·뷰포트·보고 감사는 전용 도구(`judge_02-inspect_pdf` ~ `judge_05-audit_claims` tool)를 우선 사용하고, 맞춤 국소 크롭이나 단일 현상 실험 질문이 필요할 때만 호출한다(평면 시트 전체 1장만으로 선 중첩 여부를 묻지 말 것). 반환 확률은 보조 신호이며 최종 시각 판정을 대체하지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "request": {
      "additionalProperties": true,
      "description": "model(\"sionic-ai/decider-4b\" | \"sionic-ai/jev-omni\"), state, questions(1..64), 선택적 images(프로젝트 상대경로 최대 8개)·videos(최대 1묶음 16프레임)를 담은 요청 객체.",
      "type": "object"
    }
  },
  "required": [
    "connection_id",
    "request"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "request": {
      "additionalProperties": true,
      "description": "model(\"sionic-ai/decider-4b\" | \"sionic-ai/jev-omni\"), state, questions(1..64), 선택적 images(프로젝트 상대경로 최대 8개)·videos(최대 1묶음 16프레임)를 담은 요청 객체.",
      "type": "object"
    }
  },
  "required": [
    "request"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "answers": {
          "additionalProperties": true,
          "type": "object"
        },
        "model": {
          "type": "string"
        },
        "usage": {
          "properties": {
            "input_tokens": {
              "type": "integer"
            },
            "output_tokens": {
              "type": "integer"
            },
            "total_tokens": {
              "type": "integer"
            }
          },
          "required": [
            "input_tokens",
            "output_tokens",
            "total_tokens"
          ],
          "type": "object"
        }
      },
      "required": [
        "model",
        "answers",
        "usage"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "field": {
          "items": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "integer"
              }
            ]
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "answers": {
      "additionalProperties": true,
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "field": {
      "items": {
        "anyOf": [
          {
            "type": "string"
          },
          {
            "type": "integer"
          }
        ]
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "model": {
      "type": "string"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "usage": {
      "properties": {
        "input_tokens": {
          "type": "integer"
        },
        "output_tokens": {
          "type": "integer"
        },
        "total_tokens": {
          "type": "integer"
        }
      },
      "required": [
        "input_tokens",
        "output_tokens",
        "total_tokens"
      ],
      "type": "object"
    }
  },
  "type": "object"
}
```

</details>


### 47. judge_02-inspect_pdf

**beyond · RhinoTerminal**

```txt
제출 PDF의 A4 여부·도면 바운딩박스 점유율·본문 암부 비율·SHA-256 해시를 로컬에서 측정한다. 각 시트의 전체 이미지와 우하단 축척·문자 밀집 영역의 300dpi 크롭을 OpenGateway의 `sionic-ai/jev-omni`에 보내 판독한다. `previous_pdf_path`를 지정하면 시트 순서를 고려해 대응 페이지를 찾고 이전·현재 300dpi 차분 크롭을 함께 보내 벽체 소실·흑화 여부를 점검한다. 영수증의 `evaluated_pages`는 판독 응답을 확인한 페이지다. 직접 확대 확인한 페이지는 `inspected_pages`로 따로 지정한다. 판독 도중 실패하면 영수증을 갱신하지 않으며 PDF를 재출력하면 이전 영수증은 무효다. 확률값만으로 합격·불합격을 판단하지 않는다. `review_queue`의 크롭과 핵심 시트는 capture_05-zoom_image tool 및 이미지 읽기 도구로 직접 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_benchmark": {
      "default": false,
      "description": "true면 레이아웃 기준 시트 이미지를 함께 첨부한다(비교 편향 방지를 위해 기본 비활성). · 기본값 false",
      "type": "boolean"
    },
    "inspected_pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "에이전트가 실제로 확대 확인을 마친 1-based 페이지 번호 목록(미검수 페이지 대조용)."
    },
    "pages": {
      "anyOf": [
        {
          "items": {
            "minimum": 1,
            "type": "integer"
          },
          "maxItems": 64,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 전체를 검사한다. 지정할 때는 1부터 시작하는 페이지 번호를 1~64개 입력한다."
    },
    "pdf_path": {
      "description": "검수할 제출 PDF의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    },
    "previous_pdf_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이전 회차와 회귀 비교할 제출 PDF의 프로젝트 상대 경로."
    },
    "receipt_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "SHA-256 검수 영수증 JSON의 프로젝트 상대 경로."
    },
    "write_receipt": {
      "default": false,
      "description": "true이고 receipt_path가 지정되면 현재 PDF 해시와 검사 범위를 영수증 파일에 기록한다. · 기본값 false",
      "type": "boolean"
    }
  },
  "required": [
    "connection_id",
    "pdf_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "include_benchmark": {
      "default": false,
      "description": "true면 레이아웃 기준 시트 이미지를 함께 첨부한다(비교 편향 방지를 위해 기본 비활성). · 기본값 false",
      "type": "boolean"
    },
    "inspected_pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "에이전트가 실제로 확대 확인을 마친 1-based 페이지 번호 목록(미검수 페이지 대조용)."
    },
    "pages": {
      "anyOf": [
        {
          "items": {
            "minimum": 1,
            "type": "integer"
          },
          "maxItems": 64,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하거나 null이면 전체를 검사한다. 지정할 때는 1부터 시작하는 페이지 번호를 1~64개 입력한다."
    },
    "pdf_path": {
      "description": "검수할 제출 PDF의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    },
    "previous_pdf_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이전 회차와 회귀 비교할 제출 PDF의 프로젝트 상대 경로."
    },
    "receipt_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "SHA-256 검수 영수증 JSON의 프로젝트 상대 경로."
    },
    "write_receipt": {
      "default": false,
      "description": "true이고 receipt_path가 지정되면 현재 PDF 해시와 검사 범위를 영수증 파일에 기록한다. · 기본값 false",
      "type": "boolean"
    }
  },
  "required": [
    "pdf_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "deterministic_facts": {
          "additionalProperties": true,
          "type": "object"
        },
        "pages": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "receipt": {
          "additionalProperties": true,
          "type": "object"
        },
        "review_queue": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "usage": {
          "properties": {
            "calls": {
              "type": "integer"
            },
            "input_tokens": {
              "type": "integer"
            },
            "output_tokens": {
              "type": "integer"
            },
            "total_tokens": {
              "type": "integer"
            }
          },
          "required": [
            "calls",
            "input_tokens",
            "output_tokens",
            "total_tokens"
          ],
          "type": "object"
        },
        "version_comparison": {
          "additionalProperties": true,
          "type": "object"
        },
        "work_dir": {
          "type": "string"
        }
      },
      "required": [
        "work_dir",
        "deterministic_facts",
        "pages",
        "review_queue",
        "receipt",
        "usage"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "field": {
          "items": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "integer"
              }
            ]
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "deterministic_facts": {
      "additionalProperties": true,
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "field": {
      "items": {
        "anyOf": [
          {
            "type": "string"
          },
          {
            "type": "integer"
          }
        ]
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "pages": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "receipt": {
      "additionalProperties": true,
      "type": "object"
    },
    "review_queue": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "usage": {
      "properties": {
        "calls": {
          "type": "integer"
        },
        "input_tokens": {
          "type": "integer"
        },
        "output_tokens": {
          "type": "integer"
        },
        "total_tokens": {
          "type": "integer"
        }
      },
      "required": [
        "calls",
        "input_tokens",
        "output_tokens",
        "total_tokens"
      ],
      "type": "object"
    },
    "version_comparison": {
      "additionalProperties": true,
      "type": "object"
    },
    "work_dir": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 48. judge_03-audit_feedback

**beyond · RhinoTerminal**

```txt
피드백 마크업 이미지(PNG/JPG/WebP) 또는 PDF에서 채도(빨강·파랑·주황) 및 원본 대비 픽셀 차분을 클러스터링해 마크업 관심 영역(ROI 최대 6곳)을 누락 없이 추출하고, 기호 성격(삭제 X·긍정 유지·수정 지시·질문)과 손글씨 판독 가능성을 사전 분류한다. `after_path`를 함께 전달하면 동일 좌표의 수정 후 도면 크롭과 1:1 비교해 미반영 의심 항목을 `review_queue`로 반환한다. 모호 판정(`ambiguous_handwriting_or_target`) 또는 미반영 의심 크롭은 capture_05-zoom_image tool 및 이미지 읽기 도구로 직접 열며, 크롭 포함 2회 판독 불가 시 추측 수정 없이 중단·재요청한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "after_page": {
      "default": 1,
      "description": "after_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "after_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "피드백 반영 후 수정된 이미지 또는 PDF의 프로젝트 상대 경로."
    },
    "base_page": {
      "default": 1,
      "description": "base_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "base_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "마크업 기입 전 원본 이미지 또는 PDF의 프로젝트 상대 경로."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "custom_boxes": {
      "anyOf": [
        {
          "items": {
            "items": {
              "type": "number"
            },
            "maxItems": 4,
            "minItems": 4,
            "type": "array"
          },
          "maxItems": 6,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "자동 추출 대신 직접 지정할 정규화 관심 영역 [x0, y0, x1, y1] 목록(최대 6개)."
    },
    "feedback_page": {
      "default": 1,
      "description": "feedback_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "feedback_path": {
      "description": "피드백 마크업이 표시된 이미지 또는 PDF의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "feedback_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "after_page": {
      "default": 1,
      "description": "after_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "after_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "피드백 반영 후 수정된 이미지 또는 PDF의 프로젝트 상대 경로."
    },
    "base_page": {
      "default": 1,
      "description": "base_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "base_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "마크업 기입 전 원본 이미지 또는 PDF의 프로젝트 상대 경로."
    },
    "custom_boxes": {
      "anyOf": [
        {
          "items": {
            "items": {
              "type": "number"
            },
            "maxItems": 4,
            "minItems": 4,
            "type": "array"
          },
          "maxItems": 6,
          "minItems": 1,
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "자동 추출 대신 직접 지정할 정규화 관심 영역 [x0, y0, x1, y1] 목록(최대 6개)."
    },
    "feedback_page": {
      "default": 1,
      "description": "feedback_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "feedback_path": {
      "description": "피드백 마크업이 표시된 이미지 또는 PDF의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    }
  },
  "required": [
    "feedback_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "markup_regions": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "review_queue": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "usage": {
          "properties": {
            "calls": {
              "type": "integer"
            },
            "input_tokens": {
              "type": "integer"
            },
            "output_tokens": {
              "type": "integer"
            },
            "total_tokens": {
              "type": "integer"
            }
          },
          "required": [
            "calls",
            "input_tokens",
            "output_tokens",
            "total_tokens"
          ],
          "type": "object"
        },
        "work_dir": {
          "type": "string"
        }
      },
      "required": [
        "work_dir",
        "markup_regions",
        "review_queue",
        "usage"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "field": {
          "items": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "integer"
              }
            ]
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "error_code": {
      "type": "string"
    },
    "field": {
      "items": {
        "anyOf": [
          {
            "type": "string"
          },
          {
            "type": "integer"
          }
        ]
      },
      "type": "array"
    },
    "markup_regions": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "review_queue": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "usage": {
      "properties": {
        "calls": {
          "type": "integer"
        },
        "input_tokens": {
          "type": "integer"
        },
        "output_tokens": {
          "type": "integer"
        },
        "total_tokens": {
          "type": "integer"
        }
      },
      "required": [
        "calls",
        "input_tokens",
        "output_tokens",
        "total_tokens"
      ],
      "type": "object"
    },
    "work_dir": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 49. judge_04-inspect_view

**beyond · RhinoTerminal**

```txt
뷰포트 캡처 또는 평면 시트를 국소 사전 평가한다. `mode="badge_pinpoint"`는 capture_03-current_view tool 또는 capture_04-defined_view tool에서 `labels=true`로 촬영한 이미지와 `labels_legend`를 받아 시각적 결함이 관찰되는 번호 배지와 대응 Rhino 객체 GUID 후보를 순위화한다(capture_02-inspection tool은 `labels=true` 미지원). `mode="plan_zones"`는 평면 활성 영역을 5개 국소 구역(`nw`, `ne`, `sw`, `se`, `core`)으로 분할해 미구획 데드 스페이스·가구 도장 과밀·출입문 누락·회전 간섭 후보를 짚는다. 최종 구축·설계 판단은 반환된 GUID·구역 크롭을 주 에이전트가 모델과 픽셀에서 직접 확인해 확정한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "image_path": {
      "description": "검사할 뷰포트 이미지 또는 PDF 도면의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    },
    "include_benchmark": {
      "default": false,
      "description": "plan_zones 모드에서 밀도 기준 이미지를 함께 첨부할지 여부. · 기본값 false",
      "type": "boolean"
    },
    "labels_legend": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "badge_pinpoint 모드에서 labels=true 캡처가 반환한 배지 범례 목록(각 항목에 label 번호와 guid 포함)."
    },
    "mode": {
      "default": "plan_zones",
      "description": "번호 배지 객체 특정(\"badge_pinpoint\") 또는 평면 5분할 밀도·개구부 점검(\"plan_zones\"). · 기본값 \"plan_zones\"",
      "enum": [
        "badge_pinpoint",
        "plan_zones"
      ],
      "type": "string"
    },
    "page": {
      "default": 1,
      "description": "image_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "phenomenon": {
      "default": "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림",
      "description": "badge_pinpoint 모드에서 탐색할 구체적 시각 결함 현상 설명. · 기본값 \"부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림\"",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "image_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "image_path": {
      "description": "검사할 뷰포트 이미지 또는 PDF 도면의 프로젝트 상대 경로.",
      "minLength": 1,
      "type": "string"
    },
    "include_benchmark": {
      "default": false,
      "description": "plan_zones 모드에서 밀도 기준 이미지를 함께 첨부할지 여부. · 기본값 false",
      "type": "boolean"
    },
    "labels_legend": {
      "anyOf": [
        {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "badge_pinpoint 모드에서 labels=true 캡처가 반환한 배지 범례 목록(각 항목에 label 번호와 guid 포함)."
    },
    "mode": {
      "default": "plan_zones",
      "description": "번호 배지 객체 특정(\"badge_pinpoint\") 또는 평면 5분할 밀도·개구부 점검(\"plan_zones\"). · 기본값 \"plan_zones\"",
      "enum": [
        "badge_pinpoint",
        "plan_zones"
      ],
      "type": "string"
    },
    "page": {
      "default": 1,
      "description": "image_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1",
      "minimum": 1,
      "type": "integer"
    },
    "phenomenon": {
      "default": "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림",
      "description": "badge_pinpoint 모드에서 탐색할 구체적 시각 결함 현상 설명. · 기본값 \"부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림\"",
      "type": "string"
    }
  },
  "required": [
    "image_path"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "badge_legibility": {
          "additionalProperties": true,
          "type": "object"
        },
        "benchmark_included": {
          "type": "boolean"
        },
        "defect_present_probability": {
          "type": "number"
        },
        "matched_rhino_object": {
          "anyOf": [
            {
              "additionalProperties": true,
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "phenomenon": {
          "type": "string"
        },
        "ranked_candidates": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "review_queue": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "selected_option": {
          "type": "string"
        },
        "selected_probability": {
          "type": "number"
        },
        "sheet_metrics": {
          "additionalProperties": true,
          "type": "object"
        },
        "usage": {
          "properties": {
            "calls": {
              "type": "integer"
            },
            "input_tokens": {
              "type": "integer"
            },
            "output_tokens": {
              "type": "integer"
            },
            "total_tokens": {
              "type": "integer"
            }
          },
          "required": [
            "calls",
            "input_tokens",
            "output_tokens",
            "total_tokens"
          ],
          "type": "object"
        },
        "work_dir": {
          "type": "string"
        },
        "zones": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        }
      },
      "required": [
        "work_dir",
        "usage"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "field": {
          "items": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "integer"
              }
            ]
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "badge_legibility": {
      "additionalProperties": true,
      "type": "object"
    },
    "benchmark_included": {
      "type": "boolean"
    },
    "defect_present_probability": {
      "type": "number"
    },
    "error_code": {
      "type": "string"
    },
    "field": {
      "items": {
        "anyOf": [
          {
            "type": "string"
          },
          {
            "type": "integer"
          }
        ]
      },
      "type": "array"
    },
    "matched_rhino_object": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ]
    },
    "message": {
      "type": "string"
    },
    "phenomenon": {
      "type": "string"
    },
    "ranked_candidates": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "review_queue": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "selected_option": {
      "type": "string"
    },
    "selected_probability": {
      "type": "number"
    },
    "sheet_metrics": {
      "additionalProperties": true,
      "type": "object"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "usage": {
      "properties": {
        "calls": {
          "type": "integer"
        },
        "input_tokens": {
          "type": "integer"
        },
        "output_tokens": {
          "type": "integer"
        },
        "total_tokens": {
          "type": "integer"
        }
      },
      "required": [
        "calls",
        "input_tokens",
        "output_tokens",
        "total_tokens"
      ],
      "type": "object"
    },
    "work_dir": {
      "type": "string"
    },
    "zones": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 50. judge_05-audit_claims

**beyond · RhinoTerminal**

```txt
완료 보고 직전 또는 여러 지시를 받았을 때 현재 프로젝트 `.rhinobeyond/scene.sqlite3`의 Plan 기록(`output_refs` 실존·`.3dm` 혼입·`takeaways` 성격)을 읽기 전용으로 확인한다. 최종 PDF의 SHA-256 영수증과 미검수 페이지, intersect_01-find tool의 미판정 쌍(`unassessed_pairs`), 레이어 명명 규약(`M::*`, `D::*`, `ASSETS::ASSETS`), 플롯박스 초과 치수를 대조한다. 후보 항목·보고문·조회한 회차에서 질문이 생기면 지시 맥락, 후보 항목, 보고문, 로컬 대조 결과와 해당 Plan 요약을 OpenGateway의 `sionic-ai/decider-4b`에 보내 적용 범위와 과장 보고 여부를 점검한다. Plan에 지정한 회차나 활성 회차가 없으면 `plan_version_not_found`와 회차 번호를 알리고 그 회차의 질문과 요약을 제외한다. 남은 질문이 없으면 전송 없이 `local_only`로 반환한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "agent_report": {
      "default": "",
      "description": "과장 보고 여부를 대조할 완료 보고 초안 텍스트. · 기본값 \"\"",
      "type": "string"
    },
    "candidate_items": {
      "anyOf": [
        {
          "additionalProperties": {
            "type": "string"
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "지시 범위(수정·삭제·보존·참고용·보류)를 분류할 항목 사전(키: 항목 설명)."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "inspected_pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "실제로 확대 확인을 완료한 1-based 페이지 목록."
    },
    "instructions_context": {
      "default": "",
      "description": "사용자 지시 원문 및 맥락 텍스트. · 기본값 \"\"",
      "type": "string"
    },
    "intersect_summary": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "intersect_01-find tool 결과 요약(intersections, unassessed_pairs, assessment 등)."
    },
    "layer_names": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "명명 규약(M::*, D::*, ASSETS::ASSETS) 준수 여부를 확인할 레이어 이름 목록."
    },
    "pdf_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "제출 PDF의 프로젝트 상대 경로."
    },
    "plan_id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 프로젝트 .rhinobeyond/scene.sqlite3에서 읽기 전용으로 검증할 Plan ID."
    },
    "plotbox_check": {
      "anyOf": [
        {
          "additionalProperties": {
            "type": "number"
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "도면 대 플롯박스 치수(drawing_width_m, drawing_height_m, plotbox_width_m, plotbox_height_m)."
    },
    "receipt_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "SHA-256 검수 영수증 JSON의 프로젝트 상대 경로."
    },
    "version_no": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "검증할 Plan 회차 번호. 생략하면 활성 회차를 조회한다. 실제로 읽은 회차만 plan_record.inspected_version_no에 표시한다."
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "agent_report": {
      "default": "",
      "description": "과장 보고 여부를 대조할 완료 보고 초안 텍스트. · 기본값 \"\"",
      "type": "string"
    },
    "candidate_items": {
      "anyOf": [
        {
          "additionalProperties": {
            "type": "string"
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "지시 범위(수정·삭제·보존·참고용·보류)를 분류할 항목 사전(키: 항목 설명)."
    },
    "inspected_pages": {
      "anyOf": [
        {
          "items": {
            "type": "integer"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "실제로 확대 확인을 완료한 1-based 페이지 목록."
    },
    "instructions_context": {
      "default": "",
      "description": "사용자 지시 원문 및 맥락 텍스트. · 기본값 \"\"",
      "type": "string"
    },
    "intersect_summary": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "intersect_01-find tool 결과 요약(intersections, unassessed_pairs, assessment 등)."
    },
    "layer_names": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "명명 규약(M::*, D::*, ASSETS::ASSETS) 준수 여부를 확인할 레이어 이름 목록."
    },
    "pdf_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "제출 PDF의 프로젝트 상대 경로."
    },
    "plan_id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 프로젝트 .rhinobeyond/scene.sqlite3에서 읽기 전용으로 검증할 Plan ID."
    },
    "plotbox_check": {
      "anyOf": [
        {
          "additionalProperties": {
            "type": "number"
          },
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "도면 대 플롯박스 치수(drawing_width_m, drawing_height_m, plotbox_width_m, plotbox_height_m)."
    },
    "receipt_path": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "SHA-256 검수 영수증 JSON의 프로젝트 상대 경로."
    },
    "version_no": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "검증할 Plan 회차 번호. 생략하면 활성 회차를 조회한다. 실제로 읽은 회차만 plan_record.inspected_version_no에 표시한다."
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "anyOf": [
    {
      "properties": {
        "deterministic_facts": {
          "additionalProperties": true,
          "type": "object"
        },
        "mode": {
          "enum": [
            "local_only",
            "live"
          ],
          "type": "string"
        },
        "model_answers": {
          "additionalProperties": true,
          "type": "object"
        },
        "plan_record": {
          "anyOf": [
            {
              "additionalProperties": true,
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "review_queue": {
          "items": {
            "additionalProperties": true,
            "type": "object"
          },
          "type": "array"
        },
        "usage": {
          "properties": {
            "calls": {
              "type": "integer"
            },
            "input_tokens": {
              "type": "integer"
            },
            "output_tokens": {
              "type": "integer"
            },
            "total_tokens": {
              "type": "integer"
            }
          },
          "required": [
            "calls",
            "input_tokens",
            "output_tokens",
            "total_tokens"
          ],
          "type": "object"
        }
      },
      "required": [
        "mode",
        "deterministic_facts",
        "review_queue"
      ],
      "type": "object"
    },
    {
      "properties": {
        "error_code": {
          "type": "string"
        },
        "field": {
          "items": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "integer"
              }
            ]
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "const": "error",
          "type": "string"
        }
      },
      "required": [
        "status",
        "error_code",
        "message"
      ],
      "type": "object"
    }
  ],
  "properties": {
    "deterministic_facts": {
      "additionalProperties": true,
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "field": {
      "items": {
        "anyOf": [
          {
            "type": "string"
          },
          {
            "type": "integer"
          }
        ]
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "mode": {
      "enum": [
        "local_only",
        "live"
      ],
      "type": "string"
    },
    "model_answers": {
      "additionalProperties": true,
      "type": "object"
    },
    "plan_record": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ]
    },
    "review_queue": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "enum": [
        "error"
      ],
      "type": "string"
    },
    "usage": {
      "properties": {
        "calls": {
          "type": "integer"
        },
        "input_tokens": {
          "type": "integer"
        },
        "output_tokens": {
          "type": "integer"
        },
        "total_tokens": {
          "type": "integer"
        }
      },
      "required": [
        "calls",
        "input_tokens",
        "output_tokens",
        "total_tokens"
      ],
      "type": "object"
    }
  },
  "type": "object"
}
```

</details>


### 51. model_01-assign_material

**beyond · RhinoTerminal**

```txt
재료만 바꿀 때는 `floor`와 `structural_role`을 생략(기본값 `floor: []`, `structural_role: "preserve_existing"`)해 객체마다 기존 층과 역할을 유지한다. 여러 재료를 나눠 처리할 때는 각 호출의 성공을 확인한 뒤 다음 묶음을 요청한다. 재료 ID를 기록하고 재료는 ByLayer, 지정 객체의 표시색은 ByMaterial로 설정한다. 직접 지정한 표시색도 교체한다. 블록 인스턴스의 실제 표시는 정의 멤버의 속성에 따라 달라진다. 출력색 설정은 유지되며 ByDisplay 출력은 새 표시색을 따른다. applied_guids는 처리 성공, changed_guids는 실제 변경 대상이다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "구법 라이브러리 분류를 객체 속성 User Text에 기록. 생략 시 기존 상태 보존.",
      "enum": [
        "floor",
        "wall",
        "roof",
        "foundation"
      ],
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "construction_detail": {
      "description": "research_01-get_construction_guidance tool에 field_groups: [\"rules\"]를 요청하고 선택한 구법 행의 systems[].construction_detail(라이브러리 등록명)을 그대로 전달. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. \"\"는 빈값을 기록.",
      "type": "string"
    },
    "construction_system": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "research_01-get_construction_guidance tool에서 선택한 같은 행의 systems[].system_id(라이브러리 ID)를 전달. 기록된 ID로 같은 도구에서 역조회. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. \"\"는 빈값을 기록."
    },
    "floor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      ],
      "default": [],
      "description": "객체 속성 UserDictionary의 Floor. 문자열 또는 층 이름 배열을 기록. \"\"와 []는 기존 값을 보존하고 키가 없으면 빈 문자열을 기록. 생략 시 []."
    },
    "guids": {
      "description": "현재 Rhino 객체 GUID",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "material_id": {
      "description": "model_04-list_materials tool의 materials[].material_id",
      "type": "string"
    },
    "structural_role": {
      "anyOf": [
        {
          "enum": [
            "column",
            "beam",
            "frame",
            "support",
            "floor",
            "wall",
            "roof",
            "foundation"
          ],
          "type": "string"
        },
        {
          "const": "preserve_existing",
          "type": "string"
        }
      ],
      "default": "preserve_existing",
      "description": "\"preserve_existing\"은 객체별 기존 역할을 보존하고 키가 없을 때만 빈값을 기록한다. 다른 값은 모든 대상의 부재 역할(User Text)을 해당 값으로 변경한다. · 기본값 \"preserve_existing\""
    }
  },
  "required": [
    "connection_id",
    "guids",
    "material_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "구법 라이브러리 분류를 객체 속성 User Text에 기록. 생략 시 기존 상태 보존.",
      "enum": [
        "floor",
        "wall",
        "roof",
        "foundation"
      ],
      "type": "string"
    },
    "construction_detail": {
      "description": "research_01-get_construction_guidance tool에 field_groups: [\"rules\"]를 요청하고 선택한 구법 행의 systems[].construction_detail(라이브러리 등록명)을 그대로 전달. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. \"\"는 빈값을 기록.",
      "type": "string"
    },
    "construction_system": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "research_01-get_construction_guidance tool에서 선택한 같은 행의 systems[].system_id(라이브러리 ID)를 전달. 기록된 ID로 같은 도구에서 역조회. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. \"\"는 빈값을 기록."
    },
    "floor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        }
      ],
      "default": [],
      "description": "객체 속성 UserDictionary의 Floor. 문자열 또는 층 이름 배열을 기록. \"\"와 []는 기존 값을 보존하고 키가 없으면 빈 문자열을 기록. 생략 시 []."
    },
    "guids": {
      "description": "현재 Rhino 객체 GUID",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "material_id": {
      "description": "model_04-list_materials tool의 materials[].material_id",
      "type": "string"
    },
    "structural_role": {
      "anyOf": [
        {
          "enum": [
            "column",
            "beam",
            "frame",
            "support",
            "floor",
            "wall",
            "roof",
            "foundation"
          ],
          "type": "string"
        },
        {
          "const": "preserve_existing",
          "type": "string"
        }
      ],
      "default": "preserve_existing",
      "description": "\"preserve_existing\"은 객체별 기존 역할을 보존하고 키가 없을 때만 빈값을 기록한다. 다른 값은 모든 대상의 부재 역할(User Text)을 해당 값으로 변경한다. · 기본값 \"preserve_existing\""
    }
  },
  "required": [
    "guids",
    "material_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "applied_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "category": {
      "type": "string"
    },
    "changed_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "construction_system": {
      "type": "string"
    },
    "error_code": {
      "type": "string"
    },
    "layer_action": {
      "enum": [
        "created",
        "reused"
      ],
      "type": "string"
    },
    "layer_changed_guids": {
      "description": "실제로 다른 레이어로 옮긴 객체 GUID. 같은 레이어에서 재료·표시색만 바꾼 객체는 제외.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "layer_path": {
      "description": "자동 배정한 전체 레이어 경로.",
      "type": "string"
    },
    "material_metadata_attached": {
      "description": "렌더 재료와 함께 material_id를 기록하고 확인한 대상이 있는지 표시",
      "type": "boolean"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "result_error": {
      "type": "string"
    },
    "rhino_material_name": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 52. model_02-update_metadata

**beyond · RhinoTerminal**

```txt
렌더 재료나 레이어를 바꾸지 않고 객체의 이름·층(Floor UserDictionary)·구축 메타데이터 User Text를 단일 Rhino Undo 기록으로 갱신하거나 지정 키를 제거한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 category. 생략 시 유지, \"\"는 빈값 기록."
    },
    "clear_keys": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "렌더 재질·레이어를 변경하지 않고 제거할 User Text 또는 UserDictionary(Floor) 키 목록."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "construction_detail": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 construction_detail. 생략 시 유지, \"\"는 빈값 기록."
    },
    "construction_system": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "research_01-get_construction_guidance tool의 system_id. 생략 시 유지, \"\"는 빈값 기록."
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용. 지정 값은 연결 경로와 일치해야 한다.",
      "type": "string"
    },
    "floor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 UserDictionary의 Floor. 생략 시 유지."
    },
    "guids": {
      "description": "대상 Rhino 객체 GUID (1..4096개).",
      "items": {
        "type": "string"
      },
      "maxItems": 4096,
      "minItems": 1,
      "type": "array"
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 Name. 생략 시 유지, \"\"는 이름 지움."
    },
    "structural_role": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 structural_role. 생략 시 유지, \"\"는 빈값 기록."
    }
  },
  "required": [
    "connection_id",
    "guids"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 category. 생략 시 유지, \"\"는 빈값 기록."
    },
    "clear_keys": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "렌더 재질·레이어를 변경하지 않고 제거할 User Text 또는 UserDictionary(Floor) 키 목록."
    },
    "construction_detail": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 construction_detail. 생략 시 유지, \"\"는 빈값 기록."
    },
    "construction_system": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "research_01-get_construction_guidance tool의 system_id. 생략 시 유지, \"\"는 빈값 기록."
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용. 지정 값은 연결 경로와 일치해야 한다.",
      "type": "string"
    },
    "floor": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 UserDictionary의 Floor. 생략 시 유지."
    },
    "guids": {
      "description": "대상 Rhino 객체 GUID (1..4096개).",
      "items": {
        "type": "string"
      },
      "maxItems": 4096,
      "minItems": 1,
      "type": "array"
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 Name. 생략 시 유지, \"\"는 이름 지움."
    },
    "structural_role": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 속성 User Text의 structural_role. 생략 시 유지, \"\"는 빈값 기록."
    }
  },
  "required": [
    "guids"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "applied_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "changed_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "cleared_keys": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "missing_guids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "mutation_state": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "result_error": {
      "type": "string"
    },
    "status": {
      "enum": [
        "executed",
        "partial",
        "error"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 53. model_03-edit_planar_faces

**beyond · RhinoTerminal**

```txt
일반 모델에서 서로 다른 닫힌 Brep의 평면을 한 면씩 단일 Undo 기록으로 이동한다. 한 면도 edits 배열에 넣고, 같은 객체를 다시 편집하기 전에 면과 geometry_crc를 다시 조회한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "edits": {
      "description": "서로 다른 Brep 1..32개.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "expected_geometry_crc": {
            "description": "면 인덱스와 같은 관찰의 geometry_crc.",
            "maximum": 4294967295,
            "minimum": 0,
            "type": "integer"
          },
          "face_index": {
            "description": "geometry_crc와 같은 관찰의 평면 인덱스. 0부터 시작.",
            "maximum": 2147483647,
            "minimum": 0,
            "type": "integer"
          },
          "object_id": {
            "description": "연결 문서에서 관찰한 잠기지 않은 최상위 닫힌 Brep의 GUID.",
            "type": "string"
          },
          "translation": {
            "description": "문서 단위의 유한한 XYZ 값 3개. 면 법선 방향 성분의 절댓값은 문서 허용오차를 넘어야 한다.",
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          }
        },
        "required": [
          "object_id",
          "face_index",
          "expected_geometry_crc",
          "translation"
        ],
        "type": "object"
      },
      "maxItems": 32,
      "minItems": 1,
      "type": "array"
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용한다. 지정 값은 연결 경로와 일치해야 한다.",
      "type": "string"
    },
    "stop_on_prepare_error": {
      "description": "true면 준비 실패 시 교체를 시작하지 않는다. false면 준비 실패 항목을 제외하고 적용한다.",
      "type": "boolean"
    }
  },
  "required": [
    "connection_id",
    "edits",
    "stop_on_prepare_error"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "edits": {
      "description": "서로 다른 Brep 1..32개.",
      "items": {
        "additionalProperties": false,
        "properties": {
          "expected_geometry_crc": {
            "description": "면 인덱스와 같은 관찰의 geometry_crc.",
            "maximum": 4294967295,
            "minimum": 0,
            "type": "integer"
          },
          "face_index": {
            "description": "geometry_crc와 같은 관찰의 평면 인덱스. 0부터 시작.",
            "maximum": 2147483647,
            "minimum": 0,
            "type": "integer"
          },
          "object_id": {
            "description": "연결 문서에서 관찰한 잠기지 않은 최상위 닫힌 Brep의 GUID.",
            "type": "string"
          },
          "translation": {
            "description": "문서 단위의 유한한 XYZ 값 3개. 면 법선 방향 성분의 절댓값은 문서 허용오차를 넘어야 한다.",
            "items": {
              "type": "number"
            },
            "maxItems": 3,
            "minItems": 3,
            "type": "array"
          }
        },
        "required": [
          "object_id",
          "face_index",
          "expected_geometry_crc",
          "translation"
        ],
        "type": "object"
      },
      "maxItems": 32,
      "minItems": 1,
      "type": "array"
    },
    "expected_model_path": {
      "description": "생략 시 연결의 저장 문서 경로를 사용한다. 지정 값은 연결 경로와 일치해야 한다.",
      "type": "string"
    },
    "stop_on_prepare_error": {
      "description": "true면 준비 실패 시 교체를 시작하지 않는다. false면 준비 실패 항목을 제외하고 적용한다.",
      "type": "boolean"
    }
  },
  "required": [
    "edits",
    "stop_on_prepare_error"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error": {
      "properties": {
        "items": {
          "items": {
            "properties": {
              "object_id": {
                "type": "string"
              },
              "reason": {
                "type": "string"
              },
              "status": {
                "description": "rejected·failed는 미적용, not_attempted는 교체 미시도, unknown은 결과 미확인.",
                "enum": [
                  "rejected",
                  "failed",
                  "not_attempted",
                  "unknown"
                ],
                "type": "string"
              }
            },
            "required": [
              "object_id",
              "status",
              "reason"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "message": {
          "type": "string"
        }
      },
      "required": [
        "message",
        "items"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "executed": {
      "description": "적용을 확인한 객체 GUID.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "description": "partial 또는 unknown이면 같은 배치를 자동 재실행하지 않는다.",
      "enum": [
        "not_started",
        "applied",
        "partial",
        "unknown"
      ],
      "type": "string"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 54. model_04-list_materials

**beyond · RhinoTerminal**

```txt
라이브러리에서 이름·ID·설명·태그나 분류로 재료를 검색한다. material_id는 model_01-assign_material tool에 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류와 정확히 일치, 대소문자 구분. 생략하면 전체 분류.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "display, physical, metadata, source, paths, audit, all. 생략·빈 배열이면 요약."
    },
    "query": {
      "description": "대소문자 구분 없는 부분 일치",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "분류와 정확히 일치, 대소문자 구분. 생략하면 전체 분류.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "display, physical, metadata, source, paths, audit, all. 생략·빈 배열이면 요약."
    },
    "query": {
      "description": "대소문자 구분 없는 부분 일치",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "library_dir": {
      "type": "string"
    },
    "materials": {
      "items": {
        "properties": {
          "base_color": {
            "description": "display",
            "items": {
              "type": "number"
            },
            "type": "array"
          },
          "category": {
            "type": "string"
          },
          "created_at": {},
          "density": {
            "description": "physical",
            "type": "number"
          },
          "density_kg_m3": {
            "type": "number"
          },
          "description": {
            "description": "metadata, source, paths, audit",
            "type": "string"
          },
          "emission": {},
          "file": {
            "type": "string"
          },
          "ior": {
            "type": "number"
          },
          "license": {},
          "material_id": {
            "type": "string"
          },
          "metallic": {
            "type": "number"
          },
          "name": {
            "type": "string"
          },
          "opacity": {
            "type": "number"
          },
          "physical": {},
          "provenance": {},
          "roughness": {
            "type": "number"
          },
          "source": {},
          "structural_material": {},
          "tags": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "textures": {},
          "ue_material_slot": {
            "type": "string"
          },
          "updated_at": {}
        },
        "required": [
          "material_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 55. plan_02-create

**beyond · RhinoTerminal**

```txt
Phase 또는 Plan을 만든다. Plan은 버전 1(`version_no=1`, `revision=1`, `status="pending"`)에서 시작한다. `target`과 해당 대상에 허용된 필드를 최상위 인자로 전달한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "child_plan": false,
            "depends_on": {
              "anyOf": [
                {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
            },
            "file_name": false,
            "goal": false,
            "grounding": false,
            "holon_ids": false,
            "parent_plan": false,
            "phase_id": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
            },
            "scene_ids": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "title": false
          },
          "required": [
            "name"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "depends_on": {
              "anyOf": [
                {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
            },
            "description": false,
            "name": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
            },
            "status": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          }
        }
      }
    ]
  },
  "properties": {
    "child_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "하위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "depends_on": {
      "anyOf": [
        {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
        },
        {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
        }
      ]
    },
    "description": {
      "type": "string"
    },
    "file_name": {
      "description": "context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열. 입력 순서를 유지하며 생략하면 연결 없이 시작.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "goal": {
      "description": "이 Plan에서 합의된 설계 방향·범위·고정 조건·열어둔 탐색 기준. 회차 질문·피드백은 별도로 둔다.",
      "type": "string"
    },
    "grounding": {
      "description": "현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실).",
      "type": "string"
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "name": {
      "description": "공백만 있는 이름은 거부.",
      "type": "string"
    },
    "parent_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음."
    },
    "phase_id": {
      "type": "string"
    },
    "previous_id": {
      "anyOf": [
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
        }
      ]
    },
    "scene_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "default": "pending",
      "description": "기본값 \"pending\"",
      "enum": [
        "pending",
        "running",
        "paused",
        "completed",
        "failed",
        "blocked"
      ],
      "type": "string"
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "title": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하면 goal 또는 grounding 첫 줄에서 생성. 버전 번호(`v01`/`v02`)는 시스템이 자동 넘버링하므로 제목에 직접 적지 않는다. 공백만 있는 제목은 거부."
    }
  },
  "required": [
    "connection_id",
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "child_plan": false,
            "depends_on": {
              "anyOf": [
                {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
            },
            "file_name": false,
            "goal": false,
            "grounding": false,
            "holon_ids": false,
            "parent_plan": false,
            "phase_id": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
            },
            "scene_ids": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "title": false
          },
          "required": [
            "name"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "depends_on": {
              "anyOf": [
                {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                {
                  "type": "null"
                }
              ],
              "description": "결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
            },
            "description": false,
            "name": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
            },
            "status": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          }
        }
      }
    ]
  },
  "properties": {
    "child_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "하위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음."
    },
    "depends_on": {
      "anyOf": [
        {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
        },
        {
          "anyOf": [
            {
              "items": {
                "type": "string"
              },
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음."
        }
      ]
    },
    "description": {
      "type": "string"
    },
    "file_name": {
      "description": "context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열. 입력 순서를 유지하며 생략하면 연결 없이 시작.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "goal": {
      "description": "이 Plan에서 합의된 설계 방향·범위·고정 조건·열어둔 탐색 기준. 회차 질문·피드백은 별도로 둔다.",
      "type": "string"
    },
    "grounding": {
      "description": "현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실).",
      "type": "string"
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "name": {
      "description": "공백만 있는 이름은 거부.",
      "type": "string"
    },
    "parent_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음."
    },
    "phase_id": {
      "type": "string"
    },
    "previous_id": {
      "anyOf": [
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음."
        }
      ]
    },
    "scene_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "default": "pending",
      "description": "기본값 \"pending\"",
      "enum": [
        "pending",
        "running",
        "paused",
        "completed",
        "failed",
        "blocked"
      ],
      "type": "string"
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "title": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "생략하면 goal 또는 grounding 첫 줄에서 생성. 버전 번호(`v01`/`v02`)는 시스템이 자동 넘버링하므로 제목에 직접 적지 않는다. 공백만 있는 제목은 거부."
    }
  },
  "required": [
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "phase": {
      "properties": {
        "phase_id": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "plan": {
      "properties": {
        "plan_id": {
          "type": "string"
        },
        "version_no": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 56. plan_03-set_working

**beyond · RhinoTerminal**

```txt
현재 연결에서 작업할 Plan과 버전을 선택하고 계층형 `<plan_dir>/<NN>`(`01`, `02`, ...) 산출물 폴더를 자동 넘버링해 생성·바인딩한다(버전 번호는 시스템이 자동 부여하며 직접 입력하지 않는다).
- `mode="start"`(기본값 · 작업 착수): 현재 버전을 바인딩하고 상태를 `running`으로 전환하며 필요 시 `grounding`·`feedback` 등을 갱신한다.
- `mode="next_version"`(다음 차수 · wrap-up 후 자동 넘버링): 현재 버전(`Version N`)에 `takeaways`·`design_rationale`·`output_refs`·`feedback`을 마감 기록한 뒤, 다음 버전(`Version N+1`, 폴더 `Version_NN`)을 자동 생성하고 `grounding`·`goal`을 이어받으며 새 버전의 `feedback`은 비워 둔다.
- `mode="complete"`(작업 완료): 2단계 정리 게이트로 동작한다. 미정리 Layout·Named View가 있거나 `completed_summary`가 비어 있으면 먼저 `status="cleanup_pending"`과 `cleanup_audit`을 반환하며, 정리·저장 후 `cleanup_confirmed=true`·`cleanup_note`와 함께 다시 호출하면 `status="completed"`로 완료한다.
`cleanup_temp=true`이면 선택 저장 후 Rhino의 `temp` 하위 레이어·객체를 정리한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "artifact_name": {
      "description": "선택적 폴더명 재정의. 생략하면 `parent_plan` 계층에 따라 `.rhinobeyond/produced/<file_id>/<상위 plan_id>/<plan_id>`를 자동 사용. 버전 번호(`01`/`v01`/`Version_01` 등)는 입력 불가.",
      "type": "string"
    },
    "cleanup_confirmed": {
      "default": false,
      "description": "`mode=\"complete\"` 1차 점검(`cleanup_pending`)에서 반환된 임시 Layout·Named View·스텀디 객체를 정리·저장한 뒤 `true`로 확정. · 기본값 false",
      "type": "boolean"
    },
    "cleanup_note": {
      "description": "완료 시 정리·유지 근거 메모(예: 삭제/보존한 Layout·Named View 목록).",
      "type": "string"
    },
    "cleanup_temp": {
      "default": false,
      "description": "`true`면 Rhino 문서의 Temp 하위 레이어·객체를 함께 정리. · 기본값 false",
      "type": "boolean"
    },
    "completed_summary": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Plan 완료 시(`mode=\"complete\"`) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "design_rationale": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "`takeaways`의 설계 발전을 이끈 발상·판단 근거. `next_version`에서는 마감되는 현재 버전에 기록."
    },
    "feedback": {
      "description": "현재 버전에 기록할 사용자 피드백(`next_version`에서는 마감되는 직전 버전에 저장됨).",
      "type": "string"
    },
    "grounding": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "출발 기준(현황). `next_version`에서는 새로 열리는 다음 버전의 `grounding`으로 기록."
    },
    "mode": {
      "default": "start",
      "description": "`start`(작업 착수/이어하기), `next_version`(현재 차수 wrap-up 후 다음 Version 자동 생성), `complete`(사용자 확인 후 2단계 정리 게이트로 완료). · 기본값 \"start\"",
      "enum": [
        "start",
        "next_version",
        "complete"
      ],
      "type": "string"
    },
    "output_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전의 제출 산출물 참조(PDF·검토 도면 등, `.3dm` 모델 파일 제외). `next_version`에서는 마감되는 현재 버전에 기록."
    },
    "plan_id": {
      "description": "plan_02-create tool 또는 plan_08-list tool에서 얻은 ID.",
      "type": "string"
    },
    "takeaways": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전에서 발전·구축된 설계 변화와 결과(작업 로그 금지). `next_version`에서는 마감되는 현재 버전에 기록."
    }
  },
  "required": [
    "connection_id",
    "plan_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "artifact_name": {
      "description": "선택적 폴더명 재정의. 생략하면 `parent_plan` 계층에 따라 `.rhinobeyond/produced/<file_id>/<상위 plan_id>/<plan_id>`를 자동 사용. 버전 번호(`01`/`v01`/`Version_01` 등)는 입력 불가.",
      "type": "string"
    },
    "cleanup_confirmed": {
      "default": false,
      "description": "`mode=\"complete\"` 1차 점검(`cleanup_pending`)에서 반환된 임시 Layout·Named View·스텀디 객체를 정리·저장한 뒤 `true`로 확정. · 기본값 false",
      "type": "boolean"
    },
    "cleanup_note": {
      "description": "완료 시 정리·유지 근거 메모(예: 삭제/보존한 Layout·Named View 목록).",
      "type": "string"
    },
    "cleanup_temp": {
      "default": false,
      "description": "`true`면 Rhino 문서의 Temp 하위 레이어·객체를 함께 정리. · 기본값 false",
      "type": "boolean"
    },
    "completed_summary": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Plan 완료 시(`mode=\"complete\"`) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제."
    },
    "design_rationale": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "`takeaways`의 설계 발전을 이끈 발상·판단 근거. `next_version`에서는 마감되는 현재 버전에 기록."
    },
    "feedback": {
      "description": "현재 버전에 기록할 사용자 피드백(`next_version`에서는 마감되는 직전 버전에 저장됨).",
      "type": "string"
    },
    "grounding": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "출발 기준(현황). `next_version`에서는 새로 열리는 다음 버전의 `grounding`으로 기록."
    },
    "mode": {
      "default": "start",
      "description": "`start`(작업 착수/이어하기), `next_version`(현재 차수 wrap-up 후 다음 Version 자동 생성), `complete`(사용자 확인 후 2단계 정리 게이트로 완료). · 기본값 \"start\"",
      "enum": [
        "start",
        "next_version",
        "complete"
      ],
      "type": "string"
    },
    "output_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전의 제출 산출물 참조(PDF·검토 도면 등, `.3dm` 모델 파일 제외). `next_version`에서는 마감되는 현재 버전에 기록."
    },
    "plan_id": {
      "description": "plan_02-create tool 또는 plan_08-list tool에서 얻은 ID.",
      "type": "string"
    },
    "takeaways": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전에서 발전·구축된 설계 변화와 결과(작업 로그 금지). `next_version`에서는 마감되는 현재 버전에 기록."
    }
  },
  "required": [
    "plan_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "artifact_dir": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "changed": {
      "type": "boolean"
    },
    "cleanup_audit": {
      "properties": {
        "layout_count": {
          "type": "integer"
        },
        "layout_names": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "layout_references": {
          "items": {
            "properties": {
              "clipping_plane_ids": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "display_modes": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              },
              "layout_name": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "local_clipping_plane_count": {
          "type": "integer"
        },
        "local_clipping_planes": {
          "items": {
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "used_by_layouts": {
                "items": {
                  "type": "string"
                },
                "type": "array"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "named_view_count": {
          "type": "integer"
        },
        "named_view_names": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "unreferenced_local_clipping_planes": {
          "items": {
            "properties": {
              "id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        }
      },
      "type": "object"
    },
    "cleanup_checklist": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "cleanup_note": {
      "type": "string"
    },
    "cleanup_required": {
      "type": "boolean"
    },
    "cleanup_state": {
      "enum": [
        "not_started",
        "rolled_back",
        "unknown"
      ],
      "type": "string"
    },
    "completed_summary": {
      "type": "string"
    },
    "error_code": {
      "type": "string"
    },
    "feedback": {
      "type": "string"
    },
    "goal": {
      "type": "string"
    },
    "grounding": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "missing_completed_summary": {
      "type": "boolean"
    },
    "next_step_guide": {
      "type": "string"
    },
    "plan_artifact_dir": {
      "type": "string"
    },
    "plan_id": {
      "type": "string"
    },
    "plan_status": {
      "enum": [
        "pending",
        "running",
        "paused",
        "completed",
        "failed",
        "blocked"
      ],
      "type": "string"
    },
    "previous_version_no": {
      "type": "integer"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "type": "string"
    },
    "title": {
      "type": "string"
    },
    "version_no": {
      "type": "integer"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "working": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 57. plan_05-get

**beyond · RhinoTerminal**

```txt
Phase 또는 Plan 작업 기록 조회. `target`과 해당 대상의 필드를 최상위 인자로 전달한다. `include_details=true`로 상세를 포함. 다음 작업에 필요한 파일은 반환된 프로젝트 상대경로로 열어 확인.

과거 `version_no`를 지정하면 읽기 전용(`read_only=true`) 기록을 반환.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "plan_id": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "version_no": false
          },
          "required": [
            "phase_id"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "phase_id": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_details": {
      "type": "boolean"
    },
    "phase_id": {
      "type": "string"
    },
    "plan_id": {
      "type": "string"
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "version_no": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "1 이상. 생략·`null`은 최신 버전."
    }
  },
  "required": [
    "connection_id",
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "plan_id": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "version_no": false
          },
          "required": [
            "phase_id"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "phase_id": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "include_details": {
      "type": "boolean"
    },
    "phase_id": {
      "type": "string"
    },
    "plan_id": {
      "type": "string"
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "version_no": {
      "anyOf": [
        {
          "type": "integer"
        },
        {
          "type": "null"
        }
      ],
      "description": "1 이상. 생략·`null`은 최신 버전."
    }
  },
  "required": [
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "file_name": {
      "description": "Plan의 순서 있는 프로젝트 파일명.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "name": {
      "type": "string"
    },
    "phase": {
      "properties": {
        "depends_on": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "description": {
          "type": "string"
        },
        "legacy_file_candidates": {
          "description": "이관 전에 Phase에 연결된 파일 후보. Plan의 작업 내용을 확인한 뒤 plan_12-update tool로 필요한 파일을 지정.",
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "plan_titles": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "previous_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "type": "object"
    },
    "phase_id": {
      "type": "string"
    },
    "plan": {
      "properties": {
        "artifact_dir": {
          "description": "이 버전의 산출물 폴더(`<plan_dir>/<NN>`, 예: `01`, `02`). 선택 전이면 빈 문자열.",
          "type": "string"
        },
        "artifact_refs": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "child_plan": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "completed_summary": {
          "type": "string"
        },
        "created_at": {
          "description": "한국 시간 `YYYY-MM-DD-HH:MM`.",
          "type": "string"
        },
        "depends_on": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "design_rationale": {
          "type": "string"
        },
        "feedback": {
          "type": "string"
        },
        "goal": {
          "type": "string"
        },
        "grounding": {
          "type": "string"
        },
        "holon_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "input_refs": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "output_refs": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "parent_plan": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "phase": {
          "anyOf": [
            {
              "properties": {
                "name": {
                  "type": "string"
                },
                "phase_id": {
                  "type": "string"
                }
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ]
        },
        "plan_artifact_dir": {
          "description": "버전별 폴더를 담는 Plan 루트(`.rhinobeyond/produced/[<file_id>/]<상위 plan_id>/<plan_id>`).",
          "type": "string"
        },
        "previous_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "scene_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "takeaways": {
          "type": "string"
        },
        "updated_at": {
          "description": "한국 시간 `YYYY-MM-DD-HH:MM`.",
          "type": "string"
        }
      },
      "type": "object"
    },
    "plan_id": {
      "type": "string"
    },
    "read_only": {
      "description": "과거 버전이면 `true`. 수정 전 최신 기록 재조회.",
      "type": "boolean"
    },
    "status": {
      "anyOf": [
        {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        },
        {
          "const": "error",
          "type": "string"
        }
      ]
    },
    "type": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "version_no": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 58. plan_08-list

**beyond · RhinoTerminal**

```txt
Phase·Plan 목록 또는 한 Plan의 버전 목록 조회. `target`과 해당 대상의 필드를 최상위 인자로 전달한다. `offset` 미지원.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "phase_id": false,
            "plan_id": false,
            "scene_id": false,
            "status": false,
            "target": {
              "const": "phase",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "field_groups": false,
            "plan_id": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "field_groups": false,
            "phase_id": false,
            "scene_id": false,
            "status": false,
            "target": {
              "const": "version",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "`description`은 설명, `audit`는 생성·수정 시각, `all`은 전체. 기존 `scope`는 추가 필드 없이 허용. 생략하거나 비우면 요약 반환."
    },
    "limit": {
      "default": 50,
      "description": "1~500 (version 조회는 버전 번호 오름차순 반환). · 기본값 50",
      "maximum": 500,
      "minimum": 1,
      "type": "integer"
    },
    "phase_id": {
      "description": "생략하거나 비우면 Phase 소속 여부와 관계없이 조회.",
      "type": "string"
    },
    "plan_id": {
      "type": "string"
    },
    "scene_id": {
      "description": "생략하거나 비우면 Scene 연결 여부와 관계없이 조회.",
      "type": "string"
    },
    "status": {
      "anyOf": [
        {
          "const": "",
          "type": "string"
        },
        {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        }
      ],
      "description": "생략하거나 비우면 상태 필터를 적용하지 않음."
    },
    "target": {
      "enum": [
        "phase",
        "plan",
        "version"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "phase_id": false,
            "plan_id": false,
            "scene_id": false,
            "status": false,
            "target": {
              "const": "phase",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "field_groups": false,
            "plan_id": false,
            "target": {
              "const": "plan",
              "type": "string"
            }
          }
        }
      },
      {
        "not": {
          "properties": {
            "field_groups": false,
            "phase_id": false,
            "scene_id": false,
            "status": false,
            "target": {
              "const": "version",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "`description`은 설명, `audit`는 생성·수정 시각, `all`은 전체. 기존 `scope`는 추가 필드 없이 허용. 생략하거나 비우면 요약 반환."
    },
    "limit": {
      "default": 50,
      "description": "1~500 (version 조회는 버전 번호 오름차순 반환). · 기본값 50",
      "maximum": 500,
      "minimum": 1,
      "type": "integer"
    },
    "phase_id": {
      "description": "생략하거나 비우면 Phase 소속 여부와 관계없이 조회.",
      "type": "string"
    },
    "plan_id": {
      "type": "string"
    },
    "scene_id": {
      "description": "생략하거나 비우면 Scene 연결 여부와 관계없이 조회.",
      "type": "string"
    },
    "status": {
      "anyOf": [
        {
          "const": "",
          "type": "string"
        },
        {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        }
      ],
      "description": "생략하거나 비우면 상태 필터를 적용하지 않음."
    },
    "target": {
      "enum": [
        "phase",
        "plan",
        "version"
      ],
      "type": "string"
    }
  },
  "required": [
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "limit": {
      "type": "integer"
    },
    "message": {
      "type": "string"
    },
    "phases": {
      "items": {
        "properties": {
          "created_at": {
            "description": "`audit` 또는 `all` 그룹에서 반환.",
            "type": "string"
          },
          "depends_on": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "description": {
            "description": "`description` 또는 `all` 그룹에서 반환.",
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "phase_id": {
            "type": "string"
          },
          "plan_count": {
            "type": "integer"
          },
          "previous_id": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "status": {
            "type": "string"
          },
          "updated_at": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "plan_id": {
      "type": "string"
    },
    "plans": {
      "items": {
        "properties": {
          "completed_summary": {
            "type": "string"
          },
          "file_name": {
            "description": "Plan의 순서 있는 프로젝트 파일명.",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "plan_id": {
            "type": "string"
          },
          "status": {
            "type": "string"
          },
          "title": {
            "type": "string"
          },
          "version_no": {
            "type": "integer"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    },
    "truncated": {
      "type": "boolean"
    },
    "version_no": {
      "type": "integer"
    },
    "versions": {
      "items": {
        "properties": {
          "artifact_dir": {
            "type": "string"
          },
          "created_at": {
            "type": "string"
          },
          "feedback": {
            "type": "string"
          },
          "status": {
            "type": "string"
          },
          "updated_at": {
            "type": "string"
          },
          "version_no": {
            "type": "integer"
          }
        },
        "type": "object"
      },
      "type": "array"
    }
  },
  "type": "object"
}
```

</details>


### 59. plan_09-rename_artifact_folder

**beyond · RhinoTerminal**

```txt
버전 1에서 산출물 폴더를 소유한 Plan의 루트 폴더명을 바꾼다. 새 버전을 만든 뒤에는 이전 버전 경로 보존을 위해 이름을 바꿀 수 없다. 새 Plan은 첫 plan_03-set_working tool에서 `artifact_name`으로 이름을 정한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "name": {
      "description": "경로 대신 폴더명 하나. `YYMMDD_` 접두사가 없으면 현재 날짜를 붙임. Windows 금지 문자 사용 불가.",
      "type": "string"
    },
    "plan_id": {
      "description": "생략하거나 비우면 현재 선택된 Plan 사용.",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "name": {
      "description": "경로 대신 폴더명 하나. `YYMMDD_` 접두사가 없으면 현재 날짜를 붙임. Windows 금지 문자 사용 불가.",
      "type": "string"
    },
    "plan_id": {
      "description": "생략하거나 비우면 현재 선택된 Plan 사용.",
      "type": "string"
    }
  },
  "required": [
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "artifact_dir": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "previous_artifact_dir": {
      "description": "폴더 이름이 실제로 변경된 경우에만 반환.",
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 60. plan_12-update

**beyond · RhinoTerminal**

```txt
Phase 또는 Plan의 현재 버전 작업 정보·상태·입출력 참조·판단 기록을 수정한다. `target`과 해당 대상에 허용된 필드를 최상위 인자로 전달한다.

`depends_on`은 `add`/`remove` 패치. `input_refs`, `output_refs`, `artifact_refs` 및 나머지 대상·상하위 관계 배열은 전체 교체. 생략·`null`은 기존 값 유지, 교체 배열의 `[]`는 전체 삭제.

응답 `status`는 모두 반영해 값이 바뀌면 `updated`, 바뀐 값이 없으면 `no_change`, 변경과 건너뛴 항목이 함께 있으면 `partial_success`. 이미 추가된 값, 없어서 지울 수 없는 값, 중복·잘못된 값과 두 목록에 동시에 넣은 값은 issues에서 확인.

Plan 완료(`target="plan"`, `status="completed"`)는 여기서 차단(`use_set_working_complete`)되며 `plan_03-set_working` tool(`mode="complete"`)로만 처리한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "artifact_refs": false,
            "child_plan": false,
            "completed_summary": false,
            "depends_on": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "properties": {
                    "add": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "remove": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "type": "null"
                }
              ],
              "description": "같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음."
            },
            "design_rationale": false,
            "feedback": false,
            "file_name": false,
            "goal": false,
            "grounding": false,
            "holon_ids": false,
            "input_refs": false,
            "output_refs": false,
            "parent_plan": false,
            "phase_id": {
              "description": "plan_08-list tool의 `target=\"phase\"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.",
              "type": "string"
            },
            "plan_id": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "빈 문자열은 연결 해제."
            },
            "scene_ids": false,
            "status": {
              "anyOf": [
                {
                  "enum": [
                    "pending",
                    "running",
                    "paused",
                    "completed",
                    "failed",
                    "blocked"
                  ],
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            },
            "takeaways": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "title": false
          },
          "required": [
            "phase_id"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "depends_on": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "properties": {
                    "add": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "remove": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "type": "null"
                }
              ],
              "description": "결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음."
            },
            "description": false,
            "name": false,
            "phase_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "빈 문자열은 Phase 소속 해제."
            },
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "작업 순서상 직전 Plan. 빈 문자열은 연결 해제."
            },
            "status": {
              "anyOf": [
                {
                  "enum": [
                    "pending",
                    "running",
                    "paused",
                    "completed",
                    "failed",
                    "blocked"
                  ],
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "`completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요."
            },
            "target": {
              "const": "plan",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "artifact_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "child_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음."
    },
    "completed_summary": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Plan 완료 시(또는 완료된 Plan 보완 시) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제."
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "depends_on": {
      "anyOf": [
        {
          "anyOf": [
            {
              "additionalProperties": false,
              "properties": {
                "add": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "remove": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                }
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음."
        },
        {
          "anyOf": [
            {
              "additionalProperties": false,
              "properties": {
                "add": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "remove": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                }
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음."
        }
      ]
    },
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 설명 삭제."
    },
    "design_rationale": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "`takeaways`에 담긴 설계 발전을 이끈 발상·문제의식·트레이드오프 판단 근거. 빈 문자열은 내용 삭제."
    },
    "feedback": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전의 `output_refs`에 대한 사용자 피드백·스케치·지적. 비어 있으면 진행 중, 채워지면 다음 버전 `grounding`으로 이어지는 연결 고리. 빈 문자열은 내용 삭제."
    },
    "file_name": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열로 교체. 입력 순서를 유지. 생략·`null`은 유지, `[]`는 연결 해제."
    },
    "goal": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이 Plan에서 합의된 설계 방향·범위·고정 조건·완료 기준. 합의한 범위·고정 조건은 사용자 확인 후에만 변경한다."
    },
    "grounding": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실). 빈 문자열은 내용 삭제."
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "input_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전 설계의 출발·참고 입력 참조 배열(전체 교체). 항목마다 `<항목 유형>: <이름·경로 등 참조 내용>`을 적는다. 예: `file: drawings/A-101.pdf`(프로젝트 루트 기준 상대경로), `layout: A-101`(Rhino Layout 이름), `named view: Entrance`(Named View 이름). 생략·`null`은 유지, `[]`는 비운다."
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 이름은 거부."
    },
    "output_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 Plan 버전에서 만들어 제출한 구체적 설계 산출물 배열(전체 교체). 예: `file: .rhinobeyond/produced/<file_id>/plan_xxx/01/review.pdf`, `layout: 1F_PLAN`, `named view: Entry_Iso`. 작업 중인 `.3dm` 프로젝트 모델 파일은 여기에 넣지 말고 `file_name`에 등록한다. 생략·`null`은 유지, `[]`는 비운다."
    },
    "parent_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음."
    },
    "phase_id": {
      "anyOf": [
        {
          "description": "plan_08-list tool의 `target=\"phase\"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.",
          "type": "string"
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "빈 문자열은 Phase 소속 해제."
        }
      ]
    },
    "plan_id": {
      "description": "plan_08-list tool의 target=\"plan\" 응답에 있는 plans[].plan_id 또는 plan_05-get tool의 plan_id",
      "type": "string"
    },
    "previous_id": {
      "anyOf": [
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "빈 문자열은 연결 해제."
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "작업 순서상 직전 Plan. 빈 문자열은 연결 해제."
        }
      ]
    },
    "scene_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "anyOf": [
        {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        },
        {
          "type": "null"
        },
        {
          "anyOf": [
            {
              "enum": [
                "pending",
                "running",
                "paused",
                "completed",
                "failed",
                "blocked"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "`completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요."
        }
      ]
    },
    "takeaways": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "작업 로그(`~했다`)가 아니라, `grounding`에서 출발해 이번 버전에서 발전·구축된 설계안의 공간·구축·동선 변화와 확인된 결과. 빈 문자열은 내용 삭제."
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "title": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 제목은 거부."
    }
  },
  "required": [
    "connection_id",
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "artifact_refs": false,
            "child_plan": false,
            "completed_summary": false,
            "depends_on": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "properties": {
                    "add": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "remove": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "type": "null"
                }
              ],
              "description": "같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음."
            },
            "design_rationale": false,
            "feedback": false,
            "file_name": false,
            "goal": false,
            "grounding": false,
            "holon_ids": false,
            "input_refs": false,
            "output_refs": false,
            "parent_plan": false,
            "phase_id": {
              "description": "plan_08-list tool의 `target=\"phase\"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.",
              "type": "string"
            },
            "plan_id": false,
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "빈 문자열은 연결 해제."
            },
            "scene_ids": false,
            "status": {
              "anyOf": [
                {
                  "enum": [
                    "pending",
                    "running",
                    "paused",
                    "completed",
                    "failed",
                    "blocked"
                  ],
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ]
            },
            "takeaways": false,
            "target": {
              "const": "phase",
              "type": "string"
            },
            "title": false
          },
          "required": [
            "phase_id"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "depends_on": {
              "anyOf": [
                {
                  "additionalProperties": false,
                  "properties": {
                    "add": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    },
                    "remove": {
                      "items": {
                        "type": "string"
                      },
                      "type": "array"
                    }
                  },
                  "type": "object"
                },
                {
                  "type": "null"
                }
              ],
              "description": "결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음."
            },
            "description": false,
            "name": false,
            "phase_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "빈 문자열은 Phase 소속 해제."
            },
            "previous_id": {
              "anyOf": [
                {
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "작업 순서상 직전 Plan. 빈 문자열은 연결 해제."
            },
            "status": {
              "anyOf": [
                {
                  "enum": [
                    "pending",
                    "running",
                    "paused",
                    "completed",
                    "failed",
                    "blocked"
                  ],
                  "type": "string"
                },
                {
                  "type": "null"
                }
              ],
              "description": "`completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요."
            },
            "target": {
              "const": "plan",
              "type": "string"
            }
          },
          "required": [
            "plan_id"
          ]
        }
      }
    ]
  },
  "properties": {
    "artifact_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "child_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음."
    },
    "completed_summary": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Plan 완료 시(또는 완료된 Plan 보완 시) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제."
    },
    "depends_on": {
      "anyOf": [
        {
          "anyOf": [
            {
              "additionalProperties": false,
              "properties": {
                "add": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "remove": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                }
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음."
        },
        {
          "anyOf": [
            {
              "additionalProperties": false,
              "properties": {
                "add": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                },
                "remove": {
                  "items": {
                    "type": "string"
                  },
                  "type": "array"
                }
              },
              "type": "object"
            },
            {
              "type": "null"
            }
          ],
          "description": "결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음."
        }
      ]
    },
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 설명 삭제."
    },
    "design_rationale": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "`takeaways`에 담긴 설계 발전을 이끈 발상·문제의식·트레이드오프 판단 근거. 빈 문자열은 내용 삭제."
    },
    "feedback": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전의 `output_refs`에 대한 사용자 피드백·스케치·지적. 비어 있으면 진행 중, 채워지면 다음 버전 `grounding`으로 이어지는 연결 고리. 빈 문자열은 내용 삭제."
    },
    "file_name": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열로 교체. 입력 순서를 유지. 생략·`null`은 유지, `[]`는 연결 해제."
    },
    "goal": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "이 Plan에서 합의된 설계 방향·범위·고정 조건·완료 기준. 합의한 범위·고정 조건은 사용자 확인 후에만 변경한다."
    },
    "grounding": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실). 빈 문자열은 내용 삭제."
    },
    "holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "input_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 버전 설계의 출발·참고 입력 참조 배열(전체 교체). 항목마다 `<항목 유형>: <이름·경로 등 참조 내용>`을 적는다. 예: `file: drawings/A-101.pdf`(프로젝트 루트 기준 상대경로), `layout: A-101`(Rhino Layout 이름), `named view: Entrance`(Named View 이름). 생략·`null`은 유지, `[]`는 비운다."
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 이름은 거부."
    },
    "output_refs": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "이번 Plan 버전에서 만들어 제출한 구체적 설계 산출물 배열(전체 교체). 예: `file: .rhinobeyond/produced/<file_id>/plan_xxx/01/review.pdf`, `layout: 1F_PLAN`, `named view: Entry_Iso`. 작업 중인 `.3dm` 프로젝트 모델 파일은 여기에 넣지 말고 `file_name`에 등록한다. 생략·`null`은 유지, `[]`는 비운다."
    },
    "parent_plan": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음."
    },
    "phase_id": {
      "anyOf": [
        {
          "description": "plan_08-list tool의 `target=\"phase\"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.",
          "type": "string"
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "빈 문자열은 Phase 소속 해제."
        }
      ]
    },
    "plan_id": {
      "description": "plan_08-list tool의 target=\"plan\" 응답에 있는 plans[].plan_id 또는 plan_05-get tool의 plan_id",
      "type": "string"
    },
    "previous_id": {
      "anyOf": [
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "빈 문자열은 연결 해제."
        },
        {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "작업 순서상 직전 Plan. 빈 문자열은 연결 해제."
        }
      ]
    },
    "scene_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "status": {
      "anyOf": [
        {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        },
        {
          "type": "null"
        },
        {
          "anyOf": [
            {
              "enum": [
                "pending",
                "running",
                "paused",
                "completed",
                "failed",
                "blocked"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "`completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요."
        }
      ]
    },
    "takeaways": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "작업 로그(`~했다`)가 아니라, `grounding`에서 출발해 이번 버전에서 발전·구축된 설계안의 공간·구축·동선 변화와 확인된 결과. 빈 문자열은 내용 삭제."
    },
    "target": {
      "enum": [
        "phase",
        "plan"
      ],
      "type": "string"
    },
    "title": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 제목은 거부."
    }
  },
  "required": [
    "target"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "changed": {
      "description": "실제 저장 값이 바뀌었으면 true.",
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "issues": {
      "description": "이 목록에 없는 변경은 저장되었을 수 있음.",
      "items": {
        "properties": {
          "field": {
            "type": "string"
          },
          "index": {
            "description": "해당 패치 배열에서의 0 기반 위치.",
            "type": "integer"
          },
          "operation": {
            "description": "`add` 또는 `remove`.",
            "type": "string"
          },
          "reason": {
            "type": "string"
          },
          "value": {}
        },
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "next_step_guide": {
      "type": "string"
    },
    "phase": {
      "properties": {
        "phase_id": {
          "type": "string"
        },
        "status": {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        }
      },
      "type": "object"
    },
    "plan": {
      "properties": {
        "plan_id": {
          "type": "string"
        },
        "status": {
          "enum": [
            "pending",
            "running",
            "paused",
            "completed",
            "failed",
            "blocked"
          ],
          "type": "string"
        },
        "version_no": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "status": {
      "description": "수정 결과. 실제 변경은 updated, 무변경은 no_change, 변경과 건너뛴 항목이 함께 있으면 partial_success.",
      "enum": [
        "updated",
        "no_change",
        "partial_success",
        "error"
      ],
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 61. research_01-get_construction_guidance

**beyond · RhinoTerminal**

```txt
구법 후보와 예비 부재 깊이를 조회한다. `field_groups`를 생략하면 요약을 반환한다. 구축 상세 이름, 부재 역할, 깊이, 재료 참조는 `rules`를 요청한다. 객체에 기록한 구법은 inspect_02-get_objects tool의 `fields: ["user_text"]`로 읽고 `filters.user_text`의 `construction_system` 값으로 찾는다. 읽어낸 값을 `system_id`에 전달해 같은 라이브러리 항목을 조회한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "floor, wall, roof, foundation. 기본값은 전체.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_reference_data": {
      "description": "`load_kn` 산정에 참고할 용도별 활하중(kPa)과 재료 밀도(kg/m³)를 포함.",
      "type": "boolean"
    },
    "material": {
      "description": "`Wood`, `Steel`, `Concrete`. `S355`는 `Steel`로 조회.",
      "type": "string"
    },
    "query": {
      "description": "예: `glulam`, `longspan`, `bearing wall`.",
      "type": "string"
    },
    "span_m": {
      "description": "양수면 경간 적합 여부와 권장 깊이 계산. 벽 구법에는 비지지 높이.",
      "type": "number"
    },
    "structure_type": {
      "description": "`beam`, `truss`, `shell`, `frame`, `canopy`, `gridshell`, `membrane`, `highrise`.",
      "type": "string"
    },
    "system_id": {
      "description": "라이브러리 ID와 대소문자까지 일치하는 구법을 조회. 기본값은 전체.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "category": {
      "description": "floor, wall, roof, foundation. 기본값은 전체.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_reference_data": {
      "description": "`load_kn` 산정에 참고할 용도별 활하중(kPa)과 재료 밀도(kg/m³)를 포함.",
      "type": "boolean"
    },
    "material": {
      "description": "`Wood`, `Steel`, `Concrete`. `S355`는 `Steel`로 조회.",
      "type": "string"
    },
    "query": {
      "description": "예: `glulam`, `longspan`, `bearing wall`.",
      "type": "string"
    },
    "span_m": {
      "description": "양수면 경간 적합 여부와 권장 깊이 계산. 벽 구법에는 비지지 높이.",
      "type": "number"
    },
    "structure_type": {
      "description": "`beam`, `truss`, `shell`, `frame`, `canopy`, `gridshell`, `membrane`, `highrise`.",
      "type": "string"
    },
    "system_id": {
      "description": "라이브러리 ID와 대소문자까지 일치하는 구법을 조회. 기본값은 전체.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "reference": {
      "properties": {
        "egress_rules": {
          "additionalProperties": true,
          "type": "object"
        },
        "live_loads_kpa": {
          "additionalProperties": {
            "type": "number"
          },
          "type": "object"
        },
        "material_densities_kg_m3": {
          "additionalProperties": {
            "type": "number"
          },
          "type": "object"
        },
        "notes": {
          "type": "string"
        }
      },
      "required": [
        "live_loads_kpa",
        "material_densities_kg_m3",
        "egress_rules",
        "notes"
      ],
      "type": "object"
    },
    "source": {
      "type": "string"
    },
    "systems": {
      "items": {
        "properties": {
          "category": {
            "type": "string"
          },
          "construction_detail": {
            "description": "field_groups: [\"rules\"]에 포함되는 라이브러리 등록명. 선택한 행의 값 그대로 model_01-assign_material tool의 construction_detail에 전달.",
            "type": "string"
          },
          "depth_guidance": {
            "items": {
              "properties": {
                "element": {
                  "type": "string"
                },
                "rule": {
                  "type": "string"
                },
                "suggested_depth_mm": {
                  "type": "number"
                }
              },
              "type": "object"
            },
            "type": "array"
          },
          "elements": {
            "items": {
              "properties": {
                "note": {
                  "type": "string"
                },
                "role": {
                  "type": "string"
                }
              },
              "required": [
                "role"
              ],
              "type": "object"
            },
            "type": "array"
          },
          "fits_span": {
            "description": "경험칙의 경간 범위에 해당하는지 표시. 내력은 별도 검토.",
            "type": "boolean"
          },
          "name": {
            "type": "string"
          },
          "render_material_ids": {
            "description": "model_01-assign_material tool에 전달할 재료 ID 후보.",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "structural_material": {
            "type": "string"
          },
          "system_id": {
            "description": "선택한 구법의 라이브러리 ID. 같은 행의 construction_detail과 함께 model_01-assign_material tool의 construction_system에 이 ID를 전달. 유형 조회에도 사용.",
            "type": "string"
          }
        },
        "required": [
          "system_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "total": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 62. research_02-get_typology_narrative

**beyond · RhinoTerminal**

```txt
건축 유형 조회. 서사·선례·관련 구법은 `field_groups: ["narrative"]`로 요청한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "construction_system": {
      "description": "research_01-get_construction_guidance tool의 `system_id`.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 5,
      "description": "기본값 5",
      "type": "integer"
    },
    "query": {
      "description": "예: `courtyard`, `skyscraper`, `timber hall`.",
      "type": "string"
    },
    "structure_type": {
      "description": "research_01-get_construction_guidance tool과 같은 구조 유형.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "construction_system": {
      "description": "research_01-get_construction_guidance tool의 `system_id`.",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "limit": {
      "default": 5,
      "description": "기본값 5",
      "type": "integer"
    },
    "query": {
      "description": "예: `courtyard`, `skyscraper`, `timber hall`.",
      "type": "string"
    },
    "structure_type": {
      "description": "research_01-get_construction_guidance tool과 같은 구조 유형.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "entries": {
      "items": {
        "properties": {
          "era": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "narrative": {
            "type": "string"
          },
          "precedents": {
            "items": {
              "properties": {
                "date": {
                  "type": "string"
                },
                "name": {
                  "type": "string"
                },
                "place": {
                  "type": "string"
                }
              },
              "type": "object"
            },
            "type": "array"
          },
          "region": {
            "type": "string"
          },
          "related_construction_systems": {
            "description": "research_01-get_construction_guidance tool의 `query`로 검색 가능.",
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "typology_id": {
            "type": "string"
          },
          "urban_role": {
            "type": "string"
          }
        },
        "required": [
          "typology_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "source": {
      "type": "string"
    },
    "total": {
      "description": "`limit` 적용 전 전체 일치 수.",
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 63. research_03-search_details

**beyond · RhinoTerminal**

```txt
건축 자료 출처의 제목·태그·형식 검색. URL과 이용 조건은 `field_groups: ["all"]`로 요청한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "query": {
      "description": "빈 문자열로 출처 목록 조회. 검색 가능한 단어가 없으면 `invalid_query`.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "rules",
              "narrative",
              "source",
              "metadata",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "query": {
      "description": "빈 문자열로 출처 목록 조회. 검색 가능한 단어가 없으면 `invalid_query`.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "scope": {
      "type": "string"
    },
    "sources": {
      "items": {
        "properties": {
          "access": {
            "type": "string"
          },
          "formats": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "generation_use": {
            "type": "string"
          },
          "matched_terms": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "redistribution": {
            "type": "string"
          },
          "source_id": {
            "type": "string"
          },
          "tags": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "terms_url": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ]
          },
          "title": {
            "type": "string"
          },
          "url": {
            "type": "string"
          }
        },
        "required": [
          "source_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 64. scene_01-add_objects

**beyond · RhinoTerminal**

```txt
Rhino 객체 또는 일반 그룹을 Scene에 추가한다. Holon과 그 내부 중첩 그룹은 일반 그룹으로 등록하지 않는다. 인덱스는 각 배열에서 0부터 센다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "description": "현재 문서의 일반 Rhino 그룹 GUID, 최대 64개.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "object_ids": {
      "description": "최대 4096개. object_ids 또는 group_ids가 필요하다.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "description": "현재 문서의 일반 Rhino 그룹 GUID, 최대 64개.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "object_ids": {
      "description": "최대 4096개. object_ids 또는 group_ids가 필요하다.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "already_present_group_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "already_present_indices": {
      "description": "Holon을 통해 이미 포함된 객체도 해당",
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "failed_group_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "failed_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 65. scene_02-create

**beyond · RhinoTerminal**

```txt
설계 영역이나 프로그램, 상황을 나타내는 Scene 생성
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "description": {
      "type": "string"
    },
    "file_name": {
      "description": "context_04-get_project_info tool의 project.files에 등록된 파일명으로, 폴더 제외",
      "type": "string"
    },
    "name": {
      "description": "빈 이름은 Untitled scene으로 저장.",
      "type": "string"
    },
    "units": {
      "description": "기본 mm",
      "enum": [
        "mm",
        "cm",
        "m",
        "in",
        "ft"
      ],
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "description": {
      "type": "string"
    },
    "file_name": {
      "description": "context_04-get_project_info tool의 project.files에 등록된 파일명으로, 폴더 제외",
      "type": "string"
    },
    "name": {
      "description": "빈 이름은 Untitled scene으로 저장.",
      "type": "string"
    },
    "units": {
      "description": "기본 mm",
      "enum": [
        "mm",
        "cm",
        "m",
        "in",
        "ft"
      ],
      "type": "string"
    }
  },
  "required": [
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "scene": {
      "properties": {
        "revision": {
          "type": "integer"
        },
        "scene_id": {
          "type": "string"
        }
      },
      "required": [
        "scene_id",
        "revision"
      ],
      "type": "object"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 66. scene_03-focus_holons

**beyond · RhinoTerminal**

```txt
Holon의 유효 구성원을 선택·격리·확대한다. 격리 해제는 view_change.restore_visibility_command를 쓴다. 카메라와 선택은 별도로 복원한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "holon_ids": {
      "description": "서로 다른 ID 1~32개. 유효 최상위 객체는 최대 4096개",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "connection_id",
    "holon_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "holon_ids": {
      "description": "서로 다른 ID 1~32개. 유효 최상위 객체는 최대 4096개",
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "holon_ids"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "failed_stage": {
      "description": "validate, select, isolate, verify_selection, zoom_selected, redraw 중 실패한 단계.",
      "type": "string"
    },
    "focus_observation": {
      "properties": {
        "after_failure": {
          "properties": {
            "camera_location": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "camera_target": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "frustum": {
              "description": "left, right, bottom, top, near, far",
              "items": {
                "type": "number"
              },
              "maxItems": 6,
              "minItems": 6,
              "type": "array"
            },
            "observation_error": {
              "type": "string"
            },
            "parallel_projection": {
              "type": "boolean"
            },
            "viewport_id": {
              "type": "string"
            }
          },
          "type": "object"
        },
        "before_zoom": {
          "properties": {
            "camera_location": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "camera_target": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "frustum": {
              "description": "left, right, bottom, top, near, far",
              "items": {
                "type": "number"
              },
              "maxItems": 6,
              "minItems": 6,
              "type": "array"
            },
            "observation_error": {
              "type": "string"
            },
            "parallel_projection": {
              "type": "boolean"
            },
            "viewport_id": {
              "type": "string"
            }
          },
          "type": "object"
        },
        "target_bounds": {
          "description": "문서 단위의 대상 합집합 경계.",
          "properties": {
            "max": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            },
            "min": {
              "items": {
                "type": "number"
              },
              "maxItems": 3,
              "minItems": 3,
              "type": "array"
            }
          },
          "required": [
            "min",
            "max"
          ],
          "type": "object"
        },
        "target_bounds_error": {
          "type": "string"
        },
        "target_count": {
          "type": "integer"
        },
        "zoom_bounding_box": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "zoom_extents_selected": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        }
      },
      "type": "object"
    },
    "locked_context_remains_visible": {
      "type": "boolean"
    },
    "message": {
      "type": "string"
    },
    "model_path": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "null이면 뷰 변경 적용을 확인하지 못한 상태."
    },
    "requires_reconciliation": {
      "description": "true면 현재 Rhino 상태를 확인한 뒤 다음 작업을 결정.",
      "type": "boolean"
    },
    "selected_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "status": {
      "type": "string"
    },
    "view_change": {
      "properties": {
        "display_mode_changed": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "isolated": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "restore_visibility_command": {
          "description": "격리 가시성만 복구. 카메라와 선택은 별도로 확인.",
          "type": "string"
        },
        "selection_changed": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ]
        },
        "zoom_method": {
          "description": "selected는 기본 선택 확대, bounding_box는 기본 확대 실패 후 대상 경계로 확대한 경우.",
          "enum": [
            "selected",
            "bounding_box"
          ],
          "type": "string"
        },
        "zoom_selected": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "description": "선택 확대 또는 대체 경계 확대를 완료하면 true."
        }
      },
      "type": "object"
    },
    "viewport_id": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 67. scene_04-get

**beyond · RhinoTerminal**

```txt
저장된 Scene과 Holon·객체 수를 조회한다. `direct_holons`는 이 Scene에 직접 추가한 Holon만 나열한다. 부모 Holon을 통해서만 포함된 자손은 이 목록에 추가하지 않는다. 현재 Rhino 구성원은 scene_06-get_objects tool에서 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "scene": {
      "properties": {
        "description": {
          "type": "string"
        },
        "direct_group_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "direct_holons": {
          "items": {
            "properties": {
              "holon_id": {
                "type": "string"
              },
              "meaning": {
                "anyOf": [
                  {
                    "type": "string"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "name": {
                "type": "string"
              }
            },
            "required": [
              "holon_id",
              "name",
              "meaning"
            ],
            "type": "object"
          },
          "type": "array"
        },
        "direct_objects": {
          "type": "integer"
        },
        "file_name": {
          "type": "string"
        },
        "holons": {
          "description": "조회에 사용하는 Holon 루트 수. 직접 연결 목록과 개수가 다를 수 있다.",
          "type": "integer"
        },
        "name": {
          "type": "string"
        },
        "objects": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "description": "직접 등록 또는 제외 override가 있으면 저장된 정보만으로 수를 확정하기 어려워 null 반환"
        },
        "revision": {
          "type": "integer"
        },
        "units": {
          "enum": [
            "mm",
            "cm",
            "m",
            "in",
            "ft"
          ],
          "type": "string"
        },
        "updated_at": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 68. scene_05-get_holon

**beyond · RhinoTerminal**

```txt
Holon의 등록 정보와 구성원 조회. live=true로 현재 Rhino 상태를 등록 정보와 대조하고 requires_sync로 동기화 필요 여부를 확인. recursive=true는 Rhino 블록 정의 경계는 유지하며 자손 Holon을 확장. include_ids=true일 때도 입력한 holon_id는 요약에서 생략.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "references",
              "geometry",
              "scope",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "holon_id": {
      "description": "include_ids=true로 조회하거나 이전 등록 결과에서 확인한 Holon ID",
      "type": "string"
    },
    "include_ids": {
      "description": "요청한 필드 그룹에 해당하는 ID만 포함",
      "type": "boolean"
    },
    "live": {
      "type": "boolean"
    },
    "recursive": {
      "type": "boolean"
    }
  },
  "required": [
    "connection_id",
    "holon_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "references",
              "geometry",
              "scope",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "holon_id": {
      "description": "include_ids=true로 조회하거나 이전 등록 결과에서 확인한 Holon ID",
      "type": "string"
    },
    "include_ids": {
      "description": "요청한 필드 그룹에 해당하는 ID만 포함",
      "type": "boolean"
    },
    "live": {
      "type": "boolean"
    },
    "recursive": {
      "type": "boolean"
    }
  },
  "required": [
    "holon_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "holon": {
      "properties": {
        "availability": {
          "description": "등록 정보와 현재 관찰 결과의 구분은 live_verified로 확인",
          "type": "string"
        },
        "bounds_mm": {
          "anyOf": [
            {
              "items": {
                "type": "number"
              },
              "maxItems": 6,
              "minItems": 6,
              "type": "array"
            },
            {
              "type": "null"
            }
          ],
          "description": "`geometry` 또는 `all`에서 반환하는 유효 구성원의 경계."
        },
        "child_holon_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "created_at": {
          "description": "`audit` 또는 `all`에서 반환.",
          "type": "string"
        },
        "effective_object_count": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "effective_objects": {
          "items": {
            "properties": {
              "bounds_mm": {
                "items": {
                  "type": "number"
                },
                "maxItems": 6,
                "minItems": 6,
                "type": "array"
              },
              "holon_id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "object_type": {
                "type": "string"
              },
              "rhino_guid": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "file_name": {
          "description": "`scope` 또는 `all`에서 반환.",
          "type": "string"
        },
        "live_verified": {
          "type": "boolean"
        },
        "meaning": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ]
        },
        "model_path": {
          "type": "string"
        },
        "name": {
          "type": "string"
        },
        "object_count": {
          "type": "integer"
        },
        "objects": {
          "items": {
            "properties": {
              "bounds_mm": {
                "items": {
                  "type": "number"
                },
                "maxItems": 6,
                "minItems": 6,
                "type": "array"
              },
              "holon_id": {
                "type": "string"
              },
              "name": {
                "type": "string"
              },
              "object_type": {
                "type": "string"
              },
              "rhino_guid": {
                "type": "string"
              }
            },
            "type": "object"
          },
          "type": "array"
        },
        "parent_holon_id": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "description": "`references` 또는 `all`과 include_ids=true에서 반환."
        },
        "requires_sync": {
          "type": "boolean"
        },
        "rhino_group_id": {
          "type": "string"
        },
        "scene_ids": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "updated_at": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 69. scene_06-get_objects

**beyond · RhinoTerminal**

```txt
현재 Rhino 문서에서 Scene의 직접 객체와 Holon 구성원 조회. Scene에서 제외한 구성원은 생략.
페이지 기본값은 limit=50, offset=0이며 limit은 1~200이다. truncated이면 같은 조건에서 반환한 항목 수만큼 offset을 늘린다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "지정한 경로가 연결 문서와 일치해야 함",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "limit": {
      "type": "integer"
    },
    "offset": {
      "type": "integer"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "지정한 경로가 연결 문서와 일치해야 함",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "limit": {
      "type": "integer"
    },
    "offset": {
      "type": "integer"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "missing_object_ids": {
      "description": "현재 문서에 존재하지 않는 직접 등록 객체 GUID 목록.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "model_path": {
      "type": "string"
    },
    "objects": {
      "items": {
        "properties": {
          "bounds_mm": {
            "items": {
              "type": "number"
            },
            "maxItems": 6,
            "minItems": 6,
            "type": "array"
          },
          "holon_id": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "object_type": {
            "type": "string"
          },
          "rhino_guid": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "stale_membership_count": {
      "description": "현재 문서에서 누락된 직접 등록 멤버십 수.",
      "type": "integer"
    },
    "status": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    },
    "truncated": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 70. scene_07-list

**beyond · RhinoTerminal**

```txt
공유 프로젝트 DB의 Scene 목록 조회. Scene 상세는 scene_04-get tool, 현재 Rhino 구성원은 scene_06-get_objects tool로 조회.
페이지 기본값은 limit=50, offset=0이며 limit은 1~200이다. truncated이면 같은 조건에서 반환한 항목 수만큼 offset을 늘린다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "file_name": {
      "description": "확장자를 포함한 정확한 프로젝트 파일명. 생략 시 프로젝트 전체 범위에서 조회",
      "type": "string"
    },
    "limit": {
      "type": "integer"
    },
    "name": {
      "description": "대소문자를 구분하지 않는 부분 검색",
      "type": "string"
    },
    "offset": {
      "type": "integer"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "scope",
              "state",
              "geometry",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "file_name": {
      "description": "확장자를 포함한 정확한 프로젝트 파일명. 생략 시 프로젝트 전체 범위에서 조회",
      "type": "string"
    },
    "limit": {
      "type": "integer"
    },
    "name": {
      "description": "대소문자를 구분하지 않는 부분 검색",
      "type": "string"
    },
    "offset": {
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "scenes": {
      "items": {
        "properties": {
          "created_at": {
            "type": "string"
          },
          "description": {
            "type": "string"
          },
          "file_name": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "revision": {
            "type": "integer"
          },
          "scene_id": {
            "type": "string"
          },
          "units": {
            "enum": [
              "mm",
              "cm",
              "m",
              "in",
              "ft"
            ],
            "type": "string"
          },
          "updated_at": {
            "type": "string"
          }
        },
        "required": [
          "scene_id"
        ],
        "type": "object"
      },
      "type": "array"
    },
    "status": {
      "type": "string"
    },
    "total": {
      "type": "integer"
    },
    "truncated": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 71. scene_08-list_holons

**beyond · RhinoTerminal**

```txt
모델에서 저장된 Holon 등록 목록 조회. Scene을 지정하면 연결된 Holon을, 생략하면 기본으로 최상위 Holon을 조회. recursive=true는 자손을 포함하며 이 자손은 Scene에 직접 등록되지 않았을 수 있다. 현재 Rhino 구성원은 scene_05-get_holon tool에서 live=true로 조회.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "관리형 세션에서 생략하면 연결된 모델 기준",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "references",
              "geometry",
              "scope",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "recursive": {
      "type": "boolean"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "관리형 세션에서 생략하면 연결된 모델 기준",
      "type": "string"
    },
    "field_groups": {
      "anyOf": [
        {
          "items": {
            "enum": [
              "references",
              "geometry",
              "scope",
              "audit",
              "all"
            ],
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ]
    },
    "include_ids": {
      "type": "boolean"
    },
    "recursive": {
      "type": "boolean"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "holons": {
      "items": {
        "properties": {
          "availability": {
            "type": "string"
          },
          "bounds_mm": {
            "anyOf": [
              {
                "items": {
                  "type": "number"
                },
                "maxItems": 6,
                "minItems": 6,
                "type": "array"
              },
              {
                "type": "null"
              }
            ],
            "description": "`geometry` 또는 `all`에서 반환하는 유효 구성원의 경계."
          },
          "child_holon_ids": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "created_at": {
            "description": "`audit` 또는 `all`에서 반환.",
            "type": "string"
          },
          "effective_object_count": {
            "anyOf": [
              {
                "type": "integer"
              },
              {
                "type": "null"
              }
            ]
          },
          "file_name": {
            "description": "`scope` 또는 `all`에서 반환.",
            "type": "string"
          },
          "holon_id": {
            "type": "string"
          },
          "model_path": {
            "type": "string"
          },
          "name": {
            "type": "string"
          },
          "object_count": {
            "type": "integer"
          },
          "parent_holon_id": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ],
            "description": "`references` 또는 `all`과 include_ids=true에서 반환."
          },
          "requires_sync": {
            "type": "boolean"
          },
          "rhino_group_id": {
            "type": "string"
          },
          "scene_ids": {
            "items": {
              "type": "string"
            },
            "type": "array"
          },
          "updated_at": {
            "type": "string"
          }
        },
        "type": "object"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 72. scene_09-remove_holon

**beyond · RhinoTerminal**

```txt
Holon 등록 해제. Rhino 형상과 그룹은 보존. 변경 여부가 불확실하면 scene_11-sync_holon tool로 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "holon_id": {
      "description": "이 Holon을 참조하는 부모 Holon과 Plan의 관계를 먼저 해제",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "holon_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "holon_id": {
      "description": "이 Holon을 참조하는 부모 Holon과 Plan의 관계를 먼저 해제",
      "type": "string"
    }
  },
  "required": [
    "holon_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "expected_model_path": {
      "type": "string"
    },
    "holon_id": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 73. scene_10-remove_objects

**beyond · RhinoTerminal**

```txt
객체를 Scene에서 제외하거나 일반 그룹의 직접 등록을 해제한다. Rhino 형상과 그룹, 다른 Scene 관계는 보존한다. 인덱스는 각 배열에서 0부터 센다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "description": "직접 등록한 일반 Rhino 그룹 GUID, 최대 64개.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "object_ids": {
      "description": "최대 4096개. object_ids 또는 group_ids가 필요하다.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "group_ids": {
      "description": "직접 등록한 일반 Rhino 그룹 GUID, 최대 64개.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "object_ids": {
      "description": "최대 4096개. object_ids 또는 group_ids가 필요하다.",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "already_absent_group_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "already_absent_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "failed_group_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "failed_indices": {
      "items": {
        "type": "integer"
      },
      "type": "array"
    },
    "message": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 74. scene_11-sync_holon

**beyond · RhinoTerminal**

```txt
현재 Rhino 구성원으로 Holon 등록 정보를 갱신한다. holon_ids 또는 scene_id로 대상을 선택한다. 둘 다 생략하면 연결 모델 전체를 확인한다. holon_ids는 서로 다른 ID 1~64개다. 한 Holon의 그룹 일치를 확인하려면 holon_id와 rhino_group_id를 함께 보낸다. Scene 범위에 부모 Holon이 빠져 있거나 Undo 복원이 해당 문서의 일반 그룹 상한을 넘기면 쓰지 않고 거절한다. 응답의 next_action을 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "holon_id": false,
        "rhino_group_id": false,
        "scene_id": false
      },
      "required": [
        "holon_ids"
      ]
    },
    {
      "properties": {
        "holon_ids": false,
        "scene_id": false
      },
      "required": [
        "holon_id"
      ]
    },
    {
      "properties": {
        "holon_id": false,
        "holon_ids": false,
        "rhino_group_id": false
      }
    }
  ],
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "type": "string"
    },
    "holon_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "prune_missing_objects": {
      "default": false,
      "description": "true이면 scene_id 또는 전체 문서 동기화 시 문서에 없는 직접 등록 Scene 객체 멤버십을 정리한다. · 기본값 false",
      "type": "boolean"
    },
    "rhino_group_id": {
      "type": "string"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "anyOf": [
    {
      "properties": {
        "holon_id": false,
        "rhino_group_id": false,
        "scene_id": false
      },
      "required": [
        "holon_ids"
      ]
    },
    {
      "properties": {
        "holon_ids": false,
        "scene_id": false
      },
      "required": [
        "holon_id"
      ]
    },
    {
      "properties": {
        "holon_id": false,
        "holon_ids": false,
        "rhino_group_id": false
      }
    }
  ],
  "properties": {
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "type": "string"
    },
    "holon_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "prune_missing_objects": {
      "default": false,
      "description": "true이면 scene_id 또는 전체 문서 동기화 시 문서에 없는 직접 등록 Scene 객체 멤버십을 정리한다. · 기본값 false",
      "type": "boolean"
    },
    "rhino_group_id": {
      "type": "string"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "changed": {
      "description": "등록 내용이 바뀐 항목만 계산하며 변경이 없으면 리비전 유지",
      "type": "integer"
    },
    "checked": {
      "type": "integer"
    },
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "live_verified": {
      "description": "모든 대상의 현재 Rhino 상태를 문제 없이 확인한 경우 true",
      "type": "boolean"
    },
    "message": {
      "type": "string"
    },
    "missing_holon_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "missing_parent_holon_ids": {
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "next_action": {
      "type": "string"
    },
    "problems": {
      "description": "문제 항목과 무관한 유효 등록은 함께 갱신될 수 있음",
      "items": {},
      "type": "array"
    },
    "pruned_object_ids": {
      "description": "prune_missing_objects=true일 때 정리된 직접 등록 객체 GUID 목록",
      "items": {
        "type": "string"
      },
      "type": "array"
    },
    "scene_revisions": {
      "additionalProperties": {
        "type": "integer"
      },
      "type": "object"
    },
    "status": {
      "type": "string"
    },
    "unavailable": {
      "description": "present 이외 상태의 등록 수",
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>


### 75. scene_12-update

**beyond · RhinoTerminal**

```txt
Scene의 이름, 설명, 프로젝트 파일 연결 수정. 생략하거나 null인 항목은 기존 값을 유지한다. DB 이름 저장과 Rhino 표시 반영은 별도 결과다. Undo/Redo 보존을 위해 현재 Rhino 표시를 쓰지 않으며 타 문서도 열지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 설명 삭제."
    },
    "file_name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 파일 연결 해제."
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 이름은 Untitled scene으로 저장."
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "description": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 설명 삭제."
    },
    "file_name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 문자열은 파일 연결 해제."
    },
    "name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 이름은 Untitled scene으로 저장."
    },
    "scene_id": {
      "description": "scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID",
      "type": "string"
    }
  },
  "required": [
    "scene_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "scene": {
      "description": "저장된 값이 바뀌면 증가",
      "properties": {
        "revision": {
          "type": "integer"
        },
        "scene_id": {
          "type": "string"
        }
      },
      "required": [
        "revision"
      ],
      "type": "object"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 76. scene_13-upsert_holon

**beyond · RhinoTerminal**

```txt
건축 요소의 묶음을 Holon으로 등록하거나 갱신한다. 기존 그룹 이름은 Rhino에서 읽는다. 같은 그룹의 일반 Scene 소속은 Holon 연결로 이전한다. 일반 소속이 없는 새 Holon은 Scene 연결 없이 등록한다. 등록 변경 여부가 불확실하면 scene_11-sync_holon tool로 확인한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "child_holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 배열은 기존 자식 분리, 생략은 유지. 자식당 부모 한 개만 허용하며 순환 금지"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "description": "생략하면 새 Holon 등록",
      "type": "string"
    },
    "meaning": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Holon 의미를 설정하거나 수정한다. 생략하면 기존 값을 유지하고 null은 값을 지운다."
    },
    "name": {
      "description": "새 Rhino 그룹을 만들 때 필수. 기존 그룹을 등록할 때는 생략할 수 있으며 Rhino 그룹 이름을 사용한다.",
      "type": "string"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "최상위 Rhino 객체만 지정 가능하며 객체당 Holon 한 개. 생략하면 rhino_group_id 또는 기존 Holon에 연결된 그룹의 구성원을 사용한다. 빈 배열은 child_holon_ids가 있는 부모에만 허용한다."
    },
    "rhino_group_id": {
      "description": "기존 Rhino 그룹을 새 Holon으로 등록하면서 이름을 생략할 때 이 GUID가 필요하다.",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "child_holon_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "빈 배열은 기존 자식 분리, 생략은 유지. 자식당 부모 한 개만 허용하며 순환 금지"
    },
    "expected_model_path": {
      "description": "생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "description": "생략하면 새 Holon 등록",
      "type": "string"
    },
    "meaning": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "description": "Holon 의미를 설정하거나 수정한다. 생략하면 기존 값을 유지하고 null은 값을 지운다."
    },
    "name": {
      "description": "새 Rhino 그룹을 만들 때 필수. 기존 그룹을 등록할 때는 생략할 수 있으며 Rhino 그룹 이름을 사용한다.",
      "type": "string"
    },
    "object_ids": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "최상위 Rhino 객체만 지정 가능하며 객체당 Holon 한 개. 생략하면 rhino_group_id 또는 기존 Holon에 연결된 그룹의 구성원을 사용한다. 빈 배열은 child_holon_ids가 있는 부모에만 허용한다."
    },
    "rhino_group_id": {
      "description": "기존 Rhino 그룹을 새 Holon으로 등록하면서 이름을 생략할 때 이 GUID가 필요하다.",
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "expected_model_path": {
      "type": "string"
    },
    "holon": {
      "properties": {
        "availability": {
          "type": "string"
        },
        "holon_id": {
          "type": "string"
        },
        "live_verified": {
          "type": "boolean"
        },
        "object_count": {
          "type": "integer"
        },
        "rhino_group_id": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "holon_id": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 77. scene_14-change_holon_membership

**beyond · RhinoTerminal**

```txt
연결된 문서의 기존 Holon을 Scene 하나에 연결하거나 해제한다. 마지막 Scene 연결도 해제할 수 있으며 Holon 자체와 저장된 정보는 프로젝트에서 계속 조회할 수 있다. 부모 Holon을 통한 Scene 포함은 유지된다. 성공하면 Scene 상세 조회를 안내한다. 변경 여부가 불확실하거나 등록 정보가 다르고 Holon을 식별할 수 있으면 같은 쓰기를 반복하기 전에 동기화를 안내한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "생략 시 연결된 문서를 사용한다. 지정 시 그 문서 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "description": "scene_04-get tool의 direct_holons 또는 Holon 등록 응답에서 받은 ID.",
      "type": "string"
    },
    "operation": {
      "enum": [
        "add",
        "remove"
      ],
      "type": "string"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "scene_id",
    "holon_id",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "expected_model_path": {
      "description": "생략 시 연결된 문서를 사용한다. 지정 시 그 문서 경로와 일치해야 한다.",
      "type": "string"
    },
    "holon_id": {
      "description": "scene_04-get tool의 direct_holons 또는 Holon 등록 응답에서 받은 ID.",
      "type": "string"
    },
    "operation": {
      "enum": [
        "add",
        "remove"
      ],
      "type": "string"
    },
    "scene_id": {
      "type": "string"
    }
  },
  "required": [
    "scene_id",
    "holon_id",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "changed": {
      "type": "boolean"
    },
    "display_sync": {
      "properties": {
        "changed_groups": {
          "type": "integer"
        },
        "changed_objects": {
          "type": "integer"
        },
        "message": {
          "type": "string"
        },
        "status": {
          "enum": [
            "confirmed",
            "not_connected",
            "not_applied",
            "unconfirmed"
          ],
          "type": "string"
        }
      },
      "required": [
        "status"
      ],
      "type": "object"
    },
    "error_code": {
      "type": "string"
    },
    "expected_model_path": {
      "type": "string"
    },
    "holon_id": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "next_step_guide": {
      "anyOf": [
        {
          "properties": {
            "arguments": {
              "properties": {
                "connection_id": {
                  "type": "string"
                },
                "scene_id": {
                  "type": "string"
                }
              },
              "required": [
                "scene_id"
              ],
              "type": "object"
            },
            "reason": {
              "type": "string"
            },
            "tool": {
              "const": "scene_04-get",
              "type": "string"
            }
          },
          "required": [
            "tool",
            "arguments",
            "reason"
          ],
          "type": "object"
        },
        {
          "properties": {
            "arguments": {
              "properties": {
                "connection_id": {
                  "type": "string"
                },
                "holon_id": {
                  "type": "string"
                }
              },
              "required": [
                "holon_id"
              ],
              "type": "object"
            },
            "reason": {
              "type": "string"
            },
            "tool": {
              "const": "scene_11-sync_holon",
              "type": "string"
            }
          },
          "required": [
            "tool",
            "arguments",
            "reason"
          ],
          "type": "object"
        }
      ],
      "description": "beyond에서 기존 연결을 사용할 수 있으면 connection_id를 포함한다."
    },
    "operation": {
      "enum": [
        "add",
        "remove"
      ],
      "type": "string"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "requires_reconnect": {
      "description": "새 연결의 connection_id를 후속 호출에 사용해야 한다.",
      "type": "boolean"
    },
    "revision": {
      "description": "실제 변경 시 증가한 해당 Scene의 revision.",
      "type": "integer"
    },
    "scene_id": {
      "type": "string"
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 78. script_01-run_project_python

**beyond · RhinoTerminal**

```txt
선택한 작업 Plan의 버전 산출물 폴더(`plan_03-set_working`으로 지정)에서 Python을 실행한다. 상대 경로로 산출물을 쓰고 JSON 결과는 result에 할당한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "code": {
      "description": "동기식 Python. doc과 scriptcontext.doc은 연결 문서. 상대 경로는 산출물 폴더 기준.",
      "type": "string"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "timeout_seconds": {
      "description": "1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.",
      "maximum": 600,
      "minimum": 1,
      "type": "integer"
    }
  },
  "required": [
    "connection_id",
    "code"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "code": {
      "description": "동기식 Python. doc과 scriptcontext.doc은 연결 문서. 상대 경로는 산출물 폴더 기준.",
      "type": "string"
    },
    "timeout_seconds": {
      "description": "1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.",
      "maximum": 600,
      "minimum": 1,
      "type": "integer"
    }
  },
  "required": [
    "code"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "artifact_dir": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "completed": {
      "type": "boolean"
    },
    "completion_state": {
      "type": "string"
    },
    "connection_state": {
      "type": "string"
    },
    "diagnostics_truncated": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "pending": {
      "type": "boolean"
    },
    "request_id": {
      "type": "string"
    },
    "result": {},
    "result_bytes": {
      "type": "integer"
    },
    "result_display_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_file": {
      "type": "string"
    },
    "result_page": {
      "properties": {
        "available_fields": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "metadata_truncated": {
          "type": "boolean"
        },
        "pages": {
          "additionalProperties": {
            "properties": {
              "next_offset": {
                "anyOf": [
                  {
                    "type": "integer"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "returned": {
                "type": "integer"
              },
              "total": {
                "type": "integer"
              }
            },
            "type": "object"
          },
          "type": "object"
        },
        "type": {
          "type": "string"
        },
        "unit": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "result_sha256": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "stdout_preview": {
      "type": "string"
    },
    "timed_out": {
      "type": "boolean"
    },
    "truncated": {
      "type": "boolean"
    },
    "uncertain": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 79. script_02-run_rhino

**beyond · RhinoTerminal**

```txt
RhinoCode에서 직접 Rhino 명령(`language="command"`) 또는 내부 Python 3(`language="python"`, 기본값)·Python 2(`language="python2"`)·C# 문장 본문(`language="csharp"`/`"csharp-script"`)을 실행한다.

반복 작업(단면 스타일·레이어 상태·페이지 주석·클리핑 평면 등)은 직접 코드를 작성하기 전에 `context_01-get_policy` tool(`policy="script_preset"`)로 내장 프리셋을 먼저 확인하고 `script_path="preset:..."` + `preset_params`로 실행한다. 내장 프리셋 목록:
- `preset:clipping/create_clipping_plane.cs`
- `preset:drawing/add_page_annotations.cs`
- `preset:drawing/set_layer_section_style.cs`
- `preset:drawing/set_layer_state.cs`

RhinoCommon·`doc`/`result`/`result_json` 계약은 `context_01-get_policy` tool(`policy="rhinocode"`)을 참고한다. 관리 출력은 `plan_03-set_working`으로 선택한 현재 버전의 산출물 폴더에 기록한다. 실행 완료가 불확실하면 `script_03-get_execution` tool에 `request_id`를 전달해 실행 기록과 모델 상태를 확인한다. 연결이 `recovering`이면 `_Cancel`이나 원래 명령을 보내지 말고 기존 연결과 실행 ID로 결과를 조회한다. `ready` 상태에서 비모달 명령행 입력 대기만 확인된 경우 `language="command"`, `script="_Cancel"`을 한 번만 보낸다. 모달 창이 뜨면 중단하고 보고한다.

직접 명령에서 Worksession 단독 호출과 Current·Active·Open·Pause 옵션은 입력 대기나 문서 교체를 피하기 위해 실행 전에 거부한다. 현재 문서와 참조는 `context_04-get_project_info` tool의 `project` 옵션으로 조회한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "compact_output": {
      "description": "true이거나 stdout이 임계값을 넘으면 전체 출력을 result_file에 저장하고 stdout_preview와 truncated=true를 반환. 기본값 false",
      "type": "boolean"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "language": {
      "default": "python",
      "description": "기본값 \"python\" (Python 3)",
      "enum": [
        "python",
        "python2",
        "csharp",
        "csharp-script",
        "command"
      ],
      "type": "string"
    },
    "preset_params": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "`script_path`로 지정한 프리셋(`PRESET_PARAMS_JSON` 자리표시자 포함)에 주입할 입력 JSON 객체."
    },
    "script": {
      "description": "Python은 result에 JSON 호환 값, C# 문장 본문은 result_json에 JSON을 할당. doc은 연결 문서. 명령 매크로는 !·Pause·대화상자 없이 종료해야 한다. script와 script_path 중 하나만 비어 있지 않게 전달.",
      "type": "string"
    },
    "script_path": {
      "description": "프로젝트, 내장 프리셋(`preset:<분류>/<파일>`), 또는 임시 폴더 안의 스크립트 파일 경로(utf-8-sig 읽기, Windows는 cp949·mbcs fallback 지원). script와 동시에 지정할 수 없다.",
      "type": "string"
    },
    "timeout_seconds": {
      "description": "1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.",
      "maximum": 600,
      "minimum": 1,
      "type": "integer"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "compact_output": {
      "description": "true이거나 stdout이 임계값을 넘으면 전체 출력을 result_file에 저장하고 stdout_preview와 truncated=true를 반환. 기본값 false",
      "type": "boolean"
    },
    "language": {
      "default": "python",
      "description": "기본값 \"python\" (Python 3)",
      "enum": [
        "python",
        "python2",
        "csharp",
        "csharp-script",
        "command"
      ],
      "type": "string"
    },
    "preset_params": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "description": "`script_path`로 지정한 프리셋(`PRESET_PARAMS_JSON` 자리표시자 포함)에 주입할 입력 JSON 객체."
    },
    "script": {
      "description": "Python은 result에 JSON 호환 값, C# 문장 본문은 result_json에 JSON을 할당. doc은 연결 문서. 명령 매크로는 !·Pause·대화상자 없이 종료해야 한다. script와 script_path 중 하나만 비어 있지 않게 전달.",
      "type": "string"
    },
    "script_path": {
      "description": "프로젝트, 내장 프리셋(`preset:<분류>/<파일>`), 또는 임시 폴더 안의 스크립트 파일 경로(utf-8-sig 읽기, Windows는 cp949·mbcs fallback 지원). script와 동시에 지정할 수 없다.",
      "type": "string"
    },
    "timeout_seconds": {
      "description": "1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.",
      "maximum": 600,
      "minimum": 1,
      "type": "integer"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "completed": {
      "type": "boolean"
    },
    "completion_state": {
      "type": "string"
    },
    "connection_state": {
      "type": "string"
    },
    "diagnostics_truncated": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "pending": {
      "type": "boolean"
    },
    "request_id": {
      "type": "string"
    },
    "result": {},
    "result_bytes": {
      "type": "integer"
    },
    "result_display_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_file": {
      "type": "string"
    },
    "result_page": {
      "properties": {
        "available_fields": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "metadata_truncated": {
          "type": "boolean"
        },
        "pages": {
          "additionalProperties": {
            "properties": {
              "next_offset": {
                "anyOf": [
                  {
                    "type": "integer"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "returned": {
                "type": "integer"
              },
              "total": {
                "type": "integer"
              }
            },
            "type": "object"
          },
          "type": "object"
        },
        "type": {
          "type": "string"
        },
        "unit": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "result_sha256": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "stdout_preview": {
      "type": "string"
    },
    "timed_out": {
      "type": "boolean"
    },
    "truncated": {
      "type": "boolean"
    },
    "uncertain": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 80. script_03-get_execution

**beyond · RhinoTerminal**

```txt
실행 상태·결과·로그를 조회한다. 결과의 배열은 항목, 문자열은 문자, 로그는 바이트 단위로 페이지를 읽는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "include_diagnostics": {
      "description": "정상 완료에서도 CLI·Undo·호출 식별 근거를 diagnostics에 포함.",
      "type": "boolean"
    },
    "include_ids": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "include_result": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "include_stdout": {
      "description": "stdout·stderr와 CLI 로그 포함",
      "type": "boolean"
    },
    "limit": {
      "default": 100,
      "description": "결과 페이지당 1~1000. 로그에는 별도 크기 제한 적용 · 기본값 100",
      "maximum": 1000,
      "minimum": 1,
      "type": "integer"
    },
    "offset": {
      "default": 0,
      "description": "기본값 0",
      "minimum": 0,
      "type": "integer"
    },
    "request_id": {
      "description": "생략 시 현재 연결의 최근 실행. 시간 초과 후에는 반환된 ID를 지정.",
      "type": "string"
    },
    "result_fields": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 결과의 최상위 키 또는 객체 배열의 각 행에서 유지할 키"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "include_diagnostics": {
      "description": "정상 완료에서도 CLI·Undo·호출 식별 근거를 diagnostics에 포함.",
      "type": "boolean"
    },
    "include_ids": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "include_result": {
      "default": true,
      "description": "기본값 true",
      "type": "boolean"
    },
    "include_stdout": {
      "description": "stdout·stderr와 CLI 로그 포함",
      "type": "boolean"
    },
    "limit": {
      "default": 100,
      "description": "결과 페이지당 1~1000. 로그에는 별도 크기 제한 적용 · 기본값 100",
      "maximum": 1000,
      "minimum": 1,
      "type": "integer"
    },
    "offset": {
      "default": 0,
      "description": "기본값 0",
      "minimum": 0,
      "type": "integer"
    },
    "request_id": {
      "description": "생략 시 현재 연결의 최근 실행. 시간 초과 후에는 반환된 ID를 지정.",
      "type": "string"
    },
    "result_fields": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "description": "객체 결과의 최상위 키 또는 객체 배열의 각 행에서 유지할 키"
    }
  },
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "cleanup_errors": {
      "items": {},
      "type": "array"
    },
    "cli_stderr": {
      "type": "string"
    },
    "cli_stderr_page": {
      "properties": {
        "next_offset": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "retained_bytes": {
          "type": "integer"
        },
        "returned_bytes": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "cli_stdout": {
      "type": "string"
    },
    "cli_stdout_page": {
      "properties": {
        "next_offset": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "retained_bytes": {
          "type": "integer"
        },
        "returned_bytes": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "completed": {
      "type": "boolean"
    },
    "completion_state": {
      "type": "string"
    },
    "connection_state": {
      "type": "string"
    },
    "diagnostics": {
      "additionalProperties": true,
      "description": "상세 요청 또는 실패·미확정 실행의 근거. 요청한 로그가 잘리거나 읽히지 않은 경우와 연결 종료 후 조회한 실행의 Rhino 식별 정보도 포함한다.",
      "type": "object"
    },
    "diagnostics_truncated": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_state": {
      "type": "string"
    },
    "native_completed": {
      "type": "boolean"
    },
    "pending": {
      "type": "boolean"
    },
    "recovery_only": {
      "type": "boolean"
    },
    "request_id": {
      "type": "string"
    },
    "requires_reconnect": {
      "type": "boolean"
    },
    "result": {},
    "result_available": {
      "description": "include_result=false일 때 보관된 결과 유무.",
      "type": "boolean"
    },
    "result_bytes": {
      "type": "integer"
    },
    "result_display_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_error": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ]
    },
    "result_file": {
      "type": "string"
    },
    "result_page": {
      "properties": {
        "available_fields": {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        "metadata_truncated": {
          "type": "boolean"
        },
        "pages": {
          "additionalProperties": {
            "properties": {
              "next_offset": {
                "anyOf": [
                  {
                    "type": "integer"
                  },
                  {
                    "type": "null"
                  }
                ]
              },
              "returned": {
                "type": "integer"
              },
              "total": {
                "type": "integer"
              }
            },
            "type": "object"
          },
          "type": "object"
        },
        "type": {
          "type": "string"
        },
        "unit": {
          "type": "string"
        }
      },
      "type": "object"
    },
    "result_sha256": {
      "type": "string"
    },
    "status": {
      "type": "string"
    },
    "stderr": {
      "type": "string"
    },
    "stderr_page": {
      "properties": {
        "next_offset": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "retained_bytes": {
          "type": "integer"
        },
        "returned_bytes": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "stdout": {
      "type": "string"
    },
    "stdout_page": {
      "properties": {
        "next_offset": {
          "anyOf": [
            {
              "type": "integer"
            },
            {
              "type": "null"
            }
          ]
        },
        "retained_bytes": {
          "type": "integer"
        },
        "returned_bytes": {
          "type": "integer"
        }
      },
      "type": "object"
    },
    "stdout_preview": {
      "type": "string"
    },
    "timed_out": {
      "type": "boolean"
    },
    "truncated": {
      "type": "boolean"
    },
    "uncertain": {
      "type": "boolean"
    }
  },
  "type": "object"
}
```

</details>


### 81. script_04-save_document

**beyond · RhinoTerminal**

```txt
연결 문서 전체를 기존 .3dm 경로에 저장한다. 작업 결과 제출·보고 전이나 사용자가 영구 저장을 요청할 때 사용한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    }
  },
  "required": [
    "connection_id"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {},
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "modified": {
      "type": "boolean"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "saved": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "description": "저장이 미확정이면 null이다. 재호출 전 문서 상태를 확인한다."
    },
    "status": {
      "type": "string"
    }
  },
  "type": "object"
}
```

</details>


### 82. view_01-manipulate

**beyond · RhinoTerminal**

```txt
활성 원근 모델 뷰를 조작하거나 저장된 원근 Named View로 복원한다. `rotate`는 mode와 0이 아닌 yaw_deg/pitch_deg, `zoom`은 양수 factor, `set_camera`는 절대 camera_location/camera_target(선택 camera_up, lens_mm), `move`는 수평 기준 forward/right 및 Z축 up 상대 이동, `restore_named_view`는 named_view 이름 또는 GUID를 사용한다. 결과는 capture_03-current_view tool에 대상 없이 호출해 확인한다.

조작하는 것은 현재 뷰이며, 객체가 속한 ModelSpace 또는 Layout의 PageSpace는 바뀌지 않는다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "forward": false,
            "lens_mm": false,
            "named_view": false,
            "operation": {
              "const": "rotate",
              "type": "string"
            },
            "right": false,
            "up": false
          },
          "required": [
            "mode"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "forward": false,
            "lens_mm": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "zoom",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "factor"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "factor": false,
            "forward": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "set_camera",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "camera_location",
            "camera_target"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "lens_mm": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "move",
              "type": "string"
            },
            "pitch_deg": false,
            "yaw_deg": false
          }
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "forward": false,
            "lens_mm": false,
            "mode": false,
            "operation": {
              "const": "restore_named_view",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "named_view"
          ]
        }
      }
    ]
  },
  "properties": {
    "camera_location": {
      "description": "절대 카메라 위치 [x, y, z] (문서 단위).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "camera_target": {
      "description": "절대 카메라 타깃 [x, y, z] (문서 단위).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "camera_up": {
      "description": "선택적 카메라 상향 벡터 [x, y, z] (기본 [0, 0, 1]).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "expected_viewport_id": {
      "description": "주면 현재 활성 뷰포트 ID와 일치해야 한다.",
      "type": "string"
    },
    "factor": {
      "description": "0보다 큰 유한 배율. 2는 2배 확대, 0.5는 절반으로 축소.",
      "exclusiveMinimum": 0,
      "type": "number"
    },
    "forward": {
      "description": "시선 수평 투영 방향 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "lens_mm": {
      "description": "선택적 35mm 환산 렌즈 초점거리(mm, 양수).",
      "exclusiveMinimum": 0,
      "type": "number"
    },
    "mode": {
      "description": "look은 카메라 위치 고정. orbit은 타깃과 카메라 거리 고정.",
      "enum": [
        "look",
        "orbit"
      ],
      "type": "string"
    },
    "named_view": {
      "description": "복원할 원근 Named View의 이름 또는 GUID.",
      "type": "string"
    },
    "operation": {
      "enum": [
        "rotate",
        "zoom",
        "set_camera",
        "move",
        "restore_named_view"
      ],
      "type": "string"
    },
    "pitch_deg": {
      "description": "yaw_deg 적용 후 상대 상하 회전(도). 양수는 위, 기본 0.",
      "type": "number"
    },
    "right": {
      "description": "수평 우측 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "up": {
      "description": "수직(+Z) 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "yaw_deg": {
      "description": "상대 좌우 회전(도). 양수는 오른쪽, 기본 0. 두 각도 중 하나는 0이 아니어야 하며 수직 회전은 거부.",
      "type": "number"
    }
  },
  "required": [
    "connection_id",
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "not": {
    "allOf": [
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "forward": false,
            "lens_mm": false,
            "named_view": false,
            "operation": {
              "const": "rotate",
              "type": "string"
            },
            "right": false,
            "up": false
          },
          "required": [
            "mode"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "forward": false,
            "lens_mm": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "zoom",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "factor"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "factor": false,
            "forward": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "set_camera",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "camera_location",
            "camera_target"
          ]
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "lens_mm": false,
            "mode": false,
            "named_view": false,
            "operation": {
              "const": "move",
              "type": "string"
            },
            "pitch_deg": false,
            "yaw_deg": false
          }
        }
      },
      {
        "not": {
          "properties": {
            "camera_location": false,
            "camera_target": false,
            "camera_up": false,
            "factor": false,
            "forward": false,
            "lens_mm": false,
            "mode": false,
            "operation": {
              "const": "restore_named_view",
              "type": "string"
            },
            "pitch_deg": false,
            "right": false,
            "up": false,
            "yaw_deg": false
          },
          "required": [
            "named_view"
          ]
        }
      }
    ]
  },
  "properties": {
    "camera_location": {
      "description": "절대 카메라 위치 [x, y, z] (문서 단위).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "camera_target": {
      "description": "절대 카메라 타깃 [x, y, z] (문서 단위).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "camera_up": {
      "description": "선택적 카메라 상향 벡터 [x, y, z] (기본 [0, 0, 1]).",
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "expected_viewport_id": {
      "description": "주면 현재 활성 뷰포트 ID와 일치해야 한다.",
      "type": "string"
    },
    "factor": {
      "description": "0보다 큰 유한 배율. 2는 2배 확대, 0.5는 절반으로 축소.",
      "exclusiveMinimum": 0,
      "type": "number"
    },
    "forward": {
      "description": "시선 수평 투영 방향 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "lens_mm": {
      "description": "선택적 35mm 환산 렌즈 초점거리(mm, 양수).",
      "exclusiveMinimum": 0,
      "type": "number"
    },
    "mode": {
      "description": "look은 카메라 위치 고정. orbit은 타깃과 카메라 거리 고정.",
      "enum": [
        "look",
        "orbit"
      ],
      "type": "string"
    },
    "named_view": {
      "description": "복원할 원근 Named View의 이름 또는 GUID.",
      "type": "string"
    },
    "operation": {
      "enum": [
        "rotate",
        "zoom",
        "set_camera",
        "move",
        "restore_named_view"
      ],
      "type": "string"
    },
    "pitch_deg": {
      "description": "yaw_deg 적용 후 상대 상하 회전(도). 양수는 위, 기본 0.",
      "type": "number"
    },
    "right": {
      "description": "수평 우측 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "up": {
      "description": "수직(+Z) 이동 거리(문서 단위, 기본 0).",
      "type": "number"
    },
    "yaw_deg": {
      "description": "상대 좌우 회전(도). 양수는 오른쪽, 기본 0. 두 각도 중 하나는 0이 아니어야 하며 수직 회전은 거부.",
      "type": "number"
    }
  },
  "required": [
    "operation"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "aspect_ratio": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ]
    },
    "camera_location": {
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "camera_target": {
      "items": {
        "type": "number"
      },
      "maxItems": 3,
      "minItems": 3,
      "type": "array"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "viewport_id": {
      "type": "string"
    },
    "viewport_size": {
      "items": {
        "type": "integer"
      },
      "maxItems": 2,
      "minItems": 2,
      "type": "array"
    },
    "warnings": {
      "items": {
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>


### 83. view_02-save_named_view

**beyond · RhinoTerminal**

```txt
현재 또는 지정한 모델 뷰포트를 문서의 Named View로 저장·갱신하거나 기존 Named View를 삭제한다.
```

<details><summary>beyond 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "aspect_ratio": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "선택적 목표 화면비(width/height, 0.5~2.5). 패널로 뷰포트가 좁아진 상태에서도 정상 비율 Named View로 저장할 때 지정(예: A4 가로 1.414, 1.5, 1.778). delete=true일 때는 지정 불가.",
      "maximum": 2.5,
      "minimum": 0.5
    },
    "connection_id": {
      "maxLength": 32,
      "minLength": 32,
      "pattern": "^[0-9a-f]{32}$",
      "type": "string"
    },
    "delete": {
      "default": false,
      "description": "true이면 해당 이름의 Named View를 삭제한다. · 기본값 false",
      "type": "boolean"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "name": {
      "description": "저장·갱신 또는 삭제할 Named View 이름(1..120자).",
      "maxLength": 120,
      "minLength": 1,
      "type": "string"
    },
    "overwrite": {
      "default": true,
      "description": "true이면 같은 이름의 기존 Named View를 덮어쓴다. · 기본값 true",
      "type": "boolean"
    },
    "viewport_id": {
      "description": "저장할 모델 뷰포트 GUID. 생략 시 활성 모델 뷰포트를 사용하며 delete=true일 때는 지정 불가.",
      "type": "string"
    }
  },
  "required": [
    "connection_id",
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>RhinoTerminal 입력 스키마</summary>

```json
{
  "additionalProperties": false,
  "properties": {
    "aspect_ratio": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "description": "선택적 목표 화면비(width/height, 0.5~2.5). 패널로 뷰포트가 좁아진 상태에서도 정상 비율 Named View로 저장할 때 지정(예: A4 가로 1.414, 1.5, 1.778). delete=true일 때는 지정 불가.",
      "maximum": 2.5,
      "minimum": 0.5
    },
    "delete": {
      "default": false,
      "description": "true이면 해당 이름의 Named View를 삭제한다. · 기본값 false",
      "type": "boolean"
    },
    "expected_model_path": {
      "description": "주면 현재 문서의 모델 경로와 일치해야 한다.",
      "type": "string"
    },
    "name": {
      "description": "저장·갱신 또는 삭제할 Named View 이름(1..120자).",
      "maxLength": 120,
      "minLength": 1,
      "type": "string"
    },
    "overwrite": {
      "default": true,
      "description": "true이면 같은 이름의 기존 Named View를 덮어쓴다. · 기본값 true",
      "type": "boolean"
    },
    "viewport_id": {
      "description": "저장할 모델 뷰포트 GUID. 생략 시 활성 모델 뷰포트를 사용하며 delete=true일 때는 지정 불가.",
      "type": "string"
    }
  },
  "required": [
    "name"
  ],
  "type": "object"
}
```

</details>

<details><summary>beyond · RhinoTerminal 출력 스키마</summary>

```json
{
  "properties": {
    "action": {
      "enum": [
        "created",
        "updated",
        "deleted"
      ],
      "type": "string"
    },
    "aspect_ratio": {
      "type": "number"
    },
    "deleted": {
      "type": "boolean"
    },
    "error_code": {
      "type": "string"
    },
    "message": {
      "type": "string"
    },
    "mutation_applied": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ]
    },
    "name": {
      "type": "string"
    },
    "named_view_id": {
      "type": "string"
    },
    "overwritten": {
      "type": "boolean"
    },
    "requires_reconciliation": {
      "type": "boolean"
    },
    "source_viewport_size": {
      "items": {
        "type": "integer"
      },
      "maxItems": 2,
      "minItems": 2,
      "type": "array"
    },
    "status": {
      "enum": [
        "executed",
        "error"
      ],
      "type": "string"
    },
    "viewport_id": {
      "type": "string"
    },
    "viewport_size": {
      "items": {
        "type": "integer"
      },
      "maxItems": 2,
      "minItems": 2,
      "type": "array"
    }
  },
  "required": [
    "status"
  ],
  "type": "object"
}
```

</details>
