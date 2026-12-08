from types import SimpleNamespace

from backend.retrieval_agent import retrieval


def _res(text, page, dist, fname="ABC_Report.pdf", doc="d1"):
    return SimpleNamespace(
        text=text, score=dist,
        metadata={"original_filename": fname, "page_number": page, "document_id": doc},
    )


class FakeStore:
    def __init__(self, results):
        self.results = results

    def search(self, query, top_k=5, document_id=None):
        return self.results


def _patch(monkeypatch, results):
    monkeypatch.setattr(retrieval, "_get_vector_store", lambda cfg: FakeStore(results))


# ---------- basic behaviour ----------

def test_citation_format():
    assert retrieval.format_citation("ABC_Report.pdf", 12) == "Source: ABC_Report.pdf, Page 12"


def test_citation_when_page_missing():
    assert "page unknown" in retrieval.format_citation("ABC_Report.pdf", None)


def test_results_have_citation_and_sorted(monkeypatch):
    _patch(monkeypatch, [_res("b", 5, 0.9), _res("a", 12, 0.2)])
    out = retrieval.retrieve("revenue")
    assert out[0]["citation"] == "Source: ABC_Report.pdf, Page 12"
    assert out[0]["distance"] <= out[1]["distance"]


def test_max_distance_filters(monkeypatch):
    _patch(monkeypatch, [_res("a", 1, 0.2), _res("b", 2, 1.5)])
    assert len(retrieval.retrieve("x", max_distance=1.0)) == 1


def test_duplicates_removed(monkeypatch):
    _patch(monkeypatch, [_res("same", 3, 0.1), _res("same", 3, 0.2)])
    assert len(retrieval.retrieve("x")) == 1


def test_empty_query_returns_empty(monkeypatch):
    _patch(monkeypatch, [_res("a", 1, 0.1)])
    assert retrieval.retrieve("   ") == []


# ---------- helpers for filtering / retrieve_many tests ----------

class RecordingStore:
    """Fake store that filters by document_id like the real one and records calls."""

    def __init__(self, results):
        self.results = results
        self.calls = []

    def search(self, query, top_k=5, document_id=None):
        self.calls.append({"query": query, "top_k": top_k, "document_id": document_id})
        if document_id is None:
            return list(self.results)
        return [r for r in self.results if r.metadata["document_id"] == document_id]


def _patch_recording(monkeypatch, results):
    store = RecordingStore(results)
    monkeypatch.setattr(retrieval, "_get_vector_store", lambda cfg: store)
    return store


TWO_DOCS = [
    _res("revenue text", 3, 0.30, fname="A.pdf", doc="d1"),
    _res("debt text", 6, 0.10, fname="B.pdf", doc="d2"),
]


# ---------- document filtering ----------

def test_filter_single_document(monkeypatch):
    store = _patch_recording(monkeypatch, TWO_DOCS)
    out = retrieval.retrieve("x", document_ids=["d1"])
    assert [r["document_id"] for r in out] == ["d1"]
    assert store.calls == [{"query": "x", "top_k": 5, "document_id": "d1"}]


def test_filter_multiple_documents_merged_and_sorted(monkeypatch):
    store = _patch_recording(monkeypatch, TWO_DOCS)
    out = retrieval.retrieve("x", document_ids=["d1", "d2"])
    assert len(store.calls) == 2                      # one search per document
    assert {r["document_id"] for r in out} == {"d1", "d2"}
    assert out[0]["document_id"] == "d2"              # smaller distance first


def test_no_filter_searches_all_documents(monkeypatch):
    store = _patch_recording(monkeypatch, TWO_DOCS)
    out = retrieval.retrieve("x")
    assert store.calls[0]["document_id"] is None
    assert len(out) == 2


def test_empty_document_ids_list_means_all(monkeypatch):
    store = _patch_recording(monkeypatch, TWO_DOCS)
    retrieval.retrieve("x", document_ids=[])
    assert len(store.calls) == 1 and store.calls[0]["document_id"] is None


def test_unknown_document_returns_empty(monkeypatch):
    _patch_recording(monkeypatch, TWO_DOCS)
    assert retrieval.retrieve("x", document_ids=["nope"]) == []


# ---------- retrieve_many ----------

def test_retrieve_many_returns_result_per_query(monkeypatch):
    _patch_recording(monkeypatch, TWO_DOCS)
    out = retrieval.retrieve_many(["revenue", "debt"])
    assert list(out.keys()) == ["revenue", "debt"]
    assert all(len(v) == 2 and v[0]["citation"].startswith("Source:") for v in out.values())


def test_retrieve_many_passes_options_through(monkeypatch):
    store = _patch_recording(monkeypatch, TWO_DOCS)
    retrieval.retrieve_many(["revenue", "debt"], top_k=3, document_ids=["d1"])
    assert len(store.calls) == 2
    assert all(c["top_k"] == 3 and c["document_id"] == "d1" for c in store.calls)


def test_retrieve_many_applies_max_distance(monkeypatch):
    _patch_recording(monkeypatch, [_res("a", 1, 0.2), _res("b", 2, 1.5)])
    out = retrieval.retrieve_many(["q1", "q2"], max_distance=1.0)
    assert all(len(v) == 1 for v in out.values())


def test_retrieve_many_empty_list(monkeypatch):
    _patch_recording(monkeypatch, TWO_DOCS)
    assert retrieval.retrieve_many([]) == {}


def test_retrieve_many_blank_query_gives_empty_list(monkeypatch):
    _patch_recording(monkeypatch, TWO_DOCS)
    out = retrieval.retrieve_many(["   ", "revenue"])
    assert out["   "] == []
    assert len(out["revenue"]) == 2