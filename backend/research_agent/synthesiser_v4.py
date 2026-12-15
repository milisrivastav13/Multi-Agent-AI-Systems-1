
"""
Research Agent synthesis quality overrides, V4.

Installed into synthesiser.py after its existing functions are defined.
Uses retrieved evidence only; never hardcodes company financial results.
"""

from __future__ import annotations

import re
from typing import List, Optional


def install(ns):
    """Install V4 overrides into the existing synthesiser namespace."""
    original_statement_type = ns["_statement_type"]

    def _target_row_labels_v4(concept: str):
        mapping = {
            "revenue": (
                "total revenues",
                "total revenue",
                "revenue from operations",
                "net sales",
                "revenue",
            ),
            "expenses": (
                "total expenses",
                "total expenditure",
                "total operating expenses",
            ),
            "net_profit": (
                "profit after tax",
                "net income",
                "net profit",
                "profit for the year",
                "profit for the period",
                "profit attributable",
            ),
            "total_assets": ("total assets",),
            "liabilities": ("total liabilities",),
        }
        return mapping.get(concept, ())

    def _statement_type_v4(text: str) -> str:
        lower = (text or "").lower()

        consolidated_markers = (
            "consolidated statement of profit",
            "consolidated statements of operations",
            "consolidated statement of operations",
            "consolidated statements of income",
            "consolidated statement of income",
            "consolidated balance sheet",
            "consolidated balance sheets",
            "consolidated statements of cash flows",
            "consolidated statement of financial position",
        )

        standalone_markers = (
            "standalone statement of profit",
            "standalone statements of operations",
            "standalone statement of operations",
            "standalone statements of income",
            "standalone balance sheet",
            "standalone balance sheets",
        )

        has_consolidated = any(
            marker in lower for marker in consolidated_markers
        )
        has_standalone = any(
            marker in lower for marker in standalone_markers
        )

        if has_consolidated and has_standalone:
            return "combined"
        if has_consolidated:
            return "consolidated"
        if has_standalone:
            return "standalone"

        return original_statement_type(text)

    def _clean_tokens(text: str) -> List[str]:
        tokens = ns["_NUMBER_TOKEN_RE"].findall(text or "")
        return [
            token for token in tokens
            if not (
                token.isdigit()
                and 1900 <= int(token) <= 2100
            )
        ]

    def _number_value(token: str) -> Optional[float]:
        cleaned = (token or "").replace(",", "").strip()
        if not cleaned or cleaned in {"—", "–"}:
            return None

        negative = cleaned.startswith("(") and cleaned.endswith(")")
        cleaned = cleaned.strip("()")

        try:
            value = float(cleaned)
        except ValueError:
            return None

        return -value if negative else value

    def _format_number(value: float) -> str:
        if float(value).is_integer():
            return f"{int(value):,}"
        return f"{value:,.2f}".rstrip("0").rstrip(".")

    def _local_years(lines, index):
        # Use the nearest actual table-header year sequence.
        # Older narrative references (for example, "2022-23") must
        # not change the order of the financial table columns.
        header = lines[max(0, index - 25):index]

        nearest_single_year = []

        for header_line in reversed(header):
            found = ns["_header_years"]([header_line])
            years = list(dict.fromkeys(found))

            if len(years) >= 2:
                return years

            if years and not nearest_single_year:
                nearest_single_year = years

        return nearest_single_year

    def _extract_row_value(lines, index, label, basis, year, requested_basis):
        line = lines[index]

        match = re.search(
            r"(?<![a-z])" + re.escape(label) + r"(?![a-z])",
            line,
            re.IGNORECASE,
        )

        if not match:
            return None

        values = _clean_tokens(line[match.end():])
        evidence_lines = [line]

        # Support PDF layouts where the row label and numeric values
        # have been split across separate text lines.
        if not values:
            collected = []

            for following in lines[index + 1:index + 7]:
                if any(
                    re.search(
                        r"(?<![a-z])" + re.escape(row_label) + r"(?![a-z])",
                        following,
                        re.IGNORECASE,
                    )
                    for row_label in ns["_ROW_LABELS"]
                ):
                    break

                if re.search(r"\b20\d{2}\b", following):
                    continue

                tokens = _clean_tokens(following)
                residue = ns["_NUMBER_TOKEN_RE"].sub("", following)
                residue = re.sub(
                    r"[$₹€£,\s;|§*()\[\].:%\-–—]",
                    "",
                    residue,
                )

                if tokens and not residue:
                    collected.extend(tokens)
                    evidence_lines.append(following)

                if len(collected) >= 8:
                    break

            values = collected

        years = _local_years(lines, index)

        if not values or year not in years:
            return None

        selected = ns["_strict_year_value"](
            values,
            basis,
            year,
            years,
            requested_basis,
        )

        if selected is None:
            return None

        return {
            "value": selected,
            "line": " ".join(evidence_lines),
            "label": label,
            "basis": basis,
            "years": years,
        }

    def _financial_candidates_v4(
        chunks,
        concept,
        requested_year=None,
        requested_basis=None,
    ):
        labels = _target_row_labels_v4(concept)

        if not labels or not requested_year or not requested_basis:
            return []

        candidates = []

        for chunk in chunks:
            text = chunk.text or ""
            basis = _statement_type_v4(text)

            if basis not in {"consolidated", "standalone", "combined"}:
                continue

            lines = ns["_extract_lines"](text)
            if not lines:
                continue

            for index, line in enumerate(lines):
                for label in labels:
                    row = _extract_row_value(
                        lines,
                        index,
                        label,
                        basis,
                        requested_year,
                        requested_basis,
                    )

                    if row is None:
                        continue

                    row.update({
                        "chunk": chunk,
                        "page": chunk.page_number,
                        "score": 50.0,
                        "label_priority": len(labels) - labels.index(label),
                    })
                    candidates.append(row)
                    break

            # Walmart-style total revenue can be derived only when
            # both component rows appear in the same statement chunk:
            # net sales + membership and other income.
            if concept == "revenue" and basis == requested_basis:
                component_values = {}

                for index, line in enumerate(lines):
                    lower = line.lower()

                    if re.search(r"(?<![a-z])net sales(?![a-z])", lower):
                        row = _extract_row_value(
                            lines, index, "net sales",
                            basis, requested_year, requested_basis,
                        )
                        if row:
                            component_values["net_sales"] = row["value"]

                    if re.search(
                        r"membership and other income",
                        lower,
                    ):
                        row = _extract_row_value(
                            lines, index, "membership and other income",
                            basis, requested_year, requested_basis,
                        )
                        if row:
                            component_values["membership_income"] = row["value"]

                if (
                    "net_sales" in component_values
                    and "membership_income" in component_values
                ):
                    net_sales = _number_value(component_values["net_sales"])
                    membership = _number_value(
                        component_values["membership_income"]
                    )

                    if net_sales is not None and membership is not None:
                        total = _format_number(net_sales + membership)

                        candidates.append({
                            "value": total,
                            "line": (
                                "Net sales "
                                + component_values["net_sales"]
                                + " plus membership and other income "
                                + component_values["membership_income"]
                            ),
                            "label": "derived total revenues",
                            "basis": basis,
                            "chunk": chunk,
                            "page": chunk.page_number,
                            "score": 55.0,
                            "label_priority": 4,
                            "derived": True,
                        })

        # Keep the best evidence for a repeated value on the same page.
        unique = {}
        for item in candidates:
            key = (
                item["basis"],
                item["value"],
                item["page"],
                item["label"],
            )
            previous = unique.get(key)
            if previous is None or item["score"] > previous["score"]:
                unique[key] = item

        return list(unique.values())

    def _financial_answer_v4(chunks, question):
        concept = ns["_detect_concept"](question)
        basis = ns["_requested_basis"](question)
        year = ns["_requested_year"](question)

        if concept not in {
            "revenue", "expenses", "net_profit",
            "total_assets", "liabilities",
        }:
            return None

        # A user may ask a short question such as "What is total revenue?"
        # In that case infer only the latest fiscal year explicitly present
        # in retrieved financial-statement evidence. Never infer a value from
        # narrative text or an unrelated year mention.
        if year is None:
            evidence_years = []
            for chunk in chunks:
                text = chunk.text or ""
                if _statement_type_v4(text) not in {"consolidated", "standalone", "combined"}:
                    continue
                evidence_years.extend(ns["_header_years"](ns["_extract_lines"](text)))
            evidence_years = [int(value) for value in evidence_years if 1990 <= int(value) <= 2100]
            if not evidence_years:
                return None
            year = max(evidence_years)

        requested_bases = [basis] if basis else ["consolidated", "standalone"]
        matching = []
        for candidate_basis in requested_bases:
            candidates = _financial_candidates_v4(
                chunks, concept, year, candidate_basis
            )
            matching.extend(
                item for item in candidates
                if item["basis"] == candidate_basis or item["basis"] == "combined"
            )

        if not matching:
            basis_label = basis or "consolidated or standalone"
            return (
                f"No verified {basis_label} {concept.replace('_', ' ')} "
                f"figure for FY{year} was found in the retrieved evidence. "
                "A figure from another year or reporting basis was not substituted."
            )

        # Respect the exact revenue measure requested by the user.
        question_lower = (question or "").lower()

        if concept == "revenue" and "revenue from operations" in question_lower:
            exact_rows = [
                item for item in matching
                if re.sub(
                    r"\s+", " ",
                    str(item.get("label", "")).lower()
                ).strip() == "revenue from operations"
            ]

            if not exact_rows:
                return (
                    f"No verified {basis} revenue from operations figure "
                    f"for FY{year} was found in the retrieved evidence. "
                    "A different revenue measure was not substituted."
                )

            matching = exact_rows

        # Prefer explicit total revenue labels over net sales.
        matching.sort(
            key=lambda item: (
                2 if item["basis"] == basis else 1,
                item.get("label_priority", 0),
                item["score"],
            ),
            reverse=True,
        )

        # If the question does not specify a reporting basis, return each
        # verified basis separately rather than silently choosing one.
        if basis is None:
            by_basis = {}
            for item in matching:
                item_basis = item.get("basis")
                if item_basis not in {"consolidated", "standalone"}:
                    continue
                current = by_basis.get(item_basis)
                if current is None or (
                    item.get("label_priority", 0), item.get("score", 0)
                ) > (
                    current.get("label_priority", 0), current.get("score", 0)
                ):
                    by_basis[item_basis] = item
            if len(by_basis) > 1:
                parts = []
                for item_basis in ("consolidated", "standalone"):
                    item = by_basis.get(item_basis)
                    if item is None:
                        continue
                    source_unit = item["chunk"].text or ""
                    unit_text = ""
                    for pattern, suffix in (
                        (r"\bin\s+(?:INR\s+)?crores?\b|₹\s*crore", " crore"),
                        (r"\bin\s+(?:INR\s+)?lakhs?\b|₹\s*lakh", " lakh"),
                        (r"\bin\s+(?:USD\s+)?millions?\b", " million"),
                        (r"\bin\s+(?:USD\s+)?billions?\b", " billion"),
                        (r"\bin\s+(?:USD\s+)?thousands?\b", " thousand"),
                    ):
                        if re.search(pattern, source_unit, re.I):
                            unit_text = suffix
                            break
                    citation_text = ns["_format_citation"](item["chunk"])
                    numeric_value = _number_value(str(item["value"]))
                    display_value = (
                        _format_number(numeric_value)
                        if numeric_value is not None else str(item["value"])
                    )
                    parts.append(
                        f"{item_basis.capitalize()}: {display_value}{unit_text}"
                        + (f" {citation_text}" if citation_text else "")
                    )
                if parts:
                    return f"Verified {concept.replace('_', ' ')} for FY{year}: " + "; ".join(parts) + "."

        primary = matching[0]
        source_text = primary["chunk"].text or ""
        lower = source_text.lower()

        unit = ""
        if re.search(r"\bin\s+millions?\b|\$\s*in\s+millions?\b", lower):
            unit = " million"
        elif re.search(r"\bin\s+billions?\b|\$\s*in\s+billions?\b", lower):
            unit = " billion"
        elif re.search(r"\bin\s+thousands?\b|\$\s*in\s+thousands?\b", lower):
            unit = " thousand"
        elif re.search(r"\bin\s+crores?\b|₹\s*crore", lower):
            unit = " crore"
        elif re.search(r"\bin\s+lakhs?\b|₹\s*lakh", lower):
            unit = " lakh"

        citation = ns["_format_citation"](primary["chunk"])

        label = concept.replace("_", " ")
        if concept == "revenue":
            label = "total revenue"

        answer_basis = basis or primary.get("basis") or "reported"
        numeric_value = _number_value(str(primary["value"]))
        display_value = (
            _format_number(numeric_value)
            if numeric_value is not None else str(primary["value"])
        )
        answer = (
            f"The {answer_basis} {label} for FY{year} "
            f"is {display_value}{unit}."
        )

        if primary.get("derived"):
            answer += (
                " This is calculated from net sales plus "
                "membership and other income reported in the same statement."
            )

        if citation:
            answer += f" {citation}"

        return answer

    def _complete_paragraph(text: str) -> Optional[str]:
        """Trim incomplete leading/trailing PDF fragments."""
        paragraph = re.sub(r"\s+", " ", (text or "")).strip()

        if len(paragraph) < 100:
            return None

        # Remove a clipped leading fragment when the text starts
        # with a lowercase continuation rather than a sentence.
        if paragraph and paragraph[0].islower():
            boundary = re.search(r"[.!?]\s+[A-Z(\"']", paragraph)
            if boundary:
                paragraph = paragraph[boundary.end() - 1:].strip()

        # Do not return an excerpt ending in the middle of a sentence.
        if paragraph and paragraph[-1] not in ".!?":
            last_boundary = max(
                paragraph.rfind("."),
                paragraph.rfind("!"),
                paragraph.rfind("?"),
            )
            if last_boundary >= 80:
                paragraph = paragraph[:last_boundary + 1].strip()
            else:
                return None

        if len(paragraph) < 100:
            return None

        return paragraph

    def _qualitative_paragraphs_v4(text: str):
        raw = (text or "").replace("\r", "\n")

        pieces = [
            re.sub(r"\s+", " ", part).strip()
            for part in re.split(r"\n\s*\n", raw)
            if part.strip()
        ]

        if len(pieces) <= 1:
            lines = [
                re.sub(r"\s+", " ", line).strip()
                for line in raw.splitlines()
                if line.strip()
            ]
            pieces = [
                " ".join(lines[index:index + 4])
                for index in range(0, len(lines), 4)
            ]

        output = []

        for piece in pieces:
            lower = piece.lower()

            if any(term in lower for term in (
                "table of contents",
                "forward-looking statements",
                "this page intentionally left blank",
            )):
                continue

            # Suppress common contents-page patterns, including OCR text.
            item_count = len(re.findall(r"\bitem\s+\d+[a-z]?\b", lower))
            if item_count >= 3:
                continue

            completed = _complete_paragraph(piece)
            if completed:
                output.append(completed)

        return output

    def _qualitative_answer_v4(chunks, question):
        q = (question or "").lower()

        is_risk = any(
            term in q
            for term in ("risk", "threat", "challenge", "uncertaint")
        )
        is_strategy = any(
            term in q
            for term in ("strateg", "growth", "priority", "priorities")
        )

        if not is_risk and not is_strategy:
            return None

        if is_risk:
            groups = (
                ("risk", ("risk", "risks", "threat", "uncertainty")),
                ("cyber", ("cybersecurity", "cyber security", "data breach", "data protection")),
                ("competition", ("competition", "competitive pressure", "competitor")),
                ("regulation", ("regulatory", "regulation", "compliance", "litigation")),
                ("operations", ("supply chain", "operational disruption", "geopolitical")),
                ("economy", ("economic conditions", "inflation", "interest rates", "market volatility")),
            )
            heading = "The annual report describes these business risks:"
        else:
            groups = (
                ("strategy", ("our strategy", "business strategy", "strategic priorities", "growth strategy")),
                ("growth", ("growth", "expansion", "market opportunity")),
                ("investment", ("investment", "investing", "capital expenditure")),
                ("innovation", ("innovation", "research and development", "new products")),
                ("technology", ("artificial intelligence", "technology", "cloud", "digital")),
                ("customer", ("customer experience", "customer satisfaction", "customer engagement")),
                ("efficiency", ("productivity", "automation", "operational efficiency")),
            )
            heading = "The annual report describes these strategic and growth priorities:"

        # These phrases usually indicate a risk disclosure, not a statement
        # of positive strategic direction.
        strategy_risk_signals = (
            "may not adequately",
            "failure to",
            "adversely affect",
            "could harm",
            "could adversely",
            "may adversely",
            "risk that",
            "risks that",
            "uncertainties",
            "material adverse",
            "may be unable",
        )

        biography_signals = (
            "board of directors",
            "board member",
            "director experience",
            "leadership experience",
            "professional experience",
            "committee experience",
            "skills and qualifications",
            "demonstrated strengths",
            "succession planning",
        )

        evidence = []

        for chunk in chunks:
            for paragraph in _qualitative_paragraphs_v4(chunk.text or ""):
                lower = paragraph.lower()

                if is_strategy:
                    if any(term in lower for term in strategy_risk_signals):
                        continue
                    if any(term in lower for term in biography_signals):
                        continue

                matched_groups = [
                    group_name
                    for group_name, terms in groups
                    if any(term in lower for term in terms)
                ]

                if not matched_groups:
                    continue

                if is_risk:
                    has_risk_anchor = any(
                        term in lower
                        for term in ("risk", "risks", "threat", "uncertainty")
                    )
                    if not has_risk_anchor and len(matched_groups) < 2:
                        continue
                    score = len(matched_groups) * 2 + (3 if has_risk_anchor else 0)

                else:
                    explicit_action = any(
                        phrase in lower
                        for phrase in (
                            "our strategy",
                            "we focus on",
                            "we are focused on",
                            "our priorities",
                            "we plan to",
                            "we aim to",
                            "we intend to",
                            "we are investing",
                            "focus on improving",
                            "growth strategy",
                            "strategic priorities",
                        )
                    )

                    # A generic mention of "strategy" in a biography or
                    # risk paragraph is not sufficient evidence.
                    if not explicit_action and len(matched_groups) < 3:
                        continue

                    score = len(matched_groups) * 2 + (
                        4 if explicit_action else 0
                    )

                evidence.append((score, paragraph, chunk))

        evidence.sort(key=lambda item: item[0], reverse=True)

        selected = []
        seen = set()

        for score, paragraph, chunk in evidence:
            normal = re.sub(r"\s+", " ", paragraph.lower()).strip()

            if normal in seen:
                continue

            seen.add(normal)

            citation = ns["_format_citation"](chunk)
            excerpt = paragraph.strip()

            if citation:
                excerpt += f" {citation}"

            selected.append(excerpt)

            if len(selected) >= 3:
                break

        if not selected:
            return None

        return heading + "\n\n" + "\n\n".join(
            f"- {item}" for item in selected
        )

    def _answer_one_v4(sq_result):
        question = sq_result.sub_question.text
        chunks = list(sq_result.chunks or [])

        if not chunks:
            return (
                "No relevant information was found in the indexed "
                "documents for this question."
            )

        financial = _financial_answer_v4(chunks, question)
        if financial:
            return financial

        qualitative = _qualitative_answer_v4(chunks, question)
        if qualitative:
            return qualitative

        return ns["_original_answer_one_v2"](sq_result)

    ns["_target_row_labels"] = _target_row_labels_v4
    ns["_statement_type"] = _statement_type_v4
    ns["_financial_candidates"] = _financial_candidates_v4
    ns["_financial_answer"] = _financial_answer_v4
    ns["_qualitative_paragraphs"] = _qualitative_paragraphs_v4
    ns["_qualitative_answer"] = _qualitative_answer_v4
    ns["_answer_one"] = _answer_one_v4
