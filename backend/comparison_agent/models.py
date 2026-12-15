
"""Data models for the Financial Comparison Agent."""

from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class ComparisonRequest:
    """Documents selected for financial comparison."""

    document_ids: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComparisonValue:
    """A financial metric extracted from one document."""

    document_id: str
    company_name: str
    fiscal_period: Optional[str]
    value: Optional[float]
    unit: Optional[str] = None
    currency: Optional[str] = None
    normalized_value: Optional[float] = None
    normalized_unit: Optional[str] = None
    statement_basis: Optional[str] = None
    page_number: Optional[int] = None
    citation: Optional[dict[str, Any]] = None
    raw_text: Optional[str] = None
    details: Optional[dict[str, Any]] = None
    available: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComparisonDifference:
    """Difference between two documents for one fiscal period."""

    document_id_a: str
    document_id_b: str
    company_a: str
    company_b: str
    fiscal_period: str
    absolute_difference: Optional[float] = None
    percentage_difference: Optional[float] = None
    comparison_unit: Optional[str] = None
    comparison_basis: str = (
        "Absolute difference = Company A - Company B; percentage difference "
        "is relative to Company B."
    )
    warning: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MetricComparison:
    """Comparison of one financial metric across documents."""

    metric_name: str
    values: list[ComparisonValue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    differences: list[ComparisonDifference] = field(default_factory=list)
    unavailable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "values": [value.to_dict() for value in self.values],
            "warnings": list(self.warnings),
            "differences": [difference.to_dict() for difference in self.differences],
            "unavailable": self.unavailable,
        }


@dataclass
class ComparisonResult:
    """Complete financial comparison output."""

    document_ids: list[str]
    companies: list[str]
    comparisons: list[MetricComparison] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_ids": list(self.document_ids),
            "companies": list(self.companies),
            "comparisons": [comparison.to_dict() for comparison in self.comparisons],
            "warnings": list(self.warnings),
        }
