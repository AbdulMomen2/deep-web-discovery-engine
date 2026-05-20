# 🎯 Unified Lead Platform

**One API to rule them all** — Generate high-quality B2B leads from multiple sources with AI-powered intelligence. The Unified Lead Platform connects your scrapers, agents, and pipelines into a single high-performance lead generation engine.

---

## 🏗️ Architecture Diagrams

To help you understand the relationship between services, processors, and AI agents, here are the system architecture layouts:

### 1. Unified System Topology
This diagram illustrates how client requests flow into the Unified Platform API, trigger parallel scraping jobs across Google Maps, LinkedIn, and websites, and funnel into the AI agents and enrichment pipelines.

```mermaid
graph TD
    classDef client fill:#E1F5FE,stroke:#039BE5,stroke-width:2px;
    classDef controller fill:#E8F5E9,stroke:#2E7D32,stroke-width:2px;
    classDef service fill:#FFF3E0,stroke:#EF6C00,stroke-width:2px;
    classDef utility fill:#F3E5F5,stroke:#7B1FA2,stroke-width:2px;

    Client[Client / API Consumer]:::client
    API[Unified Lead Platform API]:::controller
    
    subgraph Core Scraping & MCP Layer
        LI_MCP[LinkedIn MCP Server]:::service
        GM_MCP[Google Maps MCP Server]:::service
        WS_Scraper[Website Contact Scraper]:::service
    end
    
    subgraph AI & Orchestration Layer
        LI_Agent[LinkedIn AI Agent]:::utility
        Pipe[Crawler Data Pipeline]:::utility
        Robinhood[Robinhood Enrichment]:::utility
    end

    Client -->|1. Generate Leads Request| API
    API -->|2. Search & Scrape Profiles| LI_MCP
    API -->|3. Find Local Businesses| GM_MCP
    API -->|4. Crawl for Emails/Phones| WS_Scraper
    
    LI_MCP -->|Raw Profile Data| LI_Agent
    LI_Agent -->|AI-Enriched Profiles| API
    
    GM_MCP -->|Business Leads| API
    WS_Scraper -->|Contact Signals| API
    
    API -->|Raw Merged Leads| Pipe
    Pipe -->|5. Robinhood Data Merging| Robinhood
    Robinhood -->|6. 5-Layer AI Pipeline| Pipeline[AI Intent & Scoring Pipeline]
    
    Pipeline -->|Normalized, Tiered & Personalized Leads| API
    API -->|7. Highly Qualified Leads T1/T2/T3| Client
```

---

### 2. Lead Scoring & 5-Layer Intelligence Pipeline
Once raw leads are collected, they flow through the 5-layer intelligence pipeline. This pipeline normalizes the data, detects active pain signals, calculates a dynamic Intent Score (0-100), builds a psychographic profile, and drafts highly tailored outreach copy before categorizing the lead.

```mermaid
flowchart TD
    classDef input fill:#ECEFF1,stroke:#607D8B,stroke-width:2px;
    classDef step fill:#FFFDE7,stroke:#FBC02D,stroke-width:2px;
    classDef output fill:#E0F2F1,stroke:#00796B,stroke-width:2px;

    RawData([Raw Multi-Source Data]):::input
    
    subgraph Pipeline [5-Layer Intelligence Pipeline]
        Step1[Layer 1: Normalization & Deduplication]:::step
        Step2[Layer 2: Buying Signal Detection]:::step
        Step3[Layer 3: Intent Scoring 0-100]:::step
        Step4[Layer 4: Psychographic Profiling]:::step
        Step5[Layer 5: AI Outreach Personalization]:::step
    end
    
    T1([Tier 1: Hot Leads - Score 80-100]):::output
    T2([Tier 2: Warm Leads - Score 60-79]):::output
    T3([Tier 3: Nurture Leads - Score 40-59]):::output
    Drop([Dropped Leads - Score <40]):::output

    RawData --> Step1
    Step1 -->|Merged Leads| Step2
    Step2 -->|Intent Signals| Step3
    Step3 -->|Scored Leads| Step4
    Step4 -->|Psychographic Angles| Step5
    
    Step5 --> IntentScore{Intent Score?}
    
    IntentScore -->|80-100| T1
    IntentScore -->|60-79| T2
    IntentScore -->|40-59| T3
    IntentScore -->|<40| Drop
```

---

## 📁 Meaningful Folder Index

The repository has been restructured with highly descriptive, clean folder names. Below is an index of what each folder does:

