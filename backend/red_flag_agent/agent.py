
"""
Rule-based Red Flag Agent for financial documents.

Scans extracted document text for auditor concerns, debt increases,
margin declines, and unusual financial patterns.
"""

import asyncio
import logging
import re
from typing import Dict, List, Optional

from backend.document_agent.extractors import extract_text
from backend.database.db import (
    save_red_flag_analysis,
)

logger = logging.getLogger(__name__)

# These patterns identify explicit risk statements, not generic mentions.
RULES = [
    {
        "category": "auditor_qualification",
        "severity": "high",
        "title": "Qualified audit opinion",
        "pattern": r"\bqualified opinion\b|\bexcept for\b.{0,100}\bopinion\b",
        "explanation": "The auditor's wording may indicate a qualification in the audit opinion.",
        "recommendation": "Review the auditor's report and the specific basis for the qualification.",
    },
    {
        "category": "auditor_qualification",
        "severity": "critical",
        "title": "Adverse audit opinion",
        "pattern": r"\badverse opinion\b",
        "explanation": "An adverse opinion indicates that the financial statements may be materially misstated.",
        "recommendation": "Review the auditor's stated reasons and the affected financial statements.",
    },
    {
        "category": "auditor_qualification",
        "severity": "high",
        "title": "Disclaimer of opinion",
        "pattern": r"\bdisclaimer of opinion\b",
        "explanation": "The auditor may be unable to obtain sufficient appropriate audit evidence.",
        "recommendation": "Review the scope limitations and auditor's explanation.",
    },
    {
        "category": "audit_control",
        "severity": "high",
        "title": "Material weakness in internal controls",
        "pattern": r"\bmaterial weakness(?:es)?\b",
        "explanation": "The document refers to a material weakness in internal control.",
        "recommendation": "Review the affected controls and management's remediation plan.",
    },
    {
        "category": "going_concern",
        "severity": "critical",
        "title": "Going concern warning",
        "pattern": (
            r"\bsubstantial doubt about.{0,100}going concern\b|"
            r"\bgoing concern uncertainty\b|"
            r"\bmaterial uncertainty related to going concern\b|"
            r"\bmaterial uncertainty\b.{0,120}\bgoing concern\b|"
            r"\bmay cast significant doubt\b.{0,100}\bgoing concern\b"
        ),
        "explanation": "The wording indicates substantial uncertainty about the entity's ability to continue as a going concern.",
        "recommendation": "Review liquidity, cash-flow forecasts, debt maturities, and the auditor's disclosures.",
    },
    {
        "category": "financial_anomaly",
        "severity": "high",
        "title": "Financial restatement mentioned",
        "pattern": (
            r"\b(?:financial statements?|accounting records?|financial results?)"
            r"\s+(?:were|was|have been|has been|are)\s+restated\b|"
            r"\brestatement of\s+(?:the\s+)?"
            r"(?:financial statements?|accounting records?|financial results?)\b|"
            r"\brestated\s+(?:the\s+)?(?:financial statements?|financial results?)\b"
        ),
        "explanation": "The document refers to a financial restatement, which may indicate previously reported information was revised.",
        "recommendation": "Compare restated figures with previously reported figures and review the reason for the change.",
    },
    {
        "category": "financial_anomaly",
        "severity": "high",
        "title": "Debt covenant breach mentioned",
        "pattern": r"\b(covenant violation|breach of.{0,40}covenant|default under.{0,40}credit agreement)\b",
        "explanation": "The document refers to a possible debt covenant breach or credit agreement default.",
        "recommendation": "Review the relevant debt agreement, waiver status, and repayment obligations.",
    },
    {
        "category": "financial_anomaly",
        "severity": "medium",
        "title": "Significant impairment mentioned",
        "pattern": (
            r"\b(?:recognized|recognised|recorded|charged|incurred)\s+"
            r"(?:a|an|the)?\s*(?:material|significant)?\s*"
            r"impairment\s+(?:loss|charge)\b|"
            r"\bimpairment\s+(?:loss|charge)\b"
            r"(?:\s+of\s+[^.;]{1,70})?\s+"
            r"(?:was|were|has been|have been|is|are)?\s*"
            r"(?:recognized|recognised|recorded|charged|incurred)\b"
        ),
        "explanation": "The document explicitly describes a recognized or recorded impairment loss or charge.",
        "recommendation": "Review the affected asset, impairment assumptions, and financial impact.",
    },

    {
        "category": "regulatory_breach",
        "severity": "critical",
        "title": "Regulatory capital or liquidity requirement breach",
        "pattern": (
            r"\b(?:has |had |have )?breached?\b.{0,180}"
            r"\b(?:regulatory requirements?|minimum requirements?|capital ratios?|"
            r"common equity tier|cet1|tier 1 capital|statutory liquidity ratio|"
            r"liquidity coverage ratio|slr|lcr)\b|"
            r"\b(?:capital|cet1|tier 1|slr|lcr)\b.{0,100}"
            r"\b(?:below the minimum|below minimum|breach(?:ed)?|non-compliant)\b"
        ),
        "explanation": "The disclosure explicitly reports a breach of regulatory capital or liquidity requirements.",
        "recommendation": "Review the regulator's minimum threshold, reported ratio, breach period, remediation and any supervisory action.",
    },
    {
        "category": "liquidity_risk",
        "severity": "high",
        "title": "Liquidity or short-term funding stress",
        "pattern": r"\b(?:liquidity (?:crisis|stress|shortfall|pressure)|short[- ]term liquidity (?:risk|pressure)|unable to meet (?:its )?(?:short[- ]term )?obligations|difficulty meeting (?:its )?obligations|cash shortage)\b",
        "explanation": "The disclosure explicitly indicates pressure on available liquidity or the ability to meet obligations.",
        "recommendation": "Review current assets and liabilities, committed credit facilities, cash forecasts and near-term maturities.",
    },
    {
        "category": "cash_flow_risk",
        "severity": "high",
        "title": "Negative operating cash flow or cash-flow pressure",
        "pattern": r"\b(?:negative (?:net )?cash flow from operating activities|net cash used in operating activities|operating cash flow (?:was )?negative|cash flow (?:shortfall|deficit|constraints)|insufficient operating cash flow)\b",
        "explanation": "The wording indicates negative operating cash generation or an explicit cash-flow shortfall.",
        "recommendation": "Review operating cash conversion, working-capital movements and the sustainability of cash generation.",
    },
    {
        "category": "debt_risk",
        "severity": "high",
        "title": "Debt repayment or interest-servicing pressure",
        "pattern": r"\b(?:unable to repay (?:its )?(?:debt|borrowings|loans)|difficulty (?:in )?(?:servicing|repaying) (?:its )?(?:debt|borrowings|loans)|default(?:ed|ing)? on (?:its )?(?:debt|loan|borrowings)|interest payment default|overdue debt repayments|breach of debt covenants?)\b",
        "explanation": "The disclosure describes a debt repayment, servicing or default concern.",
        "recommendation": "Review debt maturity schedules, covenant compliance, interest coverage and refinancing arrangements.",
    },
    {
        "category": "profitability_risk",
        "severity": "medium",
        "title": "Sustained losses or profitability pressure",
        "pattern": r"\b(?:incurred (?:a )?(?:net )?loss(?:es)? for (?:the )?(?:year|period)|reported (?:a )?(?:net )?loss(?:es)? for (?:the )?(?:year|period)|operating loss increased|losses have continued|profitability (?:deteriorated|declined|came under pressure))\b",
        "explanation": "The passage explicitly reports losses or deteriorating profitability rather than merely discussing profit metrics.",
        "recommendation": "Review the drivers of losses, cost structure, margins and management's recovery assumptions.",
    },
]

