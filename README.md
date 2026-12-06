\# FinSight AI – Multi-Agent Financial Analysis System



An AI-powered multi-agent platform designed to simplify financial document analysis, extract key financial information, identify potential financial risks, and provide structured insights through an interactive dashboard.



\## Project Overview



FinSight AI is a multi-agent financial analysis system that processes financial documents and automates important financial research activities.



The platform allows users to securely access their workspace, upload financial documents, process and index document content, extract important financial metrics, and identify potential financial red flags.



The system uses a sequential multi-agent workflow to coordinate document processing, financial extraction, and risk analysis.



\## Key Features



\### 1. User Authentication

\- User registration and login.

\- Secure authentication foundation.

\- User-specific workspace and document access.

\- Protected dashboard access.



\### 2. Interactive Dashboard

\- Centralized dashboard for managing uploaded documents.

\- Document overview and processing status.

\- Financial analysis and Red Flag Analysis panels.

\- Navigation across different application modules.

\- Dynamic dashboard information.



\### 3. Document Agent

\- Accepts uploaded financial documents.

\- Processes and extracts document content.

\- Performs document chunking and indexing.

\- Stores processed information for further analysis.

\- Supports document retrieval workflows.



\### 4. Financial Extraction Agent

Extracts important financial information from processed documents, including:



\- Revenue

\- Expenses

\- Net Profit

\- Total Assets

\- Total Liabilities

\- EBITDA



It also supports:

\- Financial ratio calculations.

\- Revenue trend analysis.

\- Structured financial extraction results.



\### 5. Red Flag Agent

Identifies potential financial risks using rule-based analysis.



The agent provides:

\- Financial risk findings.

\- Severity classification.

\- Critical, High, Medium, and Low priority levels.

\- A summarized view of identified findings.



\### 6. Multi-Agent Workflow Orchestration

The system coordinates the implemented agents through a sequential workflow.



\*\*Current workflow:\*\*



1\. Document Agent – Processes and indexes the uploaded document.

2\. Financial Extraction Agent – Extracts financial metrics and calculates relevant ratios.

3\. Red Flag Agent – Analyzes financial information and identifies potential risks.



The workflow tracks execution status, handles failures, and maintains agent-level results.



\### 7. AI Agent Command Center

The AI Agents section provides a centralized interface to monitor the multi-agent workflow.



It includes:

\- Document selection.

\- Workflow execution status.

\- Agent-level status monitoring.

\- Workflow progress overview.

\- Financial and risk analysis summaries.

\- Red Flag findings with severity counts.

\- Planned agent modules.



\## Technology Stack



| Component | Technologies |

|---|---|

| Frontend | HTML, CSS, JavaScript |

| Backend | Python, FastAPI |

| API Documentation | Swagger UI |

| Database | SQLite, aiosqlite |

| Workflow Orchestration | LangGraph |

| Vector Database | ChromaDB |

| Document Processing | Python-based extraction and indexing |

| Financial Analysis | Python |

| Version Control | Git and GitHub |



\## System Architecture



The current application follows a modular architecture.



```text

&#x20;                   FinSight AI

&#x20;                        |

&#x20;             User Authentication

&#x20;                        |

&#x20;                 Main Dashboard

&#x20;                        |

&#x20;                 Document Upload

&#x20;                        |

&#x20;                 Document Agent

&#x20;                        |

&#x20;              Document Processing

&#x20;                        |

&#x20;                Document Indexing

&#x20;                        |

&#x20;             Multi-Agent Workflow

&#x20;                        |

&#x20;             Financial Extraction

&#x20;                        |

&#x20;                 Red Flag Agent

&#x20;                        |

&#x20;             Analysis and Results

&#x20;                        |

&#x20;              AI Agent Dashboard

```



\## Project Structure