| Folder Name | Purpose / Responsibility | Key Technologies |
| :--- | :--- | :--- |
| 🌐 [**`linkedin-mcp-server`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/linkedin-mcp-server) | A Model Context Protocol (MCP) server managing authenticated, rate-limited LinkedIn scraping for profiles, company bios, and jobs using stealth stealthy fetchers. | FastMCP, Python, Playwright |
| 🧠 [**`linkedin-agent`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/linkedin-agent) | The core AI orchestrator that acts on raw LinkedIn data. Utilizes agentic workflows to analyze intent, run intelligence queries, and write dynamic copywriting hooks. | LangGraph, OpenAI, Python |
| 🗺️ [**`gmaps-mcp-server`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/gmaps-mcp-server) | Runs local business extraction jobs on Google Maps. Returns addresses, reviews, and basic contact details as an MCP Tool and REST endpoints. | FastAPI, Python, Playwright |
| 🔍 [**`website-contact-scraper`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/website-contact-scraper) | A rapid, asynchronous scraper that scans target company websites to discover "about", "contact", and "services" pages to pull verified email addresses, phone numbers, and social handles. | BeautifulSoup4, Python, HTTPX |
| 🪢 [**`crawler`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/crawler) | The integrated application housing the centralized platform dashboard, React frontend, backend service orchestrator, and individual sub-scraper instances. | React, FastAPI, Python |
| 🧪 [**`crawler-data-pipeline`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/crawler-data-pipeline) | A Jupyter Notebook-based data playground containing parsing pipelines, test scripts, and the "Robinhood" data normalization and merging algorithms. | Jupyter Notebook, Pandas |
| 📝 [**`markdown-file-viewer`**](file:///home/momen/GTRBD%20%20/Linkedin_Mcp/markdown-file-viewer) | A premium web utility designed to render, print, and navigate campaign logs, lead reports, and visual markdown documents interactively in the browser. | Vanilla HTML/CSS, JavaScript |

---

## 🚀 Quick Start

### 1. Install Dependencies
Initialize a virtual environment in the project root and install all unified dependencies:
```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install platform requirements
pip install -r unified_requirements.txt
```

### 2. Configure Environment Variables
Copy and fill out the environment configuration `.env` files in each service directory:

* **`linkedin-agent/.env`**:
  ```bash
  OPENAI_API_KEY=your_openai_key
  MCP_SERVER_URL=http://127.0.0.1:8002/mcp
  OPENAI_MODEL=gpt-4o
  OPENAI_PARSE_MODEL=gpt-4o-mini
  ```
* **`linkedin-mcp-server/.env`**:
  ```bash
  LINKEDIN_EMAIL=your_email@example.com
  LINKEDIN_PASSWORD=your_password
  ```
* **`crawler-data-pipeline/.env`**:
  ```bash
  OPENAI_API_KEY=your_openai_key
  ```

### 3. Start the Unified Platform
Launch the component terminals to bring the entire pipeline online:

* **Terminal 1: LinkedIn MCP Server**
  ```bash
  cd linkedin-mcp-server
  python -m linkedin_mcp_server
  ```
* **Terminal 2: Google Maps API & MCP**
  ```bash
  cd gmaps-mcp-server
  python api.py
  ```
* **Terminal 3: LinkedIn Agent API**
  ```bash
  cd linkedin-agent
  python -m api.main
  ```
* **Terminal 4: Unified Platform Portal**
  ```bash
  cd crawler
  python main.py
  ```

---

## 🎯 Lead Quality Tiers

The pipeline scores leads on a `0-100` scale. The platform uses this score to divide leads into distinct qualification tiers:

| Tier | Score | Description | Outreach Strategy |
| :--- | :--- | :--- | :--- |
| **🥇 T1 Hot** | `80-100` | Perfect ICP match + high-intent active pain point or recent signal | Hyper-personalized cold email + LinkedIn DM within 24h. |
| **🥈 T2 Warm** | `60-79` | Strong ICP match + moderate company signals | Multi-touch campaign with standard personalizations. |
| **🥉 T3 Nurture** | `40-59` | Standard ICP match + weak intent signals | Long-term newsletter or low-frequency automated drip sequence. |
| **❌ Dropped** | `0-39` | Outside ICP criteria or completely silent | Ignored to prevent spamming and maintain domain reputation. |

---

## 🔐 Security & Best Practices
1. **Never Commit Secrets:** Ensure `.env`, `cookies.json`, and database folders are kept out of your commits. A master `.gitignore` has been pre-configured at the project root to do this automatically.
2. **Stealth Limits:** Set reasonable limits and delays when using the LinkedIn MCP server to prevent account flagging.
3. **API Keys:** Centralize keys inside individual `.env` files rather than hardcoding them in Jupyter notebook cells.
