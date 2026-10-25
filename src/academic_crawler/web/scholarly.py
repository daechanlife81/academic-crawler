"""저장된 학술 자료의 관계·출처 비교. 외부 조회나 원문 변경은 하지 않는다."""

import io
import json
from datetime import UTC, datetime
from typing import Annotated, Literal

import pandas as pd
from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .research_store import digest

router = APIRouter()
DatasetID = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]


class AcademicAnalysis(BaseModel):
    dataset_ids: list[DatasetID] = Field(min_length=1, max_length=5)


def analyze_datasets(dataset_ids: list[str]):
    from ..local.scholarly import analyze
    from .app import store

    if len(set(dataset_ids)) != len(dataset_ids):
        raise ValueError("중복된 데이터셋이 있습니다.")
    st = store()
    datasets, docs = [], []
    for ds in dataset_ids:
        meta = st.get(ds)
        datasets.append({k: meta[k] for k in ("id", "name", "origin", "created", "count", "info")})
        docs.extend(st.docs(ds, with_provenance=True))
    return {**analyze(docs), "datasets": datasets, "input_hash": digest({"datasets": datasets, "documents": docs}),
            "analyzed_at": datetime.now(UTC).isoformat(),
            "methodology": {"scope": "선택한 수집 원문만 사용. 외부 인용·원문을 추가 수집하지 않음",
                            "identity": "정규화 DOI 또는 OpenAlex ID; 제목·이름만으로 병합하지 않음",
                            "comparison": "수집 출처 비교. OpenAlex에는 한국 논문도 포함; 국가 간 비교가 아님",
                            "missing": "미제공 메타데이터는 알 수 없음. 인용수 0과 구별",
                            "xlsx": "긴 셀은 표에서 줄임. snapshot 시트의 각 json 값에서 json: 접두사를 제거하고 part 순으로 합치면 전체 결과 복원 가능"}}


@router.post("/api/academic/analyze")
def academic_analysis(req: AcademicAnalysis):
    return analyze_datasets(req.dataset_ids)


def export_analysis(data: dict, fmt: str):
    raw = json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False)
    if fmt == "json":
        return raw.encode(), "application/json"
    if fmt != "xlsx":
        raise ValueError("형식은 json 또는 xlsx여야 합니다.")

    def frame(rows):
        df = pd.DataFrame(rows)
        for col in df.columns:
            def cell(value):
                if isinstance(value, (list, dict)):
                    value = json.dumps(value, ensure_ascii=False)
                if isinstance(value, str):
                    value = value[:32000]
                    if value.lstrip().startswith(("=", "+", "-", "@")):
                        value = "'" + value
                return value
            df[col] = df[col].map(cell)
        return df

    tables = {"summary": [data["summary"]], "coverage": [data["coverage"]], "datasets": data["datasets"],
              "works": [{k: v for k, v in w.items() if k != "records"} for w in data["works"]],
              "records": [r for w in data["works"] for r in w["records"]],
              "duplicates": data["duplicates"], **data["comparison"],
              "methodology": [{"item": k, "value": v} for k, v in data["methodology"].items()],
              "limitations": [{"value": v} for v in data["limitations"]],
              "snapshot": [{"part": i // 30000 + 1, "json": "json:" + raw[i:i + 30000]} for i in range(0, len(raw), 30000)]}
    for name, graph in data["graphs"].items():
        tables[name + "_nodes"] = graph["nodes"]
        tables[name + "_edges"] = graph["edges"]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for name, rows in tables.items():
            frame(rows).to_excel(writer, sheet_name=name, index=False)
    return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/api/academic/export")
def academic_export(dataset_ids: Annotated[list[DatasetID], Query(min_length=1, max_length=5)],
                    fmt: Literal["json", "xlsx"] = "json"):
    body, media = export_analysis(analyze_datasets(dataset_ids), fmt)
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="academic.{fmt}"'})
