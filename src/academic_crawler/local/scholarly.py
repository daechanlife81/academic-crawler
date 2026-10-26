"""수집한 학술 메타데이터만으로 중복·출처·관계를 계산한다. 외부 요청은 하지 않는다."""

import re
from collections import defaultdict
from copy import deepcopy
from itertools import combinations
from urllib.parse import unquote, urlsplit


def normalize_doi(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.match(r"https?://", value, re.IGNORECASE):
        try:
            url = urlsplit(value)
            if url.hostname not in ("doi.org", "www.doi.org", "dx.doi.org") or url.username or url.password or url.port:
                return None
            value = url.path.lstrip("/")
        except ValueError:
            return None
    value = unquote(re.sub(r"^doi\s*:\s*", "", value, flags=re.IGNORECASE)).strip().lower()
    return value if re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f\x7f]+", value) else None


def normalize_openalex(value, kind: str = "W") -> str | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(rf"(?:https?://openalex\.org/)?({kind}\d+)", value.strip(), re.IGNORECASE)
    return f"https://openalex.org/{match[1].upper()}" if match else None


def _aliases(doc: dict) -> set[str]:
    doi = normalize_doi(doc.get("doi"))
    oid = normalize_openalex(doc.get("openalex_id"))
    if not oid and doc.get("source") == "openalex:work":
        oid = normalize_openalex(doc.get("id")) or normalize_openalex(doc.get("url"))
    return ({f"doi:{doi}"} if doi else set()) | ({oid} if oid else set())


def _records(doc: dict) -> list[dict]:
    refs = doc.get("provenance") or [{"dataset": doc.get("dataset", ""), "no": doc.get("no")}]
    return [{**deepcopy(doc), "dataset": ref.get("dataset", ""), "no": ref.get("no"),
             "source": doc.get("source", "")} for ref in refs]


def _year(doc: dict) -> str:
    value = doc.get("date")
    return value[:4] if isinstance(value, str) and re.match(r"^\d{4}(?:-|$)", value) else "unknown"


def _first(docs: list[dict], field: str):
    return next((d[field] for d in docs if d.get(field)), "")


def _known(doc: dict, field: str) -> bool:
    if field == "doi":
        return bool(normalize_doi(doc.get("doi")))
    if field == "abstract":
        return bool(str(doc.get("content") or "").strip() or str(doc.get("abstract_en") or "").strip())
    if field == "authors":
        return any(isinstance(a, str) and a.strip() for a in doc.get("authors", [])) or any(
            a.get("author", {}).get("display_name") or normalize_openalex(a.get("author", {}).get("id"), "A")
            for a in doc.get("authorships", []))
    return isinstance(doc.get("referenced_works"), list) or type(doc.get("cited_by_count")) is int


def _graph(nodes: dict, edges: dict, max_nodes: int, max_edges: int) -> dict:
    node_list = [nodes[k] for k in sorted(nodes)]
    # 큰 가중치부터 보여도 가중치 자체는 전체 로컬 논문에서 계산한다.
    edge_list = [{"source": a, "target": b, "weight": len(ids), "work_ids": sorted(ids)}
                 for (a, b), ids in sorted(edges.items(), key=lambda item: (-len(item[1]), item[0]))]
    visible = node_list[:max_nodes]
    allowed = {n["id"] for n in visible}
    shown = [e for e in edge_list if e["source"] in allowed and e["target"] in allowed][:max_edges]
    return {"nodes": visible, "edges": shown, "total_nodes": len(node_list), "total_edges": len(edge_list),
            "truncated": len(visible) < len(node_list) or len(shown) < len(edge_list)}


