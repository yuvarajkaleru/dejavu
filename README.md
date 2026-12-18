# DéjàVu 🧠
### The On-Call Engineer That Never Forgets.

**An AI-powered incident response agent that learns from past production incidents, diagnoses new alerts using long-term memory, and predicts deployment risks before they happen.**

DéjàVu is an intelligent incident management system built for a fictional fintech company, **Acme Pay**. It uses AI and Hindsight's long-term memory capabilities to help SREs and on-call engineers identify recurring failures, retrieve previously successful fixes, and prevent incidents before they impact production.

---

## 🚀 Key Features

### 🔥 1. AI Firefighter – Intelligent Incident Diagnosis
- Analyzes incoming production alerts and log messages.
- Recalls similar historical incidents using Hindsight memory.
- Identifies probable root causes based on previous failures.
- Recommends fixes backed by historical evidence.
- Displays matched incidents and estimated investigation time saved.

### 🛡️ 2. Deployment Pre-Mortem – Prevent Before You Deploy
- Evaluates proposed deployments against historical incidents.
- Identifies potentially risky configuration changes.
- Predicts possible failure scenarios.
- Provides preventive recommendations and rollback plans.
- Helps engineers make informed deployment decisions.

### 📊 3. Learned Patterns – Discover Recurring Failures
- Identifies recurring incident patterns across production history.
- Uses AI-powered memory reflection to connect related incidents.
- Groups failures based on root causes rather than simple keyword matching.
- Provides evidence for every identified pattern.

### 🧠 4. Long-Term Memory – Powered by Hindsight
- Retains historical incidents, post-mortems, and deployment information.
- Recalls relevant experiences when new alerts occur.
- Uses memory reflection to identify relationships across incidents.
- Continuously builds institutional knowledge as incidents are resolved.

### ⚖️ 5. Memory ON/OFF Comparison
- Compares AI diagnosis with and without historical memory.
- Demonstrates the impact of long-term memory on diagnosis quality.
- Displays differences in confidence and matched incidents.
- Helps measure the practical value of AI memory.

### 📜 6. Memory Timeline
- Displays historical incidents and retained memories.
- Supports replaying historical incident data.
- Provides visibility into the knowledge accumulated by the system.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    A[Frontend - HTML, CSS, JavaScript] --> B[FastAPI Backend]

    B --> C[Firefighter Agent]
    B --> D[Pre-Mortem Agent]
    B --> E[Learner Agent]

    C --> F[Memory Service]
    D --> F
    E --> F

    C --> G[Groq LLM]
    D --> G
    E --> G

    F --> H[Hindsight Memory]
    H --> I[Recall]
    H --> J[Reflect]
    H --> K[Retain]
```

### Architecture Components

| Component | Technology | Responsibility |
|---|---|---|
| Frontend | HTML, CSS, JavaScript | Interactive incident command center |
| Backend | FastAPI | REST API and application logic |
| AI Agents | Python | Diagnosis, pre-mortem, and learning |
| LLM | Groq API | AI reasoning and structured responses |
| Memory | Hindsight | Long-term memory, recall, and reflection |
| Data | JSON | Simulated production incident history |
| Deployment | Docker | Containerized application deployment |

---

## 🧠 How Hindsight Memory Works

Hindsight is the core intelligence layer of DéjàVu.

Instead of treating every alert as a new problem, the system uses three important memory operations:

| Operation | Purpose |
|---|---|
| `retain()` | Stores incidents, post-mortems, and deployment history |
| `recall()` | Retrieves relevant historical memories for new alerts |
| `reflect()` | Synthesizes information across multiple memories to identify deeper patterns |

### Memory Workflow

1. **Retain:** Historical incidents and their resolutions are stored in Hindsight.
2. **Recall:** When a new alert arrives, the system retrieves relevant past incidents.
3. **Reflect:** Hindsight analyzes multiple memories to identify recurring causes and solutions.
4. **Diagnose:** The AI agent generates an evidence-backed diagnosis.
5. **Learn:** Once an incident is resolved, its outcome is retained for future use.

### Safety-First Memory

DéjàVu also includes a safety directive:

> Never recommend restarting the ledger-db primary without explicit human approval.

This prevents historical fixes from automatically becoming potentially dangerous recommendations.

---

## 📈 Demo Results

In a measured test using a previously unseen payment-service DB connection pool exhaustion scenario:

| Metric | Memory OFF | Memory ON |
|---|---:|---:|
| Diagnosis Confidence | 0.30 | 0.86 |
| Matched Historical Incidents | 0 | 4 |
| Historical Evidence | Unavailable | Available |
| Estimated Investigation Time Saved | — | 45 minutes |

These results demonstrate how historical knowledge can improve incident diagnosis compared with an approach that relies only on the current alert.

---

## 🗂️ Project Structure

```text
dejavu/
│
├── app/
│   ├── main.py
│   ├── memory.py
│   ├── llm.py
│   ├── democache.py
│   │
│   └── agents/
│       ├── firefighter.py
│       ├── premortem.py
│       └── learner.py
│
├── static/
│   ├── index.html
│   ├── style.css
│   └── app.js
│
├── data/
│   ├── generate.py
│   ├── acme_pay.json
│   ├── demo_scenarios.json
│   └── patterns_cache.json
│
├── scripts/
│   └── seed.py
│
├── docs/
│   └── screenshots/
│
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## ⚙️ Tech Stack

