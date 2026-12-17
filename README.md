# FinSight AI

### Development of a Multi-Agent AI Analysis System for Financial Research and Business Insights

FinSight AI is an AI-powered financial research and document-analysis
platform. It brings six specialized agents into one application to help
users process financial documents, extract important metrics, identify
potential risks, retrieve document evidence, compare financial
performance, and generate structured reports.

The project is designed to reduce repetitive manual review of lengthy
financial documents and make financial information easier to explore
through a centralized dashboard and conversational interface.

> **Important:** FinSight AI is a decision-support and research tool.
> AI-generated outputs should always be checked against the original
> source documents. The platform does not replace professional
> financial, investment, legal, or audit advice.

------------------------------------------------------------------------

## Table of Contents

-   [Key Capabilities](#key-capabilities)
-   [The Six AI Agents](#the-six-ai-agents)
-   [System Architecture](#system-architecture)
-   [Document Analysis Workflow](#document-analysis-workflow)
-   [Technology Stack](#technology-stack)
-   [Project Structure](#project-structure)
-   [Installation and Setup](#installation-and-setup)
-   [Environment Configuration](#environment-configuration)
-   [Running FinSight AI](#running-finsight-ai)
-   [API Overview](#api-overview)
-   [Data Storage](#data-storage)
-   [Testing](#testing)
-   [Grounding, Validation, and
    Limitations](#grounding-validation-and-limitations)
-   [Security Notes](#security-notes)
-   [Future Enhancements](#future-enhancements)

------------------------------------------------------------------------

## Key Capabilities

-   **Document upload and processing:** Upload supported financial
    documents for backend processing and analysis.
-   **Financial information extraction:** Identify financial metrics and
    relevant statement information from source documents.
-   **Risk analysis:** Surface potential red flags and unusual financial
    indicators for further review.
-   **Evidence-based research:** Search indexed document content and
    return research-oriented answers with source references where
    available.
-   **Conversational interaction:** Ask questions through the
    Conversational AI Agent about the platform and available
    financial-document context.
-   **Financial comparison:** Compare selected companies or reporting
    periods while considering company identity, fiscal period, units,
    and reporting basis where validated.
-   **PDF reporting:** Generate structured financial analysis reports
    and comparison PDFs from available analysis results.
-   **Online and offline assistant modes:** The floating FinSight
    Assistant provides built-in offline guidance and an online
    Gemini-powered mode. If the online service is unavailable, the
    interface can fall back to offline guidance.

## The Six AI Agents

  ---------------------------------------------------------------------
  Agent                              Responsibility
  ---------------------------------- ----------------------------------
  **Financial Extraction Agent**     Extracts financial statement
                                     information and important metrics
                                     from supported documents, with
                                     attention to company identity and
                                     reporting-period context.

  **Red Flag Agent**                 Examines available financial
                                     information for potential warning
                                     indicators, unusual patterns, and
                                     risk-related observations.

  **Research Agent**                 Retrieves relevant information
                                     from indexed document evidence and
                                     prepares research answers with
                                     source references/citations where
                                     available.

  **Conversational AI Agent**        Provides natural-language
                                     interaction and answers questions
                                     using the context and evidence
                                     available to the application.

  **Financial Comparison Agent**     Compares financial information
                                     across selected companies or
                                     reporting periods, applying
                                     validation to reporting identity,
                                     fiscal periods, units, and
                                     reporting basis where available.

  **Report Agent**                   Organizes available analysis
                                     outputs into a structured
                                     financial report, including
                                     supported sections such as
                                     executive summary, key financials,
                                     red flags, comparison, and
                                     outlook.
  ---------------------------------------------------------------------

Each agent has a specialized responsibility. The application brings
their outputs together so users can move from document processing to
analysis, research, comparison, and reporting.

## System Architecture

FinSight AI follows a modular multi-agent architecture:

1.  **Presentation layer:** HTML, CSS, and JavaScript pages provide the
    dashboard, authentication screens, research interface, and chatbot.
2.  **API layer:** FastAPI exposes application endpoints for
    authentication, document operations, research, comparison,
    reporting, and assistant interaction.
3.  **Document-processing layer:** Document extraction, cleaning,
    chunking, embeddings, indexing, and retrieval prepare source
    material for downstream analysis.
4.  **Agent layer:** Six specialized agents perform extraction, risk
    analysis, research, conversation, comparison, and report generation.
5.  **Storage layer:** SQLite databases store application and
    document-related records; ChromaDB supports vector-based document
    retrieval.

The modular design separates the user interface, API handling, document
processing, agent logic, and persistence so that individual components
can be maintained and improved independently.

## Document Analysis Workflow

A typical document-analysis journey is:

1.  The user signs in and uploads a supported financial document.
2.  The backend validates the upload and stores document metadata and
    the source file.
3.  The document-processing workflow extracts text, prepares document
    chunks, generates embeddings, and indexes content when the relevant
    workflow is invoked.
4.  The user selects the required analysis capability.
5.  The relevant agent processes the available document information and
    returns its result.
6.  Research and conversational workflows can use retrieved document
    context; source references are shown where supported.
7.  Comparison and report workflows organize available financial outputs
    for review and PDF generation.

The exact processing stages depend on the selected feature and the
document's format and quality.

## Technology Stack

  ---------------------------------------------------------------------
  Area                               Technologies
  ---------------------------------- ----------------------------------
  Programming language               Python

  Backend framework                  FastAPI, Uvicorn

  Frontend                           HTML5, CSS3, JavaScript

  API schemas and validation         Pydantic

  Agent orchestration                LangGraph

  LLM integration                    Google Gemini API through the
                                     Google Gen AI SDK

  Retrieval and vector storage       ChromaDB, Sentence Transformers

  Retrieval / AI framework           LangChain Core
  components

  Relational data storage            SQLite, SQLAlchemy, aiosqlite

  Document processing                PyMuPDF, pypdf, python-docx

  PDF generation                     ReportLab

  Authentication and security        JWT support through python-jose,
                                     passlib

  Testing                            pytest, pytest-asyncio, HTTPX
  ---------------------------------------------------------------------

### Agent-wise Technologies

-   **Financial Extraction Agent:** Python, PyMuPDF-based document text
    extraction, Pydantic data models, and the shared document-processing
    components.
-   **Red Flag Agent:** Python, shared document extraction,
    SQLite-backed application data, and structured validation.
-   **Research Agent:** Python, ChromaDB, Sentence Transformers,
    LangChain Core, and LangGraph-based workflow components.
-   **Conversational AI Agent:** Python, FastAPI integration, Google
    Gemini API / Google Gen AI SDK, and retrieved document context where
    applicable.
-   **Financial Comparison Agent:** Python, Pydantic,
    SQLite/SQLAlchemy-backed financial records, and ReportLab for
    comparison PDF output.
-   **Report Agent:** Python and the application's report/PDF generation
    components, using available outputs from the analysis workflow.

The repository's `requirements.txt` is the primary dependency reference.
The online assistant additionally relies on the Google Gen AI SDK and
`python-dotenv`; PDF generation uses ReportLab. Keep these dependencies
aligned with the code when preparing a fresh environment.

## Project Structure

The main project layout is organized as follows (generated files, local
databases, virtual environments, and backup copies are intentionally
omitted):

``` text
FinSight-AI/
├── backend/
│   ├── api/
│   │   ├── documents.py
│   │   ├── comparison.py
│   │   └── research.py
│   ├── comparison_agent/
│   ├── conversational_agent/
│   ├── database/
│   ├── document_agent/
│   ├── extraction_agent/
│   ├── red_flag_agent/
│   ├── report_agent/
│   ├── research_agent/
│   ├── retrieval_agent/
│   ├── services/
│   └── main.py
├── frontend/
│   ├── css/
│   ├── js/
│   ├── index.html
│   ├── login.html
│   ├── register.html
│   └── research.html
├── tests/
├── requirements.txt
├── .gitignore
└── README.md
```

## Installation and Setup

### Prerequisites

-   Windows, macOS, or Linux.
-   Python 3.11 (the project has been developed and run with Python
    3.11).
-   Git, if cloning the repository.
-   Internet access for installing dependencies and using online
    Gemini-powered features.

### 1. Clone the repository

``` bash
git clone https://github.com/milisrivastav13/Multi-Agent-AI-Systems-1.git
cd Multi-Agent-AI-Systems-1
```

The commands above clone the FinSight AI team repository. Do not place
credentials in the clone command.

### 2. Create and activate a virtual environment

**Windows PowerShell:**

``` powershell
py -3.11 -m venv venv
.\venv\Scripts\Activate.ps1
```

**macOS / Linux:**

``` bash
python3.11 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

``` bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install the runtime packages used by the online assistant and PDF
generation if they are not already included in the active environment:

``` bash
pip install google-genai python-dotenv reportlab
```

If the repository's dependency file is updated to include these
packages, the additional install command will no longer be necessary.

## Environment Configuration

Create a local `.env` file in the project root. Add the required
configuration using your own credentials:

``` env
GEMINI_API_KEY=YOUR_GEMINI_API_KEY
GEMINI_MODEL=gemini-3.5-flash-lite
```

-   `GEMINI_API_KEY` is required for Gemini-powered online
    functionality.
-   `GEMINI_MODEL` is optional if the application uses its configured
    default model.
-   Keep `.env` local. Never commit API keys, passwords, tokens, or
    other secrets.
-   Offline assistant guidance does not require a Gemini API request.
    Online mode sends the user's message to the configured Gemini
    service for processing.

Do not copy real credentials into this README, screenshots, source
files, or issue reports.

## Running FinSight AI

Run commands from the project root with the virtual environment active.

### Start the backend

**Windows PowerShell:**

``` powershell
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --reload
```

The application is configured for local development at:

-   Application: `http://127.0.0.1:8001`
-   API health check: `http://127.0.0.1:8001/health`
-   Interactive API documentation: `http://127.0.0.1:8001/docs`

Open the application URL in a browser. The FastAPI application serves
the frontend pages and API routes.

> The command binds the development server to the local loopback
> interface. Do not change the host to `0.0.0.0` or expose the
> development server publicly without adding appropriate authentication,
> access controls, and deployment hardening.

## API Overview

The backend groups its main API capabilities into the following areas.
Use the interactive Swagger documentation at `/docs` for the current
request schemas, parameters, and response formats.

  ----------------------------------------------------------------------------------
  API area           Example route                               Purpose
  ------------------ ------------------------------------------- -------------------
  Health             `GET /health`                               Check application
                                                                 availability.

  Authentication     `POST /auth/register`, `POST /auth/login`,  User registration,
                     `GET /auth/me`                              login, and
                                                                 current-user
                                                                 information.

  Documents          `/api/documents/`                           Upload, list,
                                                                 retrieve, process,
                                                                 and manage
                                                                 documents.

  Financial          `/api/documents/{document_id}/financials`   Access extracted
  extraction                                                     financial
                                                                 information.

  Red flags          `/api/documents/{document_id}/red-flags`    Retrieve available
                                                                 risk-analysis
                                                                 findings.

  Research           `POST /api/research/query`                  Submit a
                                                                 document-grounded
                                                                 research query.

  Comparison         `POST /api/documents/compare`               Compare selected
                                                                 financial
                                                                 information.

  Comparison PDF     `POST /api/documents/compare/pdf`           Generate a
                                                                 comparison PDF.

  Report             `/api/documents/{document_id}/report`       Access an available
                                                                 report for a
                                                                 document.

  Online assistant   `POST /api/assistant/chat`                  Send a message to
                                                                 the Gemini-powered
                                                                 FinSight Assistant.
  ----------------------------------------------------------------------------------

Route availability and response schemas can evolve with the
implementation. Swagger is the authoritative reference for the running
version.

## Data Storage

FinSight AI uses a combination of relational and vector storage:

-   **SQLite:** Stores application records and document-related
    metadata/results. The project includes database initialization and
    schema management in its backend database layer.
-   **ChromaDB:** Supports vector storage and semantic retrieval over
    processed document content.
-   **Document storage:** Uploaded source files are stored separately
    from the database records; local data directories are runtime data
    and should not be treated as source code.

Database files, uploaded documents, generated reports, and local
vector-store data may contain user or business information. Do not
commit them to a public repository unless they have been explicitly
sanitized and approved for sharing.

## Testing

The repository includes automated tests for important application and
agent behaviours. Run the test suite from the project root:

``` bash
pytest -q
```

For more detailed output:

``` bash
pytest -v
```

Testing should cover, as applicable:

-   Document upload, validation, and processing.
-   Financial extraction against source-document values.
-   Red-flag findings and false-positive controls.
-   Research retrieval and citation/evidence correctness.
-   Conversational responses and available context.
-   Company and reporting-period comparison validation.
-   PDF/report generation.
-   End-to-end workflow behaviour.

Record actual test results from the current code version; do not treat
the presence of a test file as proof that every test passes.

## Grounding, Validation, and Limitations

-   Financial answers should be traced back to the uploaded document and
    its available source references wherever supported.
-   Company identity, consolidated versus standalone reporting basis,
    fiscal period, units, and metric labels must be checked before
    drawing comparisons.
-   Extraction and retrieval quality depend on document structure, text
    quality, page layout, and the information present in the source.
-   Scanned or poorly structured documents may require OCR or manual
    review; results may be incomplete when text cannot be reliably
    extracted.
-   Red-flag outputs are potential warning indicators, not proof of
    fraud or wrongdoing.
-   AI-generated responses may be incomplete or incorrect. Verify
    important findings against the original report and use professional
    judgment.
-   Online AI availability depends on the configured model, network
    connectivity, service availability, and API quota. Offline assistant
    guidance remains available for supported platform-help topics.

## Security Notes

-   Keep `.env`, API keys, access tokens, passwords, private documents,
    local databases, and generated user data out of Git.
-   Review `git status` and staged changes before committing.
-   Do not expose the local development server to public networks.
-   Use sanitized sample documents and screenshots when sharing the
    project.
-   Apply suitable authentication, authorization, rate limiting, logging
    controls, and secret management before any production deployment.

## Future Enhancements

Potential areas for further development include:

-   Broader support for financial document formats and complex tables.
-   Improved OCR and extraction for scanned documents.
-   More advanced forecasting and trend analysis.
-   Further improvements to multi-agent orchestration and workflow
    observability.
-   Expanded validation datasets and automated quality evaluation.
-   Additional report visualizations and configurable output formats.

## Conclusion

FinSight AI demonstrates how a coordinated multi-agent architecture can
support financial document analysis through specialized extraction, risk
analysis, research, conversational interaction, comparison, and
reporting capabilities. By combining document processing, retrieval,
backend APIs, and a centralized user interface, the platform provides an
integrated workflow for exploring financial information and producing
structured analytical outputs.