TREND_RULES = [
    {
        "category": "rising_debt",
        "severity": "high",
        "title": "Rising debt indicated",
        "metric_pattern": r"\b(debt|borrowings|loans payable|financial liabilities)\b",
        "trend_pattern": r"\b(increased|increase|rising|rose|higher|grew|growth)\b",
        "explanation": "The same passage mentions debt or borrowings together with an increase.",
        "recommendation": "Compare debt balances across reporting periods and review interest and repayment obligations.",
    },
    {
        "category": "falling_margins",
        "severity": "medium",
        "title": "Falling margin indicated",
        "metric_pattern": r"\b(gross margin|operating margin|profit margin|net margin)\b",
        "trend_pattern": r"\b(decreased|decrease|declined|decline|fell|lower|reduced|reduction)\b",
        "explanation": "The same passage mentions a profit margin together with a decline.",
        "recommendation": "Compare the margin across reporting periods and investigate revenue, cost, and expense changes.",
    },
]



def _evidence_quality(text: str) -> int:
    """Prefer complete, substantive evidence over headings and table-of-contents fragments."""
    value = re.sub(r"\s+", " ", text or "").strip().lower()
    score = min(len(value), 500) // 35
    for term in (
        "basis for qualified opinion", "except for the effect", "draw attention to",
        "breached the regulatory requirements", "material uncertainty related to going concern",
        "incurred a loss", "unable to meet", "negative cash flow", "identified a material weakness",
    ):
        if term in value:
            score += 8
    if re.search(r"\bcontents\b|\bcorporate overview\b.{0,30}\bstatutory reports\b", value):
        score -= 20
    return score