```text

Multi-Agent-AI-Systems/

│

├── backend/

│   ├── api/

│   │   └── documents.py

│   │

│   ├── database/

│   │   └── db.py

│   │

│   ├── document\_agent/

│   │   ├── pipeline.py

│   │   └── workflow.py

│   │

│   ├── extraction\_agent/

│   │   └── agent.py

│   │

│   └── red\_flag\_agent/

│       └── agent.py

│

├── frontend/

│   ├── index.html

│   ├── css/

│   │   └── style.css

│   └── js/

│       └── app.js

│

├── data/

│

├── README.md

└── requirements.txt

```



\*Note: The structure above highlights the main application modules. Additional files and folders may exist in the repository.\*



\## Installation and Setup



\### Prerequisites



\- Python 3.11

\- Git

\- A modern web browser

\- PowerShell (for Windows setup)



\### 1. Clone the Repository



```bash

git clone <YOUR\_REPOSITORY\_URL>

cd Multi-Agent-AI-Systems

```



\### 2. Create a Virtual Environment



```powershell

python -m venv venv

```



\### 3. Activate the Environment



```powershell

.\\venv\\Scripts\\Activate.ps1

```



\### 4. Install Dependencies



```powershell

pip install -r requirements.txt

```



\### 5. Start the Backend Server



Run the following command from the project root:



```powershell

python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

```



Backend URL:



`http://127.0.0.1:8000`



Swagger API Documentation:



`http://127.0.0.1:8000/docs`



\### 6. Open the Frontend



Open `frontend/index.html` in a browser or use the frontend serving method configured for the project.



Make sure the backend server is running before using API-dependent features.



\## API Endpoints



The application exposes document-related API operations, including:



| Method | Endpoint | Purpose |

|---|---|---|

| POST | `/api/documents/upload` | Upload a financial document |

| GET | `/api/documents/` | Retrieve uploaded documents |

| GET | `/api/documents/{document\_id}/financials` | Retrieve financial extraction results |

| POST | `/api/documents/{document\_id}/financials/run` | Trigger financial extraction |

| GET | `/api/documents/{document\_id}/red-flags` | Retrieve Red Flag Analysis results |



For the complete and updated API specification, refer to Swagger UI at `/docs`.



\## Current Implementation Status



| Module | Status |

|---|---|

| Authentication | Implemented |

| Dashboard and Navigation | Implemented |

| Document Upload | Implemented |

| Document Processing and Indexing | Implemented |

| Financial Extraction Agent | Implemented |

| Red Flag Agent | Implemented |

| Multi-Agent Workflow | Implemented |

| AI Agent Command Center | Implemented |

| Comparison Agent | Planned |

| Research Agent | Planned |

| Report Agent | Planned |



\## Future Enhancements



The following modules can extend the current system:



\- \*\*Comparison Agent:\*\* Compare financial metrics across multiple documents or companies.

\- \*\*Research Agent:\*\* Support additional automated financial and market research workflows.

\- \*\*Report Agent:\*\* Generate consolidated financial analysis reports.

\- Enhanced financial visualizations and reporting.

\- Further improvements in document extraction and analysis accuracy.



\## Security and Data Handling



\- Authentication is used to protect application access.

\- Document operations are scoped to the authenticated user.

\- Backend APIs manage document processing and analysis.

\- Sensitive configuration and credentials should be maintained in environment variables and excluded from version control.



\## Project Objective



The primary objective of FinSight AI is to demonstrate how multiple specialized AI agents can work together to automate financial document processing, extract meaningful financial information, and identify potential financial risks through a unified platform.



\---



\*\*FinSight AI – Multi-Agent Financial Analysis System\*\*



\*Automating Financial Research and Business Insights Through Intelligent Agents.\*




## Recent Implementation Updates

- Improved financial document extraction with structured financial metric models and validation coverage.
- Updated document workflow to pass extracted financial data into Red Flag Analysis.
- Updated Red Flag Agent analysis logic.
- Added a Report Agent capable of building comprehensive financial reports and generating PDF output using the Python standard library.
- Updated dashboard API integration, frontend functionality, and styling.
- Added Milestone 2 validation tests and a synthetic financial golden dataset fixture.

### Validation

- Full test suite: 48 passed.
- Milestone 2 validation tests: 10 passed.
- Python syntax compilation: passed.
