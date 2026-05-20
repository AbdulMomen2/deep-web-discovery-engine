# 🎯 Unified Lead Platform

**One API to rule them all** — Generate high-quality B2B leads from multiple sources with AI-powered intelligence.

## 🌟 What This Does

Connects **all your scrapers** into one unified system that:

1. **Searches everywhere**: LinkedIn profiles, Google Maps, company websites
2. **Deduplicates smartly**: Merges data from multiple sources into one lead
3. **Scores with AI**: Runs through 5-layer intelligence pipeline
4. **Generates outreach**: Personalized messages for each lead
5. **Returns only winners**: T1/T2/T3 qualified leads ready to contact

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Unified Lead Platform                     │
│                     (One API Endpoint)                       │
└──────────────────────┬──────────────────────────────────────┘
                       │
        ┌──────────────┼──────────────┐
        │              │              │
        ▼              ▼              ▼
┌──────────────┐ ┌──────────┐ ┌─────────────┐
│   LinkedIn   │ │  Google  │ │   Website   │
│   MCP Server │ │   Maps   │ │   Scraper   │
└──────────────┘ └──────────┘ └─────────────┘
        │              │              │
        └──────────────┼──────────────┘
                       │
                       ▼
            ┌──────────────────┐
            │  Deduplicate &   │
            │  Merge Data      │
            └──────────────────┘
                       │
                       ▼
            ┌──────────────────┐
            │  Robinhood       │
            │  Enrichment      │
            └──────────────────┘
                       │
                       ▼
            ┌──────────────────┐
            │  Intelligence    │
            │  Pipeline (AI)   │
            │  • Normalize     │
            │  • Detect Signals│
            │  • Score Intent  │
            │  • Profile Psych │
            │  • Gen Outreach  │
            └──────────────────┘
                       │
                       ▼
            ┌──────────────────┐
            │  Qualified Leads │
            │  T1 / T2 / T3    │
            └──────────────────┘
```

## 🚀 Quick Start

### 1. Install Dependencies

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install all requirements
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Create `.env` files in each component:

**linkedin-agent/.env**:
```bash
OPENAI_API_KEY=your_openai_key
MCP_SERVER_URL=http://127.0.0.1:8002/mcp
OPENAI_MODEL=gpt-4o
OPENAI_PARSE_MODEL=gpt-4o-mini
```

**linkedin-mcp-server/.env**:
```bash
# LinkedIn credentials (optional, for authenticated scraping)
LINKEDIN_EMAIL=your_email@example.com
LINKEDIN_PASSWORD=your_password
```

**crawler_pipeline/.env**:
```bash
OPENAI_API_KEY=your_openai_key
```

### 3. Start All Services

Open **4 terminals**:

**Terminal 1: LinkedIn MCP Server**
```bash
cd linkedin-mcp-server
python -m linkedin_mcp_server
```

**Terminal 2: Google Maps API**
```bash
cd map
python api.py
```

**Terminal 3: LinkedIn Agent**
```bash
cd linkedin-agent
python -m api.main
```

**Terminal 4: Unified Platform API**
```bash
cd unified_lead_platform
python -m api.server
```

### 4. Test the Platform

```bash
curl http://localhost:8080/health
```

You should see all services online:
```json
{
  "status": "healthy",
  "services": {
    "linkedin_mcp": "online",
    "google_maps": "online",
    "website_scraper": "online",
    "robinhood_pipeline": "online",
    "intelligence_pipeline": "online"
  }
}
```

## 📖 Usage Examples

### Example 1: SaaS Founders in Bangladesh

```bash
curl -X POST http://localhost:8080/generate-leads \
  -H "Content-Type: application/json" \
  -d '{
    "campaign_config": {
      "campaign_name": "SaaS Founders Dhaka",
      "icp": {
        "job_titles": ["founder", "ceo", "co-founder"],
        "industries": ["saas", "technology", "software"],
        "locations": ["Dhaka, Bangladesh"],
        "company_sizes": ["1-50", "51-200"]
      },
      "product_description": "AI-powered lead generation platform that finds qualified B2B leads",
      "pain_angle": "Struggling to find customers and close deals"
    },
    "max_leads": 50,
    "sources": ["linkedin_profile", "google_maps"],
    "quality_threshold": "t2_warm"
  }'
```

### Example 2: Restaurant Owners in Chittagong

```bash
curl -X POST http://localhost:8080/generate-leads \
  -H "Content-Type: application/json" \
  -d '{
    "campaign_config": {
      "campaign_name": "Restaurant Owners Chittagong",
      "icp": {
        "job_titles": ["owner", "manager", "proprietor"],
        "industries": ["restaurant", "food service", "hospitality"],
        "locations": ["Chittagong, Bangladesh"]
      },
      "product_description": "Restaurant management software with inventory and billing",
      "pain_angle": "Manual inventory tracking and billing errors"
    },
    "max_leads": 100,
    "sources": ["google_maps", "website_scraper"]
  }'