def _add_finding(
    findings: List[Dict],
    seen: set,
    category: str,
    severity: str,
    title: str,
    explanation: str,
    recommendation: str,
    evidence: str,
    page_number,
):
    """Add one finding per rule and source page, keeping the strongest evidence excerpt."""
    evidence = re.sub(r"\s+", " ", evidence or "").strip()[:700]
    key = (category, title, page_number)
    if key in seen:
        for old in findings:
            if (old.get("category"), old.get("title"), old.get("page_number")) == key:
                if _evidence_quality(evidence) > _evidence_quality(old.get("evidence", "")):
                    old["evidence"] = evidence
                return
        return

    seen.add(key)
    findings.append({
        "category": category,
        "severity": severity,
        "title": title,
        "explanation": explanation,
        "evidence": evidence,
        "page_number": page_number,
        "recommended_follow_up": recommendation,
    })


def _is_contents_or_index_page(page_text: str) -> bool:
    """Skip genuine contents pages, never pages containing substantive audit evidence.

    PDF extraction can place the tail of a contents page before the auditor report
    on the same physical page. A simple 'contents' keyword check therefore drops
    real audit opinions and going-concern disclosures. Strong report/risk evidence
    takes precedence over contents-page heuristics.
    """
    text = re.sub(r"\s+", " ", page_text or "").strip().lower()
    if not text:
        return False

    substantive_markers = (
        "independent auditor's report", "independent auditor’s report",
        "qualified opinion", "basis for qualified opinion", "adverse opinion",
        "material uncertainty related to going concern",
        "breached the regulatory requirements", "breach of the regulatory requirements",
        "minimum common equity tier", "cet1 ratio", "tier 1 capital ratio",
        "breached minimum statutory liquidity ratio", "liquidity coverage ratio requirements",
        "we draw attention to note", "in our opinion",
    )
    if any(marker in text for marker in substantive_markers):
        return False

    opening = text[:1800]
    if "contents" not in opening and "table of contents" not in opening:
        return False
    headings = (
        "corporate overview", "statutory reports", "financial statements",
        "management discussion", "directors' report", "directors report",
        "corporate governance", "business responsibility", "risk management",
        "standalone financials", "consolidated financials", "our strategy",
    )
    heading_hits = sum(1 for heading in headings if heading in opening)
    page_refs = len(re.findall(r"\b\d{1,3}\b", opening))
    return heading_hits >= 3 and page_refs >= 5


def _evidence_for_match(text: str, start: int, end: int, radius: int = 260) -> str:
    """Return the complete sentence/clause around a rule match, not an arbitrary page prefix."""
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    window = text[left:right]
    match_start = start - left
    match_end = end - left
    boundaries = list(re.finditer(r"[.!?;](?:\s+|$)", window))
    sentence_left = 0
    sentence_right = len(window)
    for boundary in boundaries:
        if boundary.end() <= match_start:
            sentence_left = boundary.end()
        elif boundary.start() >= match_end:
            sentence_right = boundary.start() + 1
            break
    excerpt = window[sentence_left:sentence_right].strip(" ,:-")
    if len(excerpt) < 55:
        excerpt = window.strip()
    return excerpt[:700]



