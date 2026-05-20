# LinkedIn Agent

A LangGraph + OpenAI agent connected to the LinkedIn MCP server, with a streaming web frontend.

```
linkedin-agent/
├── agent/
│   └── graph.py        ← LangGraph ReAct agent + MCP tool loading
├── api/
│   └── main.py         ← FastAPI backend (streaming SSE + REST)
├── frontend/
│   ├── index.html      ← Single-page chat UI
│   ├── style.css
│   └── app.js
├── run.py              ← Entry point
├── pyproject.toml
└── .env.example
```

## Setup

### 1. Install dependencies

```bash
cd linkedin-agent
pip install uv        # if you don't have it
uv sync
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env and set your OPENAI_API_KEY
```

### 3. Start the LinkedIn MCP server

The MCP server must run in **streamable-http** mode so the agent can connect to it.

```bash
# In a separate terminal, from the linkedin-mcp-server directory:
cd ../linkedin-mcp-server

# First-time login (opens a browser window):
uv run -m linkedin_mcp_server --login

# Then start the server:
uv run -m linkedin_mcp_server --transport streamable-http --port 8765
```

### 4. Start the agent

```bash
# Back in linkedin-agent/:
python run.py
```

Open **http://127.0.0.1:8000** in your browser.

## Usage

### Web UI

The frontend at `http://127.0.0.1:8000` provides a chat interface with:
- Streaming responses (tokens appear as they're generated)
- Conversation memory (multi-turn within a session)
- Sidebar showing all available LinkedIn tools
- Suggestion buttons for common queries

### REST API

```bash
# Non-streaming
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Get the profile of williamhgates"}'

# Streaming (SSE)
curl -N "http://127.0.0.1:8000/chat/stream?message=Search+for+Python+jobs+in+Berlin"

# List available tools
curl http://127.0.0.1:8000/tools
```

### Python

```python
import asyncio
from agent.graph import invoke, stream_response

# Non-streaming
reply = asyncio.run(invoke("Get the profile of williamhgates", thread_id="my-session"))
print(reply)

# Streaming
async def main():
    async for chunk in stream_response("Search for Python jobs", thread_id="my-session"):
        print(chunk, end="", flush=True)

asyncio.run(main())
```

## Available tools

The agent automatically loads all tools from the LinkedIn MCP server:

| Tool | Description |
|---|---|
| `get_person_profile` | Scrape a LinkedIn profile (experience, education, posts, etc.) |
| `search_people` | Search for people by keywords and location |
| `connect_with_person` | Send a connection request |
| `get_sidebar_profiles` | Get profile recommendations from a profile page |
| `get_company_profile` | Scrape a company page |
| `get_company_posts` | Get recent company posts |
| `search_jobs` | Search for jobs with filters |
| `get_job_details` | Get full details for a job posting |
| `get_inbox` | List recent LinkedIn messages |
| `get_conversation` | Read a specific conversation |
| `search_conversations` | Search messages by keyword |
| `send_message` | Send a message to a connection |

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | Required. Your OpenAI API key. |
| `OPENAI_MODEL` | `gpt-4o` | OpenAI model to use. |
| `MCP_SERVER_URL` | `http://127.0.0.1:8765/mcp` | URL of the LinkedIn MCP server. |
| `API_HOST` | `127.0.0.1` | Host for the agent API server. |
| `API_PORT` | `8000` | Port for the agent API server. |
