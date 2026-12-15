# FinSight AI

## Project Overview
FinSight AI is an AI-powered multi-agent financial analysis platform that processes financial documents and delivers structured insights through extraction, risk analysis, research, comparison, conversation, and report generation.

## AI Agents
- Financial Extraction Agent — extracts and validates financial metrics from financial documents.
- Red Flag Agent — detects potential financial risks and classifies findings by severity.
- Financial Comparison Agent — compares financial performance across companies and reporting periods.
- Research Agent — retrieves document evidence and produces research answers with citations.
- Conversational AI Agent — answers questions about uploaded financial documents.
- Report Agent — generates structured financial analysis reports in PDF format.

## Agent-wise Technologies
- Financial Extraction Agent: Python, Pydantic, PyMuPDF.
- Red Flag Agent: Python, SQLAlchemy, SQLite.
- Financial Comparison Agent: Python, Pydantic, SQLAlchemy, SQLite, ReportLab.
- Research Agent: Python, ChromaDB, Sentence Transformers, LangChain, LangGraph.
- Conversational AI Agent: Python, FastAPI, Gemini API.
- Report Agent: Python, custom PDF generation, pypdf.

## Working
All six agents are implemented and integrated into the FinSight AI application.