def _is_non_adverse_mention(category: str, line: str) -> bool:
    """Filter negated, hypothetical, procedural, policy and ambiguous mentions."""
    text = re.sub(r"\s+", " ", line or "").strip().lower()

    # Going-concern boilerplate: auditor procedures are not company warnings.
    if category == "going_concern":
        auditor_boilerplate = (
            re.search(
                r"\b(?:our objectives|auditor['’]s? responsibilities|"
                r"responsibilities of the auditor|auditor['’]s? responsibility)\b",
                text,
            )
            and re.search(
                r"\b(?:conclude on the appropriateness|"
                r"evaluate the appropriateness|"
                r"whether a material uncertainty exists|"
                r"going concern basis of accounting)\b",
                text,
            )
        )
        if auditor_boilerplate:
            return True

        # KAM transition repeats the name of the prior section; it is not
        # another going-concern finding.
        kam_transition = re.search(
            r"\bin addition to the matter described in\b.{0,220}"
            r"\bmaterial uncertainty related to going concern\b.{0,260}"
            r"\bkey audit matters\b",
            text,
        )
        if kam_transition:
            return True


    # Going-concern wording must represent an actual company-specific
    # uncertainty, not the auditor's standard responsibilities or KAM transition.
    if category == "going_concern":
        # Standard auditor responsibility language describes procedures and
        # does not itself establish that the company has a going-concern issue.
        auditor_boilerplate = (
            re.search(
                r"\b(?:our objectives|auditor['’]s? responsibilities|"
                r"responsibilities of the auditor|auditor['’]s? responsibility)\b",
                text,
            )
            and re.search(
                r"\b(?:conclude on the appropriateness|"
                r"evaluate the appropriateness|"
                r"whether a material uncertainty exists|"
                r"going concern basis of accounting)\b",
                text,
            )
        )
        if auditor_boilerplate:
            return True

        # This is a transition from the going-concern section into KAMs,
        # not a second going-concern warning.
        kam_transition = re.search(
            r"\bin addition to the matter described in\b.{0,220}"
            r"\bmaterial uncertainty related to going concern\b.{0,260}"
            r"\bkey audit matters\b",
            text,
        )
        if kam_transition:
            return True

    if not text:
        return True

    if category == "audit_control":
        weakness = r"\bmaterial weakness(?:es)?\b"
        # Negative assurance may be separated from the risk phrase by PDF
        # line wrapping or coordinated wording ("no significant deficiency
        # or material weakness"). Search a wider local sentence window.
        if re.search(
            r"\b(?:no|without|absence of|none of|not identified|"
            r"did not identify|has not identified|have not identified|"
            r"does not have|do not have|there are no|there is no|"
            r"not aware of|not noted|not observed)\b"
            r".{0,420}" + weakness, text,
        ):
            return True
        if re.search(
            weakness + r".{0,180}\b(?:was not identified|were not identified|"
            r"has not been identified|have not been identified|does not exist|"
            r"were not noted|was not noted)\b", text,
        ):
            return True
        # Risk-assessment/audit-procedure language is not a finding.
        if re.search(
            r"\b(?:assess(?:ing|ed|ment)?|evaluat(?:e|ing|ed|ion)|"
            r"test(?:ing|ed)?|exam(?:ine|ining|ined)|consider(?:ing|ed)?)\b"
            r".{0,260}\b(?:risk|possibility|potential|likelihood)\b"
            r".{0,180}" + weakness, text,
        ) or re.search(
            r"\b(?:risk|possibility|potential|likelihood)\b"
            r".{0,180}" + weakness, text,
        ):
            return True

    # Filter routine expected-credit-loss allowances independently of the
    # impairment keyword; ECL disclosures may not contain that word.
    if category == "financial_anomaly" and re.search(
        r"\b(?:allowance|provision|loss allowance)\b.{0,150}"
        r"\b(?:lifetime\s+)?expected\s+credit\s+loss\b"
        r"|\b(?:lifetime\s+)?expected\s+credit\s+loss\b.{0,150}"
        r"\b(?:allowance|provision|customer balances|trade receivables)\b",
        text,
    ):
        return True

    if category == "financial_anomaly" and "impairment" in text:
        # Expected-credit-loss (ECL) allowances on receivables are routine
        # financial-instrument credit-risk disclosures, not asset-impairment
        # events by themselves. Do not raise an asset-impairment flag from
        # generic ECL roll-forward rows or their "recognized/(reversed)" labels.
        if re.search(
            r"\bexpected\s+credit\s+loss(?:es)?\b|\becl\s+model\b|"
            r"\bcredit\s+loss\s+allowance\b|"
            r"\ballowance\s+for\s+(?:lifetime\s+)?expected\s+credit\s+loss\b",
            text,
        ):
            return True

        # Accounting-policy mechanics do not prove that a current-period loss
        # was booked (e.g. "recognized as an impairment loss or gain...").
        if re.search(
            r"\b(?:recognized|recognised) as an impairment loss or gain\b|"
            r"\b(?:accounting policy|measurement policy|expected credit loss model|"
            r"statement of profit and loss|consolidated statement of profit and loss|"
            r"impairment indicators|impairment testing|impairment assessment|"
            r"impairment policy|test(?:ing)? for impairment)\b", text,
        ):
            return True

        # Ambiguous table labels such as "Impairment loss recognized / (reversed)".
        if re.search(
            r"\bimpairment\s+(?:loss|charge)\b.{0,100}"
            r"\b(?:recognized|recognised|recorded)\b.{0,60}"
            r"(?:/|\()\s*\(?\s*reversed\b|"
            r"\b(?:recognized|recognised|recorded)\b.{0,60}"
            r"/\s*\(?\s*reversed\b", text,
        ):
            return True

        # Explicitly negated, reversed, or counterfactual mentions.
        if re.search(
            r"\b(?:no|without|nil)\b.{0,100}\bimpairment(?:\s+(?:loss|charge))?\b|"
            r"\bimpairment\s+(?:loss|charge)\b.{0,80}"
            r"\b(?:reversed|reversal|written back|written-back)\b|"
            r"\b(?:reversal|write[- ]back)\b.{0,80}\bimpairment\b|"
            r"\b(?:had|would have|could have|if)\b.{0,100}"
            r"\bimpairment\s+(?:loss|charge)\b", text,
        ):
            return True

        if re.search(
            r"\b(?:could|may|might|would|potentially|possibly|expected to|"
            r"in the future|future)\b.{0,150}\bimpairment\b|"
            r"\bimpairment\b.{0,150}\b(?:could|may|might|would|"
            r"potential|possible|in the future|future)\b", text,
        ):
            return True

        # General accounting policy: "recognizes any impairment loss on assets".
        if re.search(
            r"\b(?:recognizes|recognises|recognize|recognise|recognized|recognised)\b"
            r".{0,100}\bany impairment\s+(?:loss|charge)\b|"
            r"\bany impairment\s+(?:loss|charge)\b.{0,140}"
            r"\b(?:is|are|will be|would be)\s+(?:recognized|recognised|recorded)\b",
            text,
        ):
            return True

        # Require a positive booking statement, not a bare phrase or row label.
        has_positive_booking = re.search(
            r"\b(?:recognized|recognised|recorded|charged|incurred)\s+"
            r"(?:a|an|the)?\s*(?:material|significant)?\s*"
            r"impairment\s+(?:loss|charge)\b|"
            r"\bimpairment\s+(?:loss|charge)\b"
            r"(?:\s+of\s+[^.;]{1,70})?\s+"
            r"(?:was|were|has been|have been|is|are)?\s*"
            r"(?:recognized|recognised|recorded|charged|incurred)\b",
            text,
        )
        if not has_positive_booking:
            return True

    if category == "financial_anomaly" and "restat" in text:
        historical_context = re.search(
            r"\b(?:policy|adopted effective|would have been payable|"
            r"tax treatment|tax policy|effective date|historical explanation)\b",
            text,
        )
        explicit_restatement = re.search(
            r"\b(?:financial statements?|accounting records?|financial results?)"
            r"\s+(?:were|was|have been|has been|are)\s+restated\b|"
            r"\brestatement of\s+(?:the\s+)?"
            r"(?:financial statements?|accounting records?|financial results?)\b",
            text,
        )
        if historical_context and not explicit_restatement:
            return True

    if category == "liquidity_risk":
        # Regulatory descriptions of a hypothetical stress scenario and
        # reassuring disclosures are not evidence that the entity is under stress.
        if re.search(
            r"\b(?:limited|very limited|low) exposure to liquidity risk\b|"
            r"\b(?:adequate|sufficient|ample) (?:and timely )?liquidity\b|"
            r"\bwell diversified\b.{0,180}\b(?:liquid assets|liquidity|hqlas?)\b|"
            r"\b(?:should provide|provides|provide)\b.{0,100}\badequate\b.{0,60}\bliquidity\b|"
            r"\bguidelines? (?:aims? to ensure|require)\b.{0,220}\bliquidity\b|"
            r"\bunder a (?:significantly )?severe liquidity stress scenario\b|"
            r"\bliquidity needs under (?:a |the )?(?:stress|stressed) scenario\b",
            text,
        ):
            return True

    if category in ("liquidity_risk", "cash_flow_risk", "debt_risk", "profitability_risk"):
        adverse_terms = (
            r"liquidity|cash flow|cash shortage|obligations|debt|borrowings|"
            r"loans|default|loss(?:es)?|profitability"
        )
        if re.search(
            r"\b(?:no|not|never|without|none|neither|did not|does not|do not|"
            r"has not|have not|had not|there is no|there are no)\b"
            r".{0,110}\b(?:" + adverse_terms + r")\b", text,
        ) or re.search(
            r"\b(?:liquidity|cash flow|cash shortage|obligations|debt|borrowings|"
            r"loans|default|loss(?:es)?|profitability)\b"
            r".{0,55}\b(?:was not|were not|is not|are not|has not been|have not been)\b"
            r".{0,35}\b(?:negative|under pressure|in default|in deficit)\b", text,
        ):
            return True
        if re.search(
            r"\b(?:may|might|could|would|potentially|possibly|expected to)\b"
            r".{0,100}\b(?:liquidity crisis|cash shortage|default|unable to repay|"
            r"difficulty servicing|losses have continued)\b", text,
        ):
            return True

    if category in ("rising_debt", "falling_margins"):
        if re.search(
            r"\b(?:did not|does not|do not|has not|have not|had not|no longer)\b"
            r".{0,90}\b(?:increase|increased|rise|rising|rose|grow|grew|"
            r"decline|declined|decrease|decreased|fall|fell|reduce|reduced)\b",
            text,
        ):
            return True
        if re.search(
            r"\bno (?:significant )?(?:increase|rise|growth|decline|decrease|fall|reduction)\b|"
            r"\b(?:remained|remains|stayed)\s+(?:stable|unchanged|flat)\b|"
            r"\bnot\s+(?:increased|rising|risen|grown|declined|decreased|fallen|reduced)\b",
            text,
        ):
            return True
        if category == "rising_debt" and re.search(
            r"\b(?:debt[- ]free|free of debt|without debt|no debt|zero debt|"
            r"nil debt|debt was nil)\b", text,
        ):
            return True

    return False


