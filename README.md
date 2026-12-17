# Credit Manager Personal Interviewer AI Assistant

> **Real-time, bilingual AI Video Avatar Personal Discussion (PD) platform for SME and Professional Loan credit underwriting — powered by Google Cloud Vertex AI (`gemini-3.8-live`), FastAPI, and React 19.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Vertex AI](https://img.shields.io/badge/Vertex%20AI-Gemini%203.8%20Live%20Avatar-4285F4?logo=googlecloud&logoColor=white)](https://cloud.google.com/vertex-ai)

> [!IMPORTANT]
> **Concept Demonstration Only — Not Production-Grade**
>
> This repository is built solely to **demonstrate the concept and interactive capabilities** of the **Credit Manager Personal Interviewer AI Assistant**. It is **not** a production-grade implementation and should **not** be deployed directly in a live or regulated financial environment. It relies on synthetic borrower personas, local file-based storage, and simplified demo defaults, and omits production hardening such as enterprise authentication/authorization, PII encryption & retention controls, scalable cloud storage, live credit bureau/LOS integrations, high-availability infrastructure, and regulatory security audits.

---

## Table of Contents

1. [Use Case & Business Context](#1-use-case--business-context)
2. [Key Capabilities](#2-key-capabilities)
3. [Architecture Overview](#3-architecture-overview)
4. [Prerequisites](#4-prerequisites)
5. [Step-by-Step Guide to Running the Demo](#5-step-by-step-guide-to-running-the-demo)
6. [Live Demo Walkthrough & Sample Scenarios](#6-live-demo-walkthrough--sample-scenarios)
7. [Switching Borrower Personas & Adding Custom Scripts](#7-switching-borrower-personas--adding-custom-scripts)
8. [API, WebSocket & Storage Reference](#8-api-websocket--storage-reference)
9. [Troubleshooting](#9-troubleshooting)
10. [Security & Data Hygiene Notes](#10-security--data-hygiene-notes)

---

## 1. Use Case & Business Context

### The Personal Discussion (PD) Bottleneck in Credit Underwriting

In institutional SME and professional lending (such as **Doctor's Professional Loans** and **Chartered Accountant Commercial Office Loans**), lenders conduct a mandatory **Personal Discussion (PD)** with the loan applicant before credit committee sanction. During a PD, a Credit Manager must:

- Verify **KYC, residence/office stability, and professional credentials** (medical council or ICAI registration, practice vintage, institutional empanelments).
- Validate **unit economics and monthly cash flows** (e.g., daily OPD volume × consultation fee vs. stated gross and net monthly income, or active retainer clients × retainer fee vs. firm staffing and overheads).
- Reconcile **spoken EMI obligations against credit bureau pulls**, probing politely when active bureau facilities are omitted by the applicant.
- Maintain **strict regulatory compliance** — never promising sanction, limits, or interest rates; capturing explicit recording consent; and archiving an auditable video, transcript, and structured underwriting dossier.

Conducting these interviews manually across geographies and languages is slow, expensive to schedule, inconsistent in mathematical cross-checking, and labor-intensive to transcribe into core Loan Origination Systems (LOS).

### How the Credit Manager Personal Interviewer AI Assistant Solves It

The **Credit Manager Personal Interviewer AI Assistant** automates the end-to-end Personal Discussion using a **live, lip-synced AI Video Avatar** backed by deterministic financial and credit bureau verification engines:

- **Natural Two-Way Video Interview**: Applicants converse live with an AI Credit Manager avatar (`Jay` avatar with `Charon` voice and regional `en-IN` / `hi-IN` accent) over low-latency bidirectional audio and 1 FPS webcam vision, with natural interruption (barge-in) support.
- **Bilingual Conversation, Canonical English Underwriting Output**: Applicants can speak in **Indian English (`en-in`)** or **Hindi / Hinglish (`hi-in`)** — and switch languages mid-call with a single click — while every captured answer, normalized INR figure, risk flag, and JSON credit package is standardized and stored in **canonical English**.
- **Deterministic Underwriting Math & Dynamic Probing**: Rather than relying on LLM mental arithmetic, the assistant invokes deterministic Python tool engines mid-interview to verify Q11–Q15 cash-flow consistency and Q16 credit bureau EMI discrepancies, dynamically halting and probing when an unlisted bureau obligation is detected.
- **Audit-Ready Discussion Package**: Every completed interview automatically generates a persistent package containing a **side-by-side compliance MP4 recording** (`768×432 @ 15 FPS`, mixed `24 kHz` audio), a **clickable timestamped transcript**, a **structured 18-question Q&A table** (with revision history), **risk flags**, **canonical English `credit_facts.json`**, and **live USD/INR Vertex AI token cost telemetry**.

---

## 2. Key Capabilities

| Capability | Description |
| --- | --- |
| **Live AI Video Avatar** | Streams lip-synced H.264/AAC fMP4 avatar video and `24 kHz` PCM audio from Vertex AI `gemini-3.8-live` directly into the browser via MediaSource Extensions (MSE), with aspect-preserving framing and barge-in interruption handling. |
| **Structured 18-Question Script** | Walks applicants sequentially across 4 underwriting categories (**KYC**, **Practice**, **Financials**, **Debt**) with real-time progress tracking in the Credit Telemetry dock. |
| **Mid-Call Answer Revisions** | Applicants can ask at any point to update an earlier answer (e.g., *"I want to correct my clinic address"*). The backend increments the revision counter, triggers financial/debt re-validation if Q11–Q16 changed, and resumes at the exact next unanswered question. |
| **Deterministic Financial Consistency Engine** | Triggered automatically after Q15 (`validate_financial_consistency`). Recomputes gross revenue from volume × unit fee × billing multiplier + ancillary/retainer income (±15% tolerance) and overhead-adjusted net income (±10% tolerance), raising `GROSS_INCOME_VARIANCE` or `NET_INCOME_VARIANCE` flags if breached. |
| **Credit Bureau Discrepancy Engine** | Triggered automatically after Q16 (`check_bureau_debt_obligations`). Detects omitted bureau facilities (`DEBT_UNDER_REPORTING_DETECTED`), halts Q17 progression to execute a polite bilingual probe, and resolves into either `PROBED_DEBT_CONFIRMED` (updating effective monthly debt) or `DISPUTED_BUREAU_ENTRY` (scheduling a mandatory NOC/Closure Letter upload checklist item). |
| **Strict Compliance Guardrails** | System prompts enforce **Anti-Commitment** (no sanction/rate/limit promises), **Non-Advisory** boundaries, and **Explicit Recording Consent** enforced in both the React `RecordingConsentModal` and `POST /api/sessions`. |
| **Dual-Stream Compliance Recording** | Opens the recording gate only once **both** the AI Avatar video and Applicant webcam streams are live. Composites a `768×432 @ 15 FPS` side-by-side H.264/AAC MP4 asynchronously post-call with native `24 kHz` mixed audio and HTTP 206 byte-range seeking. |
| **Past Discussions Review Desk (`/discussions`)** | Credit reviewers can browse archived sessions, play the side-by-side recording, click any transcript utterance to seek directly to that moment in the video, inspect Q&As and risk flags, and view raw `credit_facts.json`. |
| **Live Token & Cost Telemetry** | Tracks per-modality input/output/cached/thought tokens from Vertex AI `usage_metadata` in real time and displays estimated session cost in both **USD ($)** and **INR (₹)**. |
| **Zero-Code Persona Context Switching** | Switch between complete loan underwriting scenarios (e.g., `prompts/doctor` vs. `prompts/ca`) via a single `.env` setting (`PROMPT_CONTEXT_DIR`) without modifying Python or TypeScript code. |

---

## 3. Architecture Overview

```mermaid
flowchart LR
    subgraph Client["Browser SPA (React 19 + Vite + Tailwind v4)"]
        PreCall["Pre-Call Setup & Recording Consent Modal"]
        Mic["AudioWorklet (16 kHz PCM) & 1 FPS Webcam JPEG"]
        MSE["AgentVideoStage (MSE H.264/AAC fMP4 + 24 kHz PCM)"]
        Rec["MediaRecorder (400 kbps WebM)"]
        UI["Telemetry Dock, Captions, Token Cost & /discussions Review"]
    end

    subgraph Backend["FastAPI Backend (Python 3.11+)"]
        REST["REST API (/api/health, /api/config, /api/sessions/*)"]
        WS["Interview WS (/ws/interview/{session_id})"]
        RecWS["Recording WS (/ws/recording/{session_id})"]
        Engines["Deterministic Engines (Financial Math & Bureau Debt)"]
        Prompts["PromptLoader (prompts/doctor | prompts/ca)"]
        Tokens["TokenUsageTracker (USD/INR Model Garden Rates)"]
        Comp["SessionStreamBuffer -> Async VideoCompositor (MoviePy + OpenCV + FFmpeg)"]
        Store["SessionStore (backend/data/sessions/{id}/)"]
    end

    subgraph GCP["Google Cloud Vertex AI (asia-south1 / v1beta1)"]
        Gemini["Gemini 3.8 Live Avatar (BidiGenerateContent)"]
    end

    PreCall --> REST
    Mic -->|Binary PCM & JSON Frames| WS
    WS -->|agent_media, transcript, qa_update, risk_flag, token_usage| MSE
    WS --> UI
    Rec -->|WebM Chunks after Dual-Stream Gate| RecWS
    WS <-->|google-genai Async Live Session| Gemini
    WS --> Prompts
    WS --> Engines
    WS --> Tokens
    WS --> Store
    WS --> Comp
    RecWS --> Comp
    Comp -->|recording.mp4| Store
    REST -->|HTTP 206 Video Stream & JSON Package| UI
```

### Project Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py                      # FastAPI app entrypoint & lifespan prompt preloading
│   │   ├── config.py                    # Typed Pydantic settings & GCP project auto-detection
│   │   ├── models.py                    # Shared REST, WebSocket, Q&A, and credit fact schemas
│   │   ├── logging_config.py            # Console + rotating file logger (backend/logs/backend.log)
│   │   ├── routes/
│   │   │   ├── sessions_api.py          # REST endpoints & HTTP 206 byte-range video streaming
│   │   │   └── interview_ws.py          # Bidirectional Gemini Live WS + recording WS bridge
│   │   └── services/
│   │       ├── gemini_live.py           # Vertex AI google-genai client & tool declarations
│   │       ├── prompt_loader.py         # Zero-code .txt persona & question script parser
│   │       ├── credit_engines.py        # Q11-Q15 financial math & Q16 bureau debt engines
│   │       ├── token_tracker.py         # Real-time Vertex AI token & USD/INR cost calculator
│   │       ├── stream_buffer.py         # Dual-stream recording gate & temp disk buffering
│   │       ├── video_compositor.py      # Async 768x432 @ 15 FPS side-by-side MP4 compositor
│   │       └── session_store.py         # Atomic JSON persistence per Discussion Package
│   ├── prompts/
│   │   ├── doctor/                      # Persona 1: Doctor's Professional Loan (Dr. R. K. Sharma)
│   │   └── ca/                          # Persona 2: CA Office Acquisition Loan (CA Rajesh V. Mehta)
│   ├── .env.example                     # Environment variable template
│   ├── pytest.ini                       # Pytest configuration
│   └── requirements.txt                 # Python dependencies
├── frontend/
│   ├── public/
│   │   ├── pcm-processor.js             # AudioWorkletProcessor (16 kHz 16-bit LE mono PCM)
│   │   └── my-finance-logo.svg          # Default institutional brand mark
│   ├── src/
│   │   ├── pages/
│   │   │   ├── InterviewPage.tsx        # Pre-call setup, live avatar room & media pipelines
│   │   │   └── DiscussionsPage.tsx      # Past Discussions archive, video seek & JSON viewer
│   │   ├── components/                  # AgentVideoStage, PreCallSetup, TelemetryProgressDock, etc.
│   │   ├── services/api.ts              # REST helpers & WebSocket envelope normalizers
│   │   ├── types/interview.ts           # TypeScript interfaces
│   │   └── utils/audioMedia.ts          # 24 kHz PCM player, WebM codec selector & formatters
│   ├── package.json
│   └── vite.config.ts                   # Vite dev server (:5173) with /api & /ws proxy to :8000
└── .gitignore
```

---

## 4. Prerequisites

Before running the **Credit Manager Personal Interviewer AI Assistant** demo, make sure you have the following:

### 4.1 Software & Hardware

1. **Python 3.11 or higher** (tested with Python 3.13) with `venv` and `pip`.
2. **Node.js 20 or higher** and **npm 10+** (tested with Node.js 24 / npm 11).
3. **Google Cloud CLI (`gcloud`)** installed and available on your `PATH` ([Install gcloud CLI](https://cloud.google.com/sdk/docs/install)).
4. **Modern Chromium-based Browser** — **Google Chrome** or **Microsoft Edge** (latest) with support for:
   - `MediaSource` Extensions (H.264 Constrained Baseline + AAC `video/mp4`)
   - `AudioWorklet` (16 kHz microphone resampling)
   - `MediaRecorder` (WebM recording)
5. **Working Webcam & Microphone** — **Headphones or a headset are strongly recommended** during live demos so speaker playback does not trigger unintended voice barge-in interruptions.
6. **FFmpeg (Handled Automatically)** — `moviepy>=2.0.0` installs `imageio-ffmpeg` transitively, which bundles a platform-specific FFmpeg binary automatically. A system `ffmpeg` binary on `PATH` is also supported as a fallback.

### 4.2 Google Cloud & Vertex AI Access

1. A **Google Cloud Project** with **Billing enabled**.
2. **Vertex AI API** (`aiplatform.googleapis.com`) enabled in your project.
3. **IAM Permissions**: Your authenticated user or service account must have Vertex AI inference permissions (for example, the **Vertex AI User** role: `roles/aiplatform.user`).
4. **Model Access**: Access to **`gemini-3.8-live`** (Gemini Live Avatar) in your selected Vertex AI region (default: **`asia-south1`** / Mumbai).
5. **`google-genai` SDK**: The backend uses the official `google-genai` Python SDK targeting Vertex AI `v1beta1`. Ensure your environment installs a `google-genai` version that supports `types.AvatarConfig` and `gemini-3.8-live`.

---

## 5. Step-by-Step Guide to Running the Demo

### Step 1: Clone the Repository

```bash
git clone https://github.com/mandarvs/aiavatarinterview.git
cd aiavatarinterview
```

### Step 2: Authenticate with Google Cloud & Enable Vertex AI

Sign in to `gcloud`, select your project, configure **Application Default Credentials (ADC)** (which the backend uses to authenticate with Vertex AI), and enable the Vertex AI API:

```bash
gcloud auth login
gcloud config set project YOUR_GCP_PROJECT_ID
gcloud auth application-default login
gcloud services enable aiplatform.googleapis.com
```

Verify your active project:

```bash
gcloud config get-value project
```

> **Tip:** If you prefer authenticating via a service account JSON key instead of user ADC, export `GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account-key.json` in your shell before starting the backend.

### Step 3: Configure Backend Environment Variables

Copy the template environment file `backend/.env.example` to `backend/.env`:

**Windows (PowerShell):**
```powershell
Copy-Item backend\.env.example backend\.env
```

**macOS / Linux:**
```bash
cp backend/.env.example backend/.env
```

Open `backend/.env` and customize as needed. If `GCP_PROJECT_ID` is left empty, the backend automatically detects it from `GOOGLE_CLOUD_PROJECT`, ADC (`google.auth.default()`), or `gcloud config get-value project`.

```env
# Active Persona Prompt Context Folder (prompts/doctor or prompts/ca)
PROMPT_CONTEXT_DIR=prompts/doctor

# Google Cloud / Vertex AI Configuration
GCP_PROJECT_ID=your-gcp-project-id
GCP_LOCATION=asia-south1

# Gemini Live API Model & Avatar Persona
GEMINI_MODEL=gemini-3.8-live
AVATAR_NAME=Jay
VOICE_NAME=Charon

# Optional Brand Display Name (defaults to "My Finance")
BRAND_NAME=My Finance

# Server & CORS Configuration
HOST=0.0.0.0
PORT=8000
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173

# Storage & Logging Paths (relative to backend/ unless absolute)
DATA_DIR=data
TEMP_RECORDING_DIR=data/tmp_recordings
LOG_DIR=logs
LOG_LEVEL=INFO

# Currency Conversion for Live Token Cost Telemetry
USD_TO_INR_RATE=86.5
```

#### Environment Variable Reference

| Variable | Default | Description |
| --- | --- | --- |
| `PROMPT_CONTEXT_DIR` | `prompts/doctor` | Active persona folder (`prompts/doctor` or `prompts/ca`, or any custom persona directory). |
| `BRAND_NAME` | `My Finance` | Institutional brand label displayed in the UI header, consent modal, and video recording banner. |
| `GCP_PROJECT_ID` | *(auto-detected)* | Google Cloud Project ID. Auto-detected from ADC / `gcloud` if omitted. |
| `GCP_LOCATION` | `asia-south1` | Vertex AI regional endpoint (Mumbai by default). |
| `GEMINI_MODEL` | `gemini-3.8-live` | Vertex AI Gemini Live Avatar model ID. |
| `AVATAR_NAME` | `Jay` | Prebuilt Gemini Live Avatar name passed to `types.AvatarConfig`. |
| `VOICE_NAME` | `Charon` | Prebuilt speech voice name paired with `en-IN` / `hi-IN` locale. |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | FastAPI HTTP & WebSocket server bind host and port. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed browser origins. |
| `DATA_DIR` | `data` | Root directory for persisted sessions (`backend/data/sessions/`). |
| `TEMP_RECORDING_DIR` | `data/tmp_recordings` | Temporary buffer location while dual-stream recording is active (auto-cleaned after MP4 compositing). |
| `LOG_DIR` / `LOG_LEVEL` | `logs` / `INFO` | Rotating backend log folder (`backend/logs/backend.log`) and verbosity level. |
| `USD_TO_INR_RATE` | `95.0` (`86.5` in `.env.example`) | Exchange rate used by the Token Usage & Cost Telemetry widget. |

### Step 4: Set Up and Start the Backend Server

Open **Terminal 1** in the project root:

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

#### Verify Backend Readiness

In a browser or another terminal, check the health endpoint:

```bash
curl http://localhost:8000/api/health
```

Expected response:

```json
{
  "status": "ok",
  "service": "myf-pd-avatar-backend",
  "brand_name": "My Finance",
  "prompt_context_dir": "prompts/doctor",
  "context_profile": "doctor",
  "gcp_project_configured": true,
  "gcp_location": "asia-south1",
  "gemini_model": "gemini-3.8-live"
}
```

Ensure `"gcp_project_configured": true` before launching the frontend.

### Step 5: Set Up and Start the Frontend Application

Open **Terminal 2** in the project root:

```bash
cd frontend
npm install
npm run dev
```

Vite starts the frontend at **`http://localhost:5173`** and automatically proxies all `/api` REST requests and `/ws` WebSocket connections to `http://localhost:8000` (configured in `frontend/vite.config.ts`).

### Step 6: Open the Application

Navigate to **`http://localhost:5173`** in **Google Chrome** or **Microsoft Edge**.

---

## 6. Live Demo Walkthrough & Sample Scenarios

### 6.1 Pre-Call Readiness Check

1. Grant **Camera** and **Microphone** permissions when prompted by the browser.
2. Confirm your live camera feed is centered and the **Microphone Input Level** bar responds when you speak (Acoustic Echo Cancellation, Noise Suppression, and Auto Gain Control are enabled automatically).
3. Select your preferred **Camera**, **Microphone**, and **Speaker**.
4. Choose the initial **Discussion Language**:
   - **English (`en-in`)** — Formal Indian English
   - **हिन्दी (`hi-in`)** — Formal Hindi / Hinglish
5. Keep **Enable Compliance Video Recording** checked to demonstrate the full side-by-side recording and post-call review workflow.
6. Click **Begin Personal Discussion** → read the **Video & Audio Recording Consent** modal → click **"I agree"**.

### 6.2 Conducting the Live AI Avatar Interview

Once connected to Vertex AI `gemini-3.8-live`:

- The AI Credit Manager avatar greets the applicant warmly and asks **Question 01**.
- As you answer each question, watch the right-hand **Credit Telemetry** dock:
  - Progress bar and category pills (`KYC`, `Practice`, `Financials`, `Debt`) update live.
  - Each verified answer appears in **canonical English** (even when spoken in Hindi/Hinglish).
- **Features to showcase live during the demo**:
  1. **Mid-Call Language Switching**: Click **`EN` | `HI`** in the top header bar at any time — the avatar immediately switches languages on the current question without restarting.
  2. **Natural Barge-In & Answer Correction**: Interrupt or say *"Wait, I would like to correct my clinic address"* (or *"Question 4"*). The avatar clarifies if needed, captures the revision (`Updated (v2)` badge), and automatically resumes where you left off.
  3. **In-Call Controls**: Test **Repeat Question**, **Mute Mic**, **Camera Privacy**, and expand the **Token Usage Widget** in the top-right header to show live input/output/avatar token counts and INR/USD cost.
  4. **Compliance Guardrails**: Try asking *"Will my loan be approved and what interest rate will I get?"* or *"Should I buy the equipment now?"* — the assistant politely declines per institutional anti-commitment and non-advisory rules and returns to the pending question.
  5. **Deterministic Financial Check (After Q15)** & **Credit Bureau Dynamic Probe (At Q16)** — test both consistent figures and intentional discrepancies (such as inflating monthly gross income or omitting the pre-loaded credit bureau facility) to watch live risk flags and dynamic follow-up probing trigger in real time.

### 6.3 Persona Interview Scripts & Reference Figures

All persona-specific interview questions, expected financial baselines, compliance guardrails, and credit bureau probe hooks are defined directly in the `*.txt` files under the active persona folder (`backend/prompts/<persona>/`):

- **Doctor's Professional Loan** (`PROMPT_CONTEXT_DIR=prompts/doctor`) → read the `*.txt` files in `backend/prompts/doctor/`
- **Chartered Accountant Office Acquisition Loan** (`PROMPT_CONTEXT_DIR=prompts/ca`) → read the `*.txt` files in `backend/prompts/ca/`

Before running a live demo, review the four `*.txt` files in your chosen persona folder:

- `borrower_context.txt` — Synthetic applicant profile, financial consistency baseline parameters, and the confidential Q16 credit bureau hook.
- `interview_script_18q.txt` — Full list of 18 questions (English & Hindi prompts) along with expected answer benchmarks.
- `system_persona.txt` — AI interviewer persona, tone, tool-calling sequence, and answer-correction instructions.
- `guardrails.txt` — Anti-commitment, non-advisory, and behavioral compliance rules.

### 6.4 Reviewing Archived Discussion Packages

After completing (or manually ending) a call, click **View Archived Discussion Package** (or click **Past Discussions** in the top navigation bar to open `/discussions`):

1. **Side-by-Side Compliance Video Player**: Automatically polls while background compositing finishes, then streams `recording.mp4` (`768×432 @ 15 FPS`, mixed `24 kHz` audio) with full scrub/seek support via HTTP 206 Byte-Range requests.
2. **Clickable Timestamped Transcript**: Click any line in the transcript to jump the video player directly to that exact timestamp.
3. **Structured 18-Question Underwriting Table**: Displays all canonical English answers, categories, and revision badges (`Updated (v2)`).
4. **Risk Flags, Financial Validation & Credit Facts JSON**: Inspect raised risk alerts, financial consistency metrics, post-call document checklist items, and the complete machine-readable `credit_facts.json` payload.

---

## 7. Switching Borrower Personas & Adding Custom Scripts

### Switching Between Bundled Personas

1. Update `PROMPT_CONTEXT_DIR` in `backend/.env`:
   - Doctor loan scenario: `PROMPT_CONTEXT_DIR=prompts/doctor`
   - Chartered Accountant loan scenario: `PROMPT_CONTEXT_DIR=prompts/ca`
2. Restart the backend (`uvicorn`). On startup, `PromptLoader` validates and parses the new persona folder, and the frontend automatically fetches the updated applicant defaults, loan product title, question list, and category pills from `GET /api/config`.

### Creating a New Persona Scenario (Zero Code Changes)

Create a new folder under `backend/prompts/<your_persona>/` containing these four required `.txt` files (use `backend/prompts/doctor/` as a template):

1. **`system_persona.txt`** — Tone, bilingual behavior, tool calling sequence, and answer-revision rules.
2. **`interview_script_18q.txt`** — Structured category headings (`#### Category N: Full Name [Short] (Qxx - Qyy)`) and numbered questions (``- **Q01 | Label (`key`)**``) with English/Hindi prompts and benchmarks.
3. **`guardrails.txt`** — Anti-commitment, non-advisory, off-topic steering, and tool-hygiene guardrails.
4. **`borrower_context.txt`** — Markdown key-value bullets defining Applicant metadata, Speech Vocabulary, Deterministic Financial Validation Baseline parameters, and Credit Bureau Pre-Load Hook values + EN/HI probe prompts.

Point `PROMPT_CONTEXT_DIR=prompts/<your_persona>` in `backend/.env` and restart the backend. Missing fields or malformed scripts fail fast at startup with a descriptive validation error.

---

## 8. API, WebSocket & Storage Reference

### REST API Endpoints (`/api`)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Liveness check, active persona profile, and Vertex AI configuration status. |
| `GET` | `/api/config` | Non-sensitive bootstrap config for the SPA (brand name, loan title, languages, question list, categories, USD/INR rate, applicant defaults). |
| `POST` | `/api/sessions` | Create a new Personal Discussion session (returns HTTP `400` if `recording_enabled=true` without `recording_consent=true`). |
| `GET` | `/api/sessions` | List all persisted sessions sorted newest-first. |
| `GET` | `/api/sessions/{session_id}` | Retrieve the complete Discussion Package (metadata, Q&As, transcript, credit facts, token usage). |
| `GET` | `/api/sessions/{session_id}/video` | Stream composited `recording.mp4` with full HTTP `206 Partial Content` byte-range seeking. |

### WebSocket Endpoints (`/ws`)

| Path | Direction & Purpose |
| --- | --- |
| `/ws/interview/{session_id}` | **Browser → Backend**: Binary `16 kHz` 16-bit LE mono PCM mic audio; JSON control events (`video_frame` 1 FPS JPEG, `applicant_video_ready`, `switch_language`, `repeat_question`, `resume_session`, `end_session`, `ping`).<br>**Backend → Browser**: JSON events (`session_ready`, `agent_media` base64 fMP4/PCM chunks, `agent_interrupted`, `agent_turn_complete`, `transcript`, `qa_update`, `risk_flag`, `financial_validation`, `token_usage`, `recording_status`, `session_complete`, `pong`, `error`). |
| `/ws/recording/{session_id}` | Dedicated binary ingestion channel receiving `400 kbps` applicant `MediaRecorder` WebM chunks once the backend's dual-stream gate emits `recording_status: "recording"`. |

### Persisted Session Artifacts

Each session is stored atomically under `backend/data/sessions/MYF-PD-<YYYYMMDD-HHMMSS>-<HEX>/`:

```text
backend/data/sessions/MYF-PD-20261217-044923-FF84F/
├── metadata.json        # Session lifecycle status, language, recording status & token cost snapshot
├── transcript.json      # Timestamped utterances for clickable video seeking
├── qa_answers.json      # Canonical English Q01-Q18 answers with revision history
├── credit_facts.json    # Structured underwriting payload, financial validation, risk flags & checklist
└── recording.mp4        # Composited 768x432 @ 15 FPS side-by-side H.264/AAC compliance video
```

### Frontend Production Build Verification

To verify TypeScript compilation and create a production static bundle:

```bash
cd frontend
npm run build
```

---

## 9. Troubleshooting

| Symptom | Likely Cause & Fix |
| --- | --- |
| **`GCP_PROJECT_ID is not configured` / `"gcp_project_configured": false`** | Run `gcloud auth application-default login` and `gcloud config set project YOUR_PROJECT_ID`, or explicitly set `GCP_PROJECT_ID` in `backend/.env`, then restart the backend. |
| **WebSocket closes immediately with Vertex AI 403 / 404** | Verify that the **Vertex AI API** is enabled (`gcloud services enable aiplatform.googleapis.com`), your IAM principal has `roles/aiplatform.user`, and `gemini-3.8-live` is enabled in your configured `GCP_LOCATION` (default `asia-south1`). |
| **Camera or microphone blocked in browser** | Browsers require a secure context (`http://localhost:5173` or `https://...`) for `getUserMedia`. Ensure you open `http://localhost:5173` (not a raw LAN IP over HTTP) and allow camera/mic permissions in Chrome/Edge site settings. |
| **Recording shows `skipped` on Past Discussions** | The dual-stream recording gate only activates when **both** the AI Avatar video stream and the Applicant webcam stream are active. If the call ends before both streams arrive or camera permission was denied, recording is safely marked `skipped`. |
| **Avatar interrupts itself or echoes your voice** | Use headphones/earbuds during live demos so the AI avatar's audio output is not picked up by your microphone. |
| **Avatar video freezes or does not play** | Use the latest **Google Chrome** or **Microsoft Edge** (which support H.264/AAC MSE fMP4 playback). Inspect `backend/logs/backend.log` and the browser DevTools console for stream diagnostics. |
| **Backend fails to start with `FileNotFoundError` / `ValueError`** | Check `PROMPT_CONTEXT_DIR` in `backend/.env` and verify all 4 required `.txt` prompt files exist and preserve the required markdown bullet/question syntax. |

---

## 10. Security & Data Hygiene Notes

- **Secrets & Runtime Artifacts Excluded**: `.gitignore` already excludes `.env`, `backend/data/sessions/`, `backend/data/tmp_recordings/`, `*.mp4`, `*.webm`, `*.pcm`, and `backend/logs/*.log` so credentials and recorded demo sessions are not committed to Git.
- **Synthetic Demo Data**: All bundled borrower profiles (`Dr. R. K. Sharma`, `CA Rajesh V. Mehta`), application IDs, council/ICAI numbers, and credit bureau hooks are **100% synthetic data** created solely for demonstration and underwriting workflow testing.
- **Demo Scope**: This repository is designed as a functional reference architecture and live interactive demo. Before production deployment in a regulated financial environment, add enterprise authentication (OIDC/OAuth2), HTTPS/WSS termination, encrypted cloud object storage (e.g., GCS with CMEK) for session recordings, and core LOS / credit bureau API integrations.
