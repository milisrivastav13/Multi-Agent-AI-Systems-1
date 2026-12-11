from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Optional

@dataclass
class SubQuestion:
    text: str
    index: int = 0

@dataclass
class RetrievedChunk:
    text: str
    document_id: str = ""
    score: Optional[float] = None
    page_number: Optional[int] = None
    raw_metadata: dict = field(default_factory=dict)

@dataclass
class SubQuestionResult:
    sub_question: SubQuestion
    chunks: List[RetrievedChunk] = field(default_factory=list)
    answer: Optional[str] = None

@dataclass
class ResearchResult:
    original_query: str
    sub_questions: List[SubQuestion] = field(default_factory=list)
    sub_results: List[SubQuestionResult] = field(default_factory=list)
    final_answer: Optional[str] = None
    document_id: Optional[str] = None
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        import dataclasses
        def _s(o):
            if dataclasses.is_dataclass(o):
                return {k: _s(v) for k, v in dataclasses.asdict(o).items()}
            if isinstance(o, list):
                return [_s(i) for i in o]
            return o
        return _s(self)