def _trend_is_supported(rule: Dict, evidence: str) -> bool:
    """Require a directional change explicitly tied to the financial metric."""
    text = re.sub(r"\s+", " ", evidence or "").lower()
    category = rule["category"]
    clauses = re.split(r"(?<=[.!?;])\s+", text)

    for clause in clauses:
        if not re.search(rule["metric_pattern"], clause):
            continue

        if category == "rising_debt":
            if re.search(
                r"\b(?:debt[- ]free|free of debt|without debt|no debt|zero debt|nil debt)\b",
                clause,
            ):
                continue
            direct_change = re.search(
                r"\b(?:debt|borrowings|loans payable|financial liabilities)\b"
                r"(?:\s+\w+){0,4}\s+"
                r"(?:increased|increase|increasing|rose|rising|grew|higher)\b|"
                r"\b(?:increase|increased|increasing|rise|rising|growth)\s+in\s+"
                r"(?:total\s+)?(?:debt|borrowings|loans payable|financial liabilities)\b",
                clause,
            )
        else:
            direct_change = re.search(
                r"\b(?:gross margin|operating margin|profit margin|net margin)\b"
                r"(?:\s+\w+){0,4}\s+"
                r"(?:decreased|decrease|declined|decline|fell|lower|reduced|dropped)\b|"
                r"\b(?:decline|declined|decrease|decreased|reduction|reduced|drop|dropped)"
                r"\s+in\s+(?:the\s+)?"
                r"(?:gross margin|operating margin|profit margin|net margin)\b",
                clause,
            )

        if not direct_change:
            continue
        if re.search(
            r"\b(?:could|may|might|would|potentially|possibly|expected to)\b"
            r".{0,70}\b(?:increase|increased|rise|rising|decline|declined|"
            r"decrease|decreased|fall|fell|drop|dropped)\b", clause,
        ):
            continue
        return True
    return False


def _find_supported_trend_clause(rule: Dict, page_text: str) -> Optional[str]:
    """Return the specific clause proving a metric movement, if one exists."""
    text = re.sub(r"\s+", " ", page_text or "").strip()
    clauses = re.split(r"(?<=[.!?;])\s+", text)
    for clause in clauses:
        if _trend_is_supported(rule, clause) and not _is_non_adverse_mention(rule["category"], clause):
            return clause[:700]
    return None


def analyze_pages(pages: List, financial_data: Optional[Dict] = None) -> List[Dict]:
    """Analyze extracted pages and return deduplicated, evidence-backed findings."""
    findings = []
    seen = set()

    for page in pages:
        page_text = getattr(page, "text", "") or ""
        page_number = getattr(page, "page_number", None)
        normalized_page = re.sub(r"\s+", " ", page_text).strip()
        if not normalized_page or _is_contents_or_index_page(normalized_page):
            continue

        for rule in RULES:
            for match in re.finditer(rule["pattern"], normalized_page, re.IGNORECASE):
                left = max(0, match.start() - 320)
                right = min(len(normalized_page), match.end() + 320)
                context = normalized_page[left:right]
                if _is_non_adverse_mention(rule["category"], context):
                    continue
                evidence = _evidence_for_match(normalized_page, match.start(), match.end())
                # If a heading is matched, retain enough surrounding context to
                # capture the auditor's basis/reason rather than the heading alone.
                if len(evidence) < 90 or _evidence_quality(evidence) < 2:
                    evidence = context[:700]
                _add_finding(
                    findings, seen,
                    rule["category"], rule["severity"], rule["title"],
                    rule["explanation"], rule["recommendation"],
                    evidence, page_number,
                )

        for rule in TREND_RULES:
            clause = _find_supported_trend_clause(rule, normalized_page)
            if clause:
                _add_finding(
                    findings, seen,
                    rule["category"], rule["severity"], rule["title"],
                    rule["explanation"], rule["recommendation"],
                    clause, page_number,
                )

    # Quantitative checks only use period-aligned extracted values.
    if financial_data:
        revenue = financial_data.get("revenue", [])
        revenue_by_period = {
            item.get("fiscal_period"): item.get("value")
            for item in revenue
            if item.get("fiscal_period") and item.get("value") is not None
        }
        periods = sorted(revenue_by_period)
        if len(periods) >= 2:
            previous, latest = periods[-2], periods[-1]
            old_value = revenue_by_period[previous]
            new_value = revenue_by_period[latest]
            if old_value and old_value > 0:
                change = (new_value - old_value) / old_value * 100
                if change <= -10:
                    _add_finding(
                        findings, seen,
                        category="revenue_decline", severity="high",
                        title="Significant year-over-year revenue decline",
                        explanation="Extracted revenue decreased by at least 10% between reported periods.",
                        evidence=f"Revenue changed from {old_value} ({previous}) to {new_value} ({latest}), {change:.2f}%.",
                        page_number=None,
                        recommendation="Review segment performance, customer demand, pricing and management commentary.",
                    )

        profits = {
            item.get("fiscal_period"): item.get("value")
            for item in financial_data.get("net_profit", [])
            if item.get("fiscal_period") and item.get("value") is not None
        }
        common_periods = sorted(set(revenue_by_period) & set(profits))
        if len(common_periods) >= 2:
            old_period, new_period = common_periods[-2], common_periods[-1]
            old_revenue, new_revenue = revenue_by_period[old_period], revenue_by_period[new_period]
            if old_revenue and new_revenue:
                old_margin = profits[old_period] / old_revenue
                new_margin = profits[new_period] / new_revenue
                if old_margin - new_margin >= 0.05:
                    _add_finding(
                        findings, seen,
                        category="falling_margins", severity="medium",
                        title="Profit margin deteriorated",
                        explanation="Extracted net profit margin declined by at least five percentage points.",
                        evidence=f"Net margin changed from {old_margin:.2%} ({old_period}) to {new_margin:.2%} ({new_period}).",
                        page_number=None,
                        recommendation="Review operating costs, pricing, exceptional items and management commentary.",
                    )

    return findings