- **Python** – Core application development.
- **FastAPI** – Backend API framework.
- **Groq** – Large Language Model inference.
- **Hindsight** – Long-term AI agent memory.
- **HTML5 & CSS3** – Frontend interface.
- **JavaScript** – Frontend interactions and API communication.
- **Docker** – Containerization and deployment.

---

## 🛠️ Installation & Setup

### Prerequisites

- Python 3.10+
- Git
- Docker (optional)
- Hindsight API access
- Groq API key

### 1. Clone the Repository

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd dejavu
```

### 2. Create a Virtual Environment

**Windows:**
```powershell
python -m venv .venv
.venv\Scripts\activate
```

**macOS / Linux:**
```bash
python -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create your environment file:

```bash
cp .env.example .env
```

Add your API credentials to `.env`:

```env
HINDSIGHT_API_KEY=your_hindsight_api_key
GROQ_API_KEY=your_groq_api_key
DEMO_MODE=false
```

**Important:** Never commit your actual API keys or `.env` file to GitHub.

### 5. Start the Application

```bash
python -m uvicorn app.main:app --reload
```

Open your browser:

```text
http://127.0.0.1:8000
```

### 6. Initialize Historical Memory

1. Navigate to the **Memory Timeline** tab.
2. Click **Seed all 25**.
3. Allow the system to retain the historical incident data.
4. Open the Firefighter or Pre-Mortem tab.
5. Load a demo scenario and explore the results.

---

## 🐳 Run Using Docker

Configure your `.env` file with the required API credentials.

Then execute:

```bash
docker compose up --build
```

The application will be available at:

```text
http://127.0.0.1:8000
```

---

## 🧪 Demo Dataset

DéjàVu uses a deterministic simulated dataset representing eight weeks of production activity at Acme Pay.

| Dataset Metric | Quantity |
|---|---:|
| Production Deployments | 40 |
| Resolved Incidents | 25 |
| One-off Incidents | 14 |
| Recurring Failure Patterns | 4 |
| Holdout Demo Scenarios | 4 |

### Recurring Incident Patterns

| Pattern | Description |
|---|---|
| Payment Pool Timeout | Database connection pool exhaustion |
| Cache TTL Stampede | Cache expiration causing upstream failures |
| TLS Certificate Expiry | Certificate rotation and configuration failures |
| JWT Rotation 401 | Authentication failures due to signing-key rotation |

The holdout scenarios are deliberately excluded from the seeded incident history to demonstrate whether the system can identify previously learned patterns rather than simply reproduce stored examples.

---

## 🛡️ Reliability & Demo Safety

DéjàVu includes a `DEMO_MODE` fallback mechanism for reliable demonstrations.

When enabled:

- Successful diagnosis, pre-mortem, and comparison responses are cached.
- Previously successful responses can be served when live requests fail or exceed the configured timeout.
- Cached responses are clearly marked in the interface.
- LLM response parsing includes retry and safe-fallback handling.

This helps maintain a reliable demonstration experience even when external API services experience temporary issues.

---

## 🎯 Real-World Applications

DéjàVu demonstrates how AI-powered long-term memory can improve:

- Site Reliability Engineering (SRE).
- Production incident management.
- DevOps and deployment risk assessment.
- Root cause analysis.
- Knowledge management for engineering teams.
- Automated operational intelligence.

---

## 🔮 Future Enhancements

- Integration with real monitoring platforms such as Prometheus and Grafana.
- Automated incident ingestion from alerting systems.
- Slack and Microsoft Teams notifications.
- Support for real production logs and distributed tracing.
- Advanced incident correlation and root cause analysis.
- Human-approved remediation workflows.
- Multi-team and multi-service memory management.

---

## 👥 Team

**Project:** DéjàVu – AI-Powered Incident Response Agent

**Organization:** Acme Pay (Fictional Fintech)

**Contributors:** Add team member names and GitHub profiles here.

---

## 💡 The Vision

**Don't just respond to incidents. Learn from them.**

DéjàVu transforms past production failures into actionable engineering knowledge, helping teams diagnose faster, deploy safer, and ensure that the same mistake doesn't become tomorrow's outage.

---

*Built with Python, FastAPI, Groq, and Hindsight.*