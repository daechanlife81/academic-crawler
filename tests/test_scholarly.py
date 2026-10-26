from copy import deepcopy

import pytest

from academic_crawler.local import openalex, scholarly
from academic_crawler.local.metadata import extra_fields
from academic_crawler.local.refine import refine
from academic_crawler.web.store import Store


@pytest.mark.parametrize("value", ["10.1234/AbC", " doi:10.1234/ABC ", "https://doi.org/10.1234%2FAbC",
                                  "http://dx.doi.org/10.1234/ABC", "HTTPS://DOI.ORG/10.1234/ABC?download=1"])
def test_doi_aliases_normalize(value):
    assert scholarly.normalize_doi(value) == "10.1234/abc"


@pytest.mark.parametrize("value", [None, 123, "https://example.org/10.1234/a", "10.1/x", "not-a-doi",
    "https://doi.org.evil/10.1234/a", "https://x@doi.org/10.1234/a", "10.1234/space here", "10.1234/a\x00"])
def test_invalid_dois_do_not_create_identity(value):
    assert scholarly.normalize_doi(value) is None


def row(number, **fields):
    return {"no": number, "title": "같은 제목", "source": "openalex:work", "content": "초록", "date": "2025-01-01",
            "provenance": [{"dataset": "original", "no": number}], **fields}


def author(number, name="동명이인", institutions=()):
    return {"author": {"id": f"https://openalex.org/A{number}" if number else "", "display_name": name},
            "institutions": [{"id": f"https://openalex.org/I{i}", "display_name": f"대학{i}", "country_code": "KR"}
                             for i in institutions]}


def test_transitive_doi_openalex_aliases_merge_without_title_or_name_matching():
    docs = [row(1, doi="10.1234/ONE", source="kci:article"),
            row(2, doi="https://doi.org/10.1234/one", openalex_id="https://openalex.org/W1"),
            row(3, doi="10.1234/two", openalex_id="W1"),
            row(4, doi="10.1234/two", source="kci:article"), row(5), row(6)]
    before = deepcopy(docs)
    result = scholarly.analyze(docs)
    assert docs == before
    assert result["summary"] == {"input_rows": 6, "unique_works": 3, "duplicate_rows": 3,
                                  "doi_rows": 4, "doi_works": 1, "doi_coverage": 4 / 6}
    duplicate = result["duplicates"][0]
    assert duplicate["row_count"] == 4 and [r["no"] for r in duplicate["records"]] == [1, 2, 3, 4]
    assert result["works"][0]["dois"] == ["10.1234/one", "10.1234/two"]
    assert all(r["dataset"] == "original" for r in result["works"][0]["records"])
    sources = {r["source"]: r for r in result["comparison"]["sources"]}
    assert sources["kci:article"]["works"] == 1 and sources["openalex:work"]["works"] == 3


def test_citation_direction_uses_only_collected_works_and_counts_unmatched():
    docs = [row(1, openalex_id="W1", referenced_works=["https://openalex.org/W2", "https://openalex.org/W2", "W999"]),
            row(2, openalex_id="W2", cited_by_count=0, referenced_works=[]),
            row(3, doi="10.1234/target", openalex_id="W2", referenced_works=[]), row(4, content="", date="")]
    result = scholarly.analyze(docs)
    graph = result["graphs"]["citations"]
    assert graph["edges"] == [{"source": "work:1", "target": "work:2", "weight": 1, "work_ids": ["work:1"]}]
    assert graph["unmatched_references"] == 1
    assert result["works"][1]["cited_by_count"] == 0 and result["works"][1]["referenced_works"] == []
    assert result["works"][2]["cited_by_count"] is None and result["works"][2]["referenced_works"] is None
    assert result["coverage"]["citations"] == 2
    assert result["comparison"]["years"][-1]["year"] == "unknown"


def test_coauthor_and_institution_counts_use_ids_and_unique_works():
    authorships = [author(1, institutions=(1, 2)), author(2, institutions=(2,)), author(0, "이름만 있음")]
    docs = [row(1, openalex_id="W1", authorships=authorships),
            row(2, openalex_id="W1", authorships=authorships),
            row(3, openalex_id="W2", authorships=[author(1), author(2)]),
            row(4, authorships=[author(3), author(0, "동명이인")])]
    result = scholarly.analyze(docs)
    coauthors = result["graphs"]["coauthors"]
    assert len(coauthors["nodes"]) == 3  # 이름이 같아도 ID가 다른 사람은 별개
    assert coauthors["edges"] == [{"source": "https://openalex.org/A1", "target": "https://openalex.org/A2",
                                   "weight": 2, "work_ids": ["work:1", "work:2"]}]
    assert result["graphs"]["institutions"]["edges"] == [
        {"source": "https://openalex.org/I1", "target": "https://openalex.org/I2", "weight": 1, "work_ids": ["work:1"]}]


def test_caps_are_deterministic_and_keep_full_local_weights_and_totals():
    docs = [row(i, openalex_id=f"W{i}", authorships=[author(n) for n in range(1, 5)]) for i in range(1, 4)]
    result = scholarly.analyze(docs, max_nodes=2, max_edges=1)
    graph = result["graphs"]["coauthors"]
    assert (len(graph["nodes"]), len(graph["edges"]), graph["total_nodes"], graph["total_edges"]) == (2, 1, 4, 1)
    assert graph["total_edges_scope"] == "selected_nodes"
    assert graph["truncated"] and graph["edges"][0]["weight"] == 3
    assert result == scholarly.analyze(docs, max_nodes=2, max_edges=1)


def test_relationship_computation_enumerates_only_selected_nodes(monkeypatch):
    original = scholarly.combinations
    sizes = []

    def bounded(values, count):
        sizes.append(len(values))
        assert len(values) <= 3
        return original(values, count)

    monkeypatch.setattr(scholarly, "combinations", bounded)
    result = scholarly.analyze([row(1, authorships=[author(i) for i in range(1, 1001)])], max_nodes=3)
    assert sizes and result["graphs"]["coauthors"]["total_nodes"] == 1000
    assert result["graphs"]["coauthors"]["total_edges"] == 3


def test_empty_author_objects_are_unknown_and_reference_aliases_count_once():
    result = scholarly.analyze([row(1, authorships=[author(0, "")], authors=[""],
                                    referenced_works=["W999", "https://openalex.org/W999"])])
    assert result["coverage"]["authors"] == 0
    assert result["graphs"]["citations"]["unmatched_references"] == 1


def test_source_year_language_comparison_does_not_imply_geography():
    result = scholarly.analyze([row(1, source="kci:article", doi="10.1234/a", authors=["김"]),
        row(2, openalex_id="W2", language="ko", cited_by_count=0),
        row(3, source="upload", content="", date="", language="en", referenced_works=[]), row(4, content="")])
    sources = {r["source"]: r for r in result["comparison"]["sources"]}
    assert sources["openalex:work"]["rows"] == 2 and sources["other"]["rows"] == 1
    assert sources["kci:article"]["with_doi"] == sources["kci:article"]["with_authors"] == 1
    assert sources["openalex:work"]["with_citation_metadata"] == 1
    assert {r["language"] for r in result["comparison"]["languages"]} == {"ko", "en", "unknown"}
    assert result["coverage"] == {"doi": 1, "abstract": 2, "authors": 1, "citations": 2}


def test_metadata_survives_store_refine_and_repeated_merge(tmp_path):
    doc = openalex.parse({"id": "https://openalex.org/W1", "title": "연구 문서", "publication_date": "2025-01-01",
        "doi": "10.1234/X", "authorships": [author(1, institutions=(1,))], "referenced_works": [],
        "cited_by_count": 0, "authors_count": 1, "language": "ko", "type": "article", "is_retracted": False,
        "open_access": {"is_oa": True}})
    store = Store(tmp_path)
    first = store.create("one", "academic", [doc])["id"]
    raw = store.docs(first, with_provenance=True)
    refined = refine(raw, morph=False)
    second = store.create("two", "merge", refined)["id"]
    third = store.create("three", "merge", store.docs(second, with_provenance=True))["id"]
    final = store.docs(third)[0]
    assert extra_fields(final) == {**extra_fields(doc), "provenance": [{"dataset": first, "no": 1}]}
    assert scholarly.analyze([final])["works"][0]["records"][0]["dataset"] == first


@pytest.mark.parametrize("bad", [{"cited_by_count": True}, {"authors_count": -1}, {"is_oa": "false"},
    {"is_retracted": 0}, {"referenced_works": [1]}, {"authorships": [{"author": {}, "institutions": []}]},
    {"authorships": [{"author": {"id": "A1", "display_name": "김"}, "institutions": [{"id": "I1"}]}]}])
def test_metadata_rejects_invalid_new_shapes(bad):
    with pytest.raises(ValueError):
        extra_fields(bad)


def test_empty_analysis_is_valid_and_caps_are_validated():
    assert scholarly.analyze([])["summary"]["input_rows"] == 0
    for options in ({"max_nodes": True}, {"max_edges": 0}, {"max_nodes": 1001}, {"max_edges": 5001}):
        with pytest.raises(ValueError):
            scholarly.analyze([], **options)