```

### Example 3: Real Estate Agencies

```bash
curl -X POST http://localhost:8080/generate-leads \
  -H "Content-Type: application/json" \
  -d '{
    "campaign_config": {
      "campaign_name": "Real Estate Agencies",
      "icp": {
        "job_titles": ["agent", "broker", "director"],
        "industries": ["real estate", "property"],
        "locations": ["Dhaka", "Chittagong"]
      },
      "product_description": "CRM for real estate with lead tracking",
      "pain_angle": "Losing track of leads and follow-ups"
    },
    "max_leads": 75,
    "sources": ["linkedin_profile", "google_maps", "website_scraper"]
  }'
```

## 📊 Response Format

```json
{
  "campaign_name": "SaaS Founders Dhaka",
  "total_leads": 42,
  "leads_by_tier": {
    "t1_hot": 8,
    "t2_warm": 18,
    "t3_nurture": 16
  },
  "leads": [
    {
      "lead_id": "lead_1234567890",
      "name": "James Dawson",
      "email": "james@supplyflow.io",
      "phone": "+880 1712-345678",
      "linkedin_url": "https://linkedin.com/in/jamesdawson",
      "website": "https://supplyflow.io",
      "company_name": "SupplyFlow BD",
      "title": "Founder & CEO",
      "location": "Dhaka, Bangladesh",
      "intent_score": 82,
      "quality_tier": "t1_hot",
      "signals": [
        {
          "type": "pain_point_expressed",
          "evidence": "Struggling to find customers for our SaaS",
          "strength": "strong",
          "recency_days": 2
        },
        {
          "type": "hiring_signal",
          "evidence": "Looking for a sales person",
          "strength": "strong",
          "recency_days": 5
        }
      ],
      "sources": ["linkedin_profile", "google_maps"],
      "outreach_dm1": "Saw your post about finding SaaS customers. Been there. What's your current process?",
      "outreach_email_subject": "Re: your post about B2B customer acquisition"
    }
  ],
  "processing_time_seconds": 45.3,
  "sources_used": ["linkedin_profile", "google_maps"]
}
```

## 🎯 Lead Quality Tiers

| Tier | Score | Description | Conversion Rate |
|------|-------|-------------|-----------------|
| **T1 Hot** | 80-100 | Active pain point + recent signal | 15-25% |
| **T2 Warm** | 60-79 | ICP match + moderate signals | 8-15% |
| **T3 Nurture** | 40-59 | ICP match + weak signals | 3-8% |
| **Dropped** | 0-39 | No ICP match or no signals | <3% |

## 🔧 Configuration

### Available Sources

- `linkedin_profile` — Individual profiles with posts
- `linkedin_company` — Company pages with jobs
- `linkedin_job` — Job postings
- `google_maps` — Local businesses
- `website_scraper` — Company websites
- `robinhood_pipeline` — Deep company intelligence

### ICP Parameters

```python
{
  "job_titles": ["founder", "ceo", "cto"],
  "seniority_levels": ["c-level", "director", "vp"],
  "industries": ["saas", "technology"],
  "company_sizes": ["1-50", "51-200", "201-500"],
  "locations": ["Dhaka", "Chittagong", "Sylhet"],
  "keywords": ["b2b", "enterprise", "startup"]
}
```

## 🚨 Troubleshooting

### Service Not Starting

```bash
# Check if ports are available
lsof -i :8080  # Unified Platform
lsof -i :8002  # LinkedIn MCP
lsof -i :8000  # Google Maps
lsof -i :8001  # LinkedIn Agent
```

### LinkedIn MCP Connection Failed

```bash
# Test MCP server directly
curl http://localhost:8002/mcp

# Check logs
cd linkedin-mcp-server
tail -f logs/server.log
```

### Low Lead Quality

1. **Refine ICP**: Be more specific with job titles and industries
2. **Add keywords**: Include pain point keywords in ICP
3. **Use multiple sources**: Combine LinkedIn + Google Maps for better coverage
4. **Lower threshold**: Try `t3_nurture` instead of `t1_hot`

### Rate Limiting

LinkedIn has rate limits. If you hit them:

1. **Add delays**: Increase `QUERY_DELAY_MIN` in `.env`
2. **Use multiple accounts**: Configure multiple LinkedIn accounts in MCP server
3. **Reduce max_leads**: Start with 20-30 leads per campaign

## 📈 Performance Tips

### For High Volume (1000+ leads)

```python
{
  "max_leads": 1000,
  "sources": ["linkedin_profile"],  # Start with one source
  "quality_threshold": "t2_warm"    # Focus on warm+ leads
}
```

Then run enrichment separately:
```bash
# Enrich with Google Maps data
curl -X POST http://localhost:8080/enrich-leads \
  -d '{"lead_ids": [...], "sources": ["google_maps"]}'
```

### For High Accuracy

```python
{
  "max_leads": 50,
  "sources": ["linkedin_profile", "google_maps", "website_scraper"],
  "quality_threshold": "t1_hot"
}
```

## 🔐 Security

- **Never commit `.env` files**
- **Use environment variables** for all credentials
- **Rotate LinkedIn accounts** if scraping at scale
- **Respect rate limits** to avoid bans

## 📝 License

MIT License - Use for any business purpose

## 🤝 Support

Issues? Questions? Open a GitHub issue or contact support.

---

**Built with ❤️ for high-converting B2B lead generation**
