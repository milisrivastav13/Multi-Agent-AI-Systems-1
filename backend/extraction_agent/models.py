
"""
Data structures for the Financial Extraction Agent.

Plain dataclasses with docstrings and no processing logic.
None means "not found".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field


@dataclass
class FinancialMetric:
    """One extracted financial value with its source provenance."""

    value: Optional[float] = None
    unit: Optional[str] = None
    fiscal_period: Optional[str] = None
    page_number: Optional[int] = None
    raw_text: Optional[str] = None
    citation: dict = field(default_factory=dict)
    statement_basis: str = "unknown"


@dataclass
class FinancialRatios:
    """Financial ratios. Values remain None when inputs are unavailable."""

    profit_margin: Optional[float] = None
    current_ratio: Optional[float] = None
    debt_to_equity: Optional[float] = None


@dataclass
class RevenueTrend:
    """Revenue trend across fiscal periods."""

    periods: List[str] = field(default_factory=list)
    values: List[float] = field(default_factory=list)
    direction: Optional[str] = None
    percentage_change: Optional[float] = None


@dataclass
class ExtractionResult:
    """Structured result returned by extract_financials()."""

    document_id: str = ""
    company_name: Optional[str] = None

    revenue: List[FinancialMetric] = field(default_factory=list)
    expenses: List[FinancialMetric] = field(default_factory=list)
    net_profit: List[FinancialMetric] = field(default_factory=list)

    total_assets: List[FinancialMetric] = field(default_factory=list)
    current_assets: List[FinancialMetric] = field(default_factory=list)
    liabilities: List[FinancialMetric] = field(default_factory=list)
    current_liabilities: List[FinancialMetric] = field(default_factory=list)
    shareholders_equity: List[FinancialMetric] = field(default_factory=list)
    total_debt: List[FinancialMetric] = field(default_factory=list)

    operating_income: List[FinancialMetric] = field(default_factory=list)
    depreciation_amortization: List[FinancialMetric] = field(default_factory=list)
    ebitda: List[FinancialMetric] = field(default_factory=list)

    ratios: FinancialRatios = field(default_factory=FinancialRatios)
    revenue_trend: Optional[RevenueTrend] = None
    extraction_errors: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Serialize dataclasses and preserve metric citation provenance."""
        result = asdict(self)

        metric_fields = (
            "revenue",
            "expenses",
            "net_profit",
            "total_assets",
            "current_assets",
            "liabilities",
            "current_liabilities",
            "shareholders_equity",
            "total_debt",
            "operating_income",
            "depreciation_amortization",
            "ebitda",
        )

        for field_name in metric_fields:
            for metric in result.get(field_name, []):
                citation = metric.get("citation") or {}

                if (
                    not citation.get("page_number")
                    and metric.get("page_number")
                ):
                    citation["page_number"] = metric["page_number"]

                if (
                    not citation.get("text")
                    and metric.get("raw_text")
                ):
                    citation["text"] = metric["raw_text"].strip()

                metric["citation"] = citation

        return result


class CitationSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_number: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=700)
    # Derived metrics such as EBITDA proxy retain the source components
    # separately while keeping the primary citation backward-compatible.
    components: list[dict[str, Any]] | None = None


class FinancialMetricSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: float | None = None
    unit: str | None = None
    fiscal_period: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    raw_text: str | None = None
    citation: CitationSchema | None = None
    statement_basis: str = "unknown"


class FinancialRatiosSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profit_margin: float | None = None
    current_ratio: float | None = None
    debt_to_equity: float | None = None


class RevenueTrendSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    periods: list[str]
    values: list[float]
    direction: str | None = None
    percentage_change: float | None = None


class FinancialExtractionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    company_name: str | None = None

    revenue: list[FinancialMetricSchema] = Field(default_factory=list)
    expenses: list[FinancialMetricSchema] = Field(default_factory=list)
    net_profit: list[FinancialMetricSchema] = Field(default_factory=list)

    total_assets: list[FinancialMetricSchema] = Field(default_factory=list)
    current_assets: list[FinancialMetricSchema] = Field(default_factory=list)
    liabilities: list[FinancialMetricSchema] = Field(default_factory=list)
    current_liabilities: list[FinancialMetricSchema] = Field(default_factory=list)
    shareholders_equity: list[FinancialMetricSchema] = Field(default_factory=list)
    total_debt: list[FinancialMetricSchema] = Field(default_factory=list)

    operating_income: list[FinancialMetricSchema] = Field(default_factory=list)
    depreciation_amortization: list[FinancialMetricSchema] = Field(default_factory=list)
    ebitda: list[FinancialMetricSchema] = Field(default_factory=list)

    ratios: FinancialRatiosSchema = Field(default_factory=FinancialRatiosSchema)
    revenue_trend: RevenueTrendSchema | None = None
    extraction_errors: list[str] = Field(default_factory=list)