def analyze(docs: list[dict], *, max_nodes: int = 100, max_edges: int = 500) -> dict:
    if not isinstance(docs, list) or not all(isinstance(d, dict) for d in docs):
        raise ValueError("문서 목록이 필요합니다.")
    if type(max_nodes) is not int or not 1 <= max_nodes <= 1000 \
            or type(max_edges) is not int or not 1 <= max_edges <= 5000:
        raise ValueError("관계 표시 한도는 노드 1~1000개, 연결 1~5000개입니다.")
    parents = list(range(len(docs)))

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    aliases = {}
    for i, doc in enumerate(docs):
        for alias in sorted(_aliases(doc)):
            if alias in aliases:
                a, b = find(i), find(aliases[alias])
                parents[max(a, b)] = min(a, b)
            aliases[alias] = i
    groups = defaultdict(list)
    for i, doc in enumerate(docs):
        groups[find(i)].append((i, doc))

    works, work_by_row = [], {}
    for index, rows in enumerate(groups.values(), 1):
        originals = [d for _, d in rows]
        identities = set().union(*(_aliases(d) for d in originals))
        dois = sorted(a[4:] for a in identities if a.startswith("doi:"))
        oids = sorted(a for a in identities if a.startswith("https://openalex.org/"))
        counts = [d["cited_by_count"] for d in originals if type(d.get("cited_by_count")) is int]
        references = [d["referenced_works"] for d in originals if isinstance(d.get("referenced_works"), list)]
        work = {"id": f"work:{index}", "doi": dois[0] if dois else None, "dois": dois,
                "openalex_id": oids[0] if oids else None, "openalex_ids": oids,
                "title": _first(originals, "title"), "date": _first(originals, "date"), "year": next((_year(d) for d in originals if _year(d) != "unknown"), "unknown"),
                "language": _first(originals, "language") or "unknown", "journal": _first(originals, "journal"),
                "authors": sorted({a for d in originals for a in d.get("authors", [])}),
                "institutions": sorted({a for d in originals for a in d.get("institutions", [])}),
                "cited_by_count": max(counts) if counts else None,
                "referenced_works": sorted({ref for refs in references for ref in refs}) if references else None,
                "records": [record for d in originals for record in _records(d)], "row_count": len(rows)}
        works.append(work)
        for i, _ in rows:
            work_by_row[i] = work["id"]
    oid_to_work = {oid: w["id"] for w in works for oid in w["openalex_ids"]}
    citation_nodes = {w["id"]: {"id": w["id"], "label": w["title"] or w["id"], "work_ids": [w["id"]]} for w in works}
    citation_edges, unmatched = defaultdict(set), 0
    for work in works:
        for ref in {normalize_openalex(r) or r for r in work["referenced_works"] or []}:
            target = oid_to_work.get(normalize_openalex(ref))
            if target:
                citation_edges[work["id"], target].add(work["id"])
            else:
                unmatched += 1
    citation_graph = _graph(citation_nodes, citation_edges, max_nodes, max_edges)
    citation_graph["unmatched_references"] = unmatched
    citation_graph["total_edges_scope"] = "all_nodes"

    relationship_graphs = {}
    for name, kind in (("coauthors", "A"), ("institutions", "I")):
        nodes, edges, participants_by_work = {}, defaultdict(set), {}
        for work in works:
            participants = {}
            for rec in work["records"]:
                for entry in rec.get("authorships", []):
                    entities = [entry.get("author", {})] if kind == "A" else entry.get("institutions", [])
                    for entity in entities:
                        identity = normalize_openalex(entity.get("id"), kind)
                        if identity:
                            participants.setdefault(identity, entity.get("display_name") or identity)
            for identity, label in sorted(participants.items()):
                node = nodes.setdefault(identity, {"id": identity, "label": label, "work_ids": []})
                node["work_ids"].append(work["id"])
            participants_by_work[work["id"]] = set(participants)
        visible_ids = set(sorted(nodes)[:max_nodes])
        for work_id, participants in participants_by_work.items():
            for pair in combinations(sorted(participants & visible_ids), 2):
                edges[pair].add(work_id)
        relationship_graphs[name] = _graph(nodes, edges, max_nodes, max_edges)
        relationship_graphs[name]["total_edges_scope"] = "selected_nodes"

    comparison = {}
    for dimension in ("sources", "years", "languages"):
        buckets = defaultdict(list)
        for i, doc in enumerate(docs):
            source = doc.get("source") if doc.get("source") in ("kci:article", "openalex:work") else "other"
            group = _year(doc) if dimension == "years" else (doc.get("language") or "unknown")
            buckets[(source,) if dimension == "sources" else (source, group)].append((i, doc))
        result = []
        for key, rows in sorted(buckets.items()):
            entry = {"source": key[0], "rows": len(rows), "works": len({work_by_row[i] for i, _ in rows}),
                     **{f"with_{field if field != 'citations' else 'citation_metadata'}": sum(_known(d, field) for _, d in rows)
                        for field in ("doi", "abstract", "authors", "citations")}}
            if dimension != "sources":
                entry["year" if dimension == "years" else "language"] = key[1]
            result.append(entry)
        comparison[dimension] = result
    coverage = {field: sum(any(_known(d, field) for _, d in rows) for rows in groups.values())
                for field in ("doi", "abstract", "authors", "citations")}
    doi_rows = sum(_known(d, "doi") for d in docs)
    return {"works": works,
            "duplicates": [{"work_id": w["id"], "doi": w["doi"], "openalex_ids": w["openalex_ids"],
                            "row_count": w["row_count"], "records": w["records"]} for w in works if w["row_count"] > 1],
            "summary": {"input_rows": len(docs), "unique_works": len(works), "duplicate_rows": len(docs) - len(works),
                        "doi_rows": doi_rows, "doi_works": coverage["doi"], "doi_coverage": doi_rows / len(docs) if docs else 0},
            "comparison": comparison, "graphs": {"citations": citation_graph, **relationship_graphs}, "coverage": coverage,
            "limitations": ["DOI 또는 OpenAlex 논문 ID가 같은 행만 연결하며 원문 행을 삭제하지 않습니다.",
                            "인용 관계는 수집된 논문 사이만 표시합니다. 미수집 참고문헌은 별도 집계합니다.",
                            "공저자·기관 관계는 안정적인 OpenAlex ID가 있는 메타데이터만 사용합니다.",
                            "공저자·기관 연결은 표시 노드 범위 안에서만 계산하며 생략한 노드의 연결은 열거하지 않습니다.",
                            "KCI와 OpenAlex는 출처 범위 비교이며 국내·해외 논문 구분이 아닙니다.",
                            "없는 메타데이터는 알 수 없음입니다. 인용 횟수가 없다고 0회로 해석하지 않습니다.",
                            "동일 논문의 출처별 메타데이터가 다르면 관계는 합집합, 인용 횟수는 관측 최댓값을 사용합니다."]}