_FILTER_REASON_PATTERNS = [
    (r"\b(?:guidelines? aims? to ensure|under a (?:significantly )?severe liquidity stress scenario|liquidity needs under (?:a |the )?stress scenario)\b", "Regulatory or hypothetical liquidity stress-testing description; the passage does not say the company is currently experiencing liquidity stress."),
    (r"\b(?:limited|very limited|low) exposure to liquidity risk\b|\b(?:adequate|sufficient|ample) (?:and timely )?liquidity\b|\bwell diversified\b.{0,180}\b(?:liquid assets|liquidity|hqlas?)\b", "Reassuring liquidity disclosure: the passage describes adequate liquidity or limited exposure, not an adverse liquidity condition."),
    (r"\b(?:no|without|absence of|none of|not identified|did not identify|has not identified|have not identified|does not have|do not have|there are no|there is no|not aware of|not noted|not observed)\b", "Negative assurance: the surrounding text says the adverse condition was not identified or does not exist."),
    (r"\b(?:assessing|assessed|assessment|evaluating|evaluated|testing|tested|examining|examined)\b", "Audit procedure or risk-assessment wording; this describes testing for a possible issue, not a confirmed finding."),
    (r"\b(?:expected credit loss|ecl model|credit loss allowance|lifetime expected credit loss)\b", "Routine expected-credit-loss allowance disclosure; this is not, by itself, an asset-impairment event."),
    (r"\b(?:accounting policy|measurement policy|recognized as an impairment loss or gain|recognised as an impairment loss or gain)\b", "Accounting-policy or measurement description, not evidence of a current adverse event."),
    (r"\b(?:may|might|could|potentially|possibly|would)\b", "Hypothetical or uncertain wording without confirmation that the risk occurred."),
    (r"\b(?:no significant increase|no increase|remained stable|remains stable|unchanged|not increased|not declined)\b", "The passage indicates no adverse movement or a stable position."),
]


def _filter_reason(category: str, evidence: str) -> str:
    text = re.sub(r"\s+", " ", evidence or "").strip().lower()
    for pattern, reason in _FILTER_REASON_PATTERNS:
        if re.search(pattern, text):
            return reason
    if category == "audit_control":
        return "The mention is procedural or qualified context rather than a confirmed material weakness."
    if category == "financial_anomaly":
        return "The surrounding context does not establish a current adverse financial event."
    return "The surrounding context does not support treating this mention as a confirmed adverse signal."


def analyze_pages_detailed(pages: List, financial_data: Optional[Dict] = None):
    """Return separate evidence-backed detections and explainable filtered mentions."""
    findings = analyze_pages(pages, financial_data=financial_data)
    filtered_by_key = {}
    for page in pages:
        page_text = re.sub(r"\s+", " ", getattr(page, "text", "") or "").strip()
        page_number = getattr(page, "page_number", None)
        if not page_text or _is_contents_or_index_page(page_text):
            continue
        for rule in RULES:
            for match in re.finditer(rule["pattern"], page_text, re.IGNORECASE):
                left = max(0, match.start() - 320)
                right = min(len(page_text), match.end() + 320)
                context = page_text[left:right]
                if not _is_non_adverse_mention(rule["category"], context):
                    continue
                evidence = _evidence_for_match(page_text, match.start(), match.end())
                if len(evidence) < 90:
                    evidence = context[:700]
                key = (rule["category"], rule["title"], page_number)
                item = {
                    "status": "filtered",
                    "title": rule["title"],
                    "category": rule["category"],
                    "original_category": rule["category"],
                    "severity": rule["severity"],
                    "original_severity": rule["severity"],
                    "filter_reason": _filter_reason(rule["category"], context),
                    "evidence": evidence[:700],
                    "page_number": page_number,
                }
                old = filtered_by_key.get(key)
                if old is None or _evidence_quality(item["evidence"]) > _evidence_quality(old["evidence"]):
                    filtered_by_key[key] = item
    for item in findings:
        item["status"] = "detected"
    return findings, list(filtered_by_key.values())


async def run_red_flag_agent(
    file_path: str,
    document_id: str,
    filename: str,
    financial_data: Optional[Dict] = None,
) -> Dict:
    """
    Async agent entry point.

    OCR/text extraction is offloaded to a worker thread.
    Analysis orchestration and async database operations remain
    inside the FastAPI event loop.
    """
    await save_red_flag_analysis(
        document_id=document_id,
        status="running",
        findings=[],
        error=None,
    )

    try:
        pages = await asyncio.to_thread(extract_text, file_path)
        findings, filtered_mentions = analyze_pages_detailed(
            pages, financial_data=financial_data
        )
        # A standard auditor responsibility paragraph is not itself
        # evidence of an actual going-concern uncertainty at the company.
        retained_findings = []
        for finding in findings:
            category = str(finding.get("category", "")).strip().lower()
            evidence = str(finding.get("evidence", "")).strip().lower()

            generic_audit_procedure = (
                category == "going_concern"
                and "conclude on the appropriateness of management" in evidence
                and "audit evidence obtained" in evidence
                and "whether a material uncertainty exists" in evidence
            )

            if generic_audit_procedure:
                filtered = dict(finding)
                filtered["status"] = "filtered"
                filtered["original_category"] = finding.get("category")
                filtered["original_severity"] = finding.get("severity")
                filtered["filter_reason"] = (
                    "Audit procedure wording: this describes the auditor's "
                    "required assessment of going concern, not a conclusion "
                    "that the company has a going-concern uncertainty."
                )
                filtered_mentions.append(filtered)
            else:
                retained_findings.append(finding)

        findings = retained_findings

        summary = {
            "total_findings": len(findings),
            "critical": sum(f["severity"] == "critical" for f in findings),
            "high": sum(f["severity"] == "high" for f in findings),
            "medium": sum(f["severity"] == "medium" for f in findings),
            "low": sum(f["severity"] == "low" for f in findings),
            "filtered_mentions": len(filtered_mentions),
            "detected_findings": len(findings),
        }

        await save_red_flag_analysis(
            document_id=document_id,
            status="completed",
            findings=findings + filtered_mentions,
            error=None,
        )

        logger.info(
            "[red-flag] Completed %s: %s finding(s)",
            filename,
            len(findings),
        )

        return {
            "document_id": document_id,
            "filename": filename,
            "status": "completed",
            "summary": summary,
            "findings": findings,
            "filtered_mentions": filtered_mentions,
            "message": (
                "No rule-based red flags were detected."
                if not findings
                else "Red flag analysis completed."
            ),
        }

    except Exception as exc:
        logger.exception("[red-flag] Analysis failed for %s", filename)

        await save_red_flag_analysis(
            document_id=document_id,
            status="failed",
            findings=[],
            error=str(exc),
        )
        raise
