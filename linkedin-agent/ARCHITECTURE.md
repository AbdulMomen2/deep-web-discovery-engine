# Lead Intelligence Pipeline - Architecture Diagram

## System Flow

```
┌─────────────────────────────────────────────────────────────────────┐
│                         RAW DATA INPUT                               │
│  LinkedIn Profiles | Posts | Companies | Jobs | Google Maps | Custom │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    LAYER 1: NORMALIZATION                            │
│                      (Deterministic - No AI)                         │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────────┐         ┌──────────────────┐                     │
│  │  Normalizer  │────────▶│ Universal Entity │                     │
│  │    Router    │         │     Schema       │                     │
│  └──────────────┘         └──────────────────┘                     │
│         │                          │                                 │
│         ▼                          ▼                                 │
│  ┌──────────────────────────────────────┐                          │
│  │      Signal Detector                  │                          │
│  │  • Changed jobs                       │                          │
│  │  • Posted pain points                 │                          │
│  │  • Hiring signals                     │                          │
│  │  • 20+ signal types                   │                          │
│  └──────────────────────────────────────┘                          │
│                                                                       │
│  OUTPUT: Normalized Entity + Raw Signals (with recency)             │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    LAYER 2: ICP & SCORING                            │
│                      (Deterministic - No AI)                         │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────────────┐                                               │
│  │   ICP Filter     │────────┐                                      │
│  │  • Geography     │        │                                      │
│  │  • Role          │        │                                      │
│  │  • Company size  │        │                                      │
│  │  • Custom rules  │        │                                      │
│  └──────────────────┘        │                                      │
│         │                    │                                      │
│         │ PASS               │ FAIL                                 │
│         ▼                    ▼                                      │
│  ┌──────────────────┐  ┌──────────┐                               │
│  │ Signal Scorer    │  │ Archive  │                               │
│  │ • Base weight    │  └──────────┘                               │
│  │ • Recency decay  │                                              │
│  │ • Final score    │                                              │
│  └──────────────────┘                                              │
│                                                                       │
│  OUTPUT: Scored Signals + Raw Intent Score + ICP Pass/Fail          │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                  LAYER 3: INTENT QUALIFIER                           │
│                        (AI - Claude Sonnet 4)                        │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  AI Agent analyzes:                                           │  │
│  │  • Entity profile                                             │  │
│  │  • Scored signals                                             │  │
│  │  • Campaign context                                           │  │
│  │  • Signal combinations                                        │  │
│  │  • Recency patterns                                           │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                             │                                        │
│                             ▼                                        │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Outputs:                                                     │  │
│  │  • Final intent score (0-100)                                │  │
│  │  • Tier: T1 | T2 | T3 | Dropped                              │  │
│  │  • Plain-English reasoning                                   │  │
│  │  • Strongest signal                                           │  │
│  │  • Recommended outreach angle                                │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                                                                       │
│  OUTPUT: Intent Score + Tier + Reasoning + Angle                    │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                ┌────────────┼────────────┐
                │            │            │
         T1/T2  │            │ T3         │ Dropped
                ▼            ▼            ▼
         ┌──────────┐  ┌──────────┐  ┌──────────┐
         │ Layer 4  │  │ Nurture  │  │ Archive  │
         │          │  │  Queue   │  │          │
         └────┬─────┘  └──────────┘  └──────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────────────────┐
│                LAYER 4: PSYCHOLOGICAL PROFILER                       │
│                        (AI - Claude Sonnet 4)                        │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  AI Agent analyzes:                                           │  │
│  │  • Writing style & communication patterns                     │  │
│  │  • Ego anchors & identity performance                         │  │
│  │  • Current obsession/topics                                   │  │
│  │  • Skepticism level                                           │  │
│  │  • Trust triggers                                             │  │
│  │  • Optimal timing window                                      │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                             │                                        │
│                             ▼                                        │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Outputs:                                                     │  │
│  │  • Communication style profile                                │  │
│  │  • Ego anchor & archetype                                     │  │
│  │  • Current obsession                                          │  │
│  │  • Skepticism level (low/medium/high)                        │  │
│  │  • Trust trigger recommendations                              │  │
│  │  • Timing & urgency assessment                                │  │
│  │  • Specific trigger event to reference                        │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                                                                       │
│  OUTPUT: Psychological Profile + Communication Style + Triggers     │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                   LAYER 5: OUTREACH WRITER                           │
│                        (AI - Claude Sonnet 4)                        │
├─────────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  AI Agent writes:                                             │  │
│  │  • DM1: Opener (max 35 words)                                │  │
│  │  • DM2: Follow-up after reply (max 50 words)                 │  │
│  │  • DM3: Backup if no reply (max 40 words)                    │  │
│  │  • Email: Subject + Body (80-150 words)                      │  │
│  │                                                               │  │
│  │  Using:                                                       │  │
│  │  • Psychological profile                                      │  │
│  │  • Communication style                                        │  │
│  │  • Trigger event                                              │  │
│  │  • Campaign context                                           │  │
│  │  • Social proof options                                       │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                             │                                        │
│                             ▼                                        │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Outputs:                                                     │  │
│  │  • outreach_dm1 (personalized opener)                        │  │
│  │  • outreach_dm2 (follow-up)                                  │  │
│  │  • outreach_dm3 (backup)                                     │  │
│  │  • outreach_email_subject                                    │  │
│  │  • outreach_email_body                                       │  │
│  │  • outreach_channel (linkedin/email/whatsapp/phone)          │  │
│  │  • Quality checks & validation                               │  │
│  └──────────────────────────────────────────────────────────────┘  │
│                                                                       │
│  OUTPUT: Complete Outreach Sequence Ready to Send                   │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      FINAL OUTPUT                                    │
│                                                                       │
│  Fully Qualified Lead with:                                         │
│  • Normalized entity data                                           │
│  • Detected & scored signals                                        │
│  • Intent score & tier                                              │
│  • Psychological profile                                            │
│  • Personalized outreach sequence                                   │
│  • Channel recommendation                                           │
│  • Timing guidance                                                  │
│                                                                       │
│  Ready for: CRM export | Manual review | Automated sending          │
└─────────────────────────────────────────────────────────────────────┘
```

## Data Flow Example

### Input: LinkedIn Profile with Post

```json
{
  "username": "john_doe",
  "structured": {
    "name": "John Doe",
    "headline": "Founder & CEO at TechStartup",
    "location": "Dhaka, Bangladesh"
  },
  "raw": {
    "posts": "Struggling to find customers for our SaaS product..."
  }
}
```

### After Layer 1: Normalized + Signals

```json
{
  "entity": {
    "name": "John Doe",
    "type": "person",
    "category": "Founder & CEO",
    "location": {"country": "Bangladesh"}
  },
  "signals_raw": [
    {
      "type": "posted_pain_point",
      "value": "Struggling to find customers",
      "recency_days": 2
    },
    {
      "type": "changed_jobs",
      "value": "Started new role 2 months ago",
      "recency_days": 60
    }
  ]
}
```

### After Layer 2: Scored

```json
{
  "icp_match": true,
  "signals_scored": [
    {
      "type": "posted_pain_point",
      "base_weight": 45,
      "recency_multiplier": 0.95,
      "final_score": 42.75,
      "strength": "strong"
    },
    {
      "type": "changed_jobs",
      "base_weight": 35,
      "recency_multiplier": 0.15,
      "final_score": 5.25,
      "strength": "weak"
    }
  ],
  "raw_intent_score": 48.0
}
```

### After Layer 3: Qualified

```json
{
  "intent_score": 75,
  "intent_tier": "T1",
  "intent_reasoning": "Strong pain point posted 2 days ago...",
  "strongest_signal": {
    "type": "posted_pain_point",
    "why_it_matters": "Fresh, explicit pain in our product category"
  },
  "recommended_angle": "Reference the specific post about customer acquisition"
}
```

### After Layer 4: Profiled

```json
{
  "psychological_profile": {
    "communication_style": {
      "formality": "casual",
      "length_preference": "short",
      "writer_instructions": ["Use short sentences", "Be direct"]
    },
    "ego_anchor": {
      "archetype": "The Builder",
      "how_to_appeal": "Acknowledge the grind of building"
    },
    "skepticism": {
      "level": "medium",
      "outreach_implication": "Be specific, avoid hype"
    }
  }
}
```

### After Layer 5: Ready to Send

```json
{
  "outreach_dm1": "Saw your post about finding SaaS customers. Been there. What's your current process?",
  "outreach_dm2": "We built a system that finds founders actively looking for solutions like yours. 3 Dhaka founders went 0→50 conversations in month 1. Want to see how it works?",
  "outreach_dm3": "Quick question: still manually researching leads? There's a faster way.",
  "outreach_email_subject": "Re: Finding SaaS customers in Bangladesh",
  "outreach_email_body": "...",
  "outreach_channel": "linkedin"
}
```

## Component Interaction

```
┌──────────────────┐
│  Campaign Config │
│  (JSON file)     │
└────────┬─────────┘
         │
         │ Provides ICP rules,
         │ signal weights,
         │ outreach context
         │
         ▼
┌──────────────────────────────────────┐
│         LangGraph Pipeline            │
│                                       │
│  ┌────────────┐  ┌────────────┐     │
│  │  Layer 1   │→ │  Layer 2   │     │
│  │ (No AI)    │  │ (No AI)    │     │
│  └────────────┘  └────────────┘     │
│         │              │             │
│         ▼              ▼             │
│  ┌────────────┐  ┌────────────┐     │
│  │  Layer 3   │→ │  Layer 4   │     │
│  │ (AI)       │  │ (AI)       │     │
│  └────────────┘  └────────────┘     │
│         │              │             │
│         ▼              ▼             │
│  ┌────────────┐  ┌────────────┐     │
│  │  Layer 5   │→ │  Output    │     │
│  │ (AI)       │  │  Router    │     │
│  └────────────┘  └────────────┘     │
└──────────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────┐
│         Output Storage                │
│  • Qualified leads (JSON)             │
│  • Nurture queue (SQLite)             │
│  • Archive (SQLite)                   │
│  • CRM export (CSV)                   │
└──────────────────────────────────────┘
```

## Technology Stack

```
┌─────────────────────────────────────────┐
│           Application Layer              │
│  • Python 3.11+                         │
│  • LangGraph (orchestration)            │
│  • LangChain (LLM integration)          │
└─────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────┐
│              AI Layer                    │
│  • OpenAI GPT-4o-mini (parsing)         │
│  • Claude Sonnet 4 (agents)             │
│  • Token tracking & budgets             │
└─────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────┐
│            Data Layer                    │
│  • SQLite (lead store, dedup)           │
│  • JSON (output, configs)               │
│  • File system (organized folders)      │
└─────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────┐
│          Integration Layer               │
│  • LinkedIn MCP Server (scraping)       │
│  • Playwright (browser automation)      │
│  • HTTP/REST (external APIs)            │
└─────────────────────────────────────────┘
```

## Scaling Architecture

```
                    ┌──────────────┐
                    │  Job Queue   │
                    │  (SQLite)    │
                    └──────┬───────┘
                           │
              ┌────────────┼────────────┐
              │            │            │
              ▼            ▼            ▼
       ┌──────────┐ ┌──────────┐ ┌──────────┐
       │ Worker 1 │ │ Worker 2 │ │ Worker N │
       │ Pipeline │ │ Pipeline │ │ Pipeline │
       └────┬─────┘ └────┬─────┘ └────┬─────┘
            │            │            │
            └────────────┼────────────┘
                         │
                         ▼
                  ┌──────────────┐
                  │ Lead Store   │
                  │ (Dedup)      │
                  └──────┬───────┘
                         │
                         ▼
                  ┌──────────────┐
                  │   Output     │
                  │  Manager     │
                  └──────────────┘
```

For 100k+ leads:
- Multiple pipeline workers process in parallel
- Shared lead store prevents duplicates
- Job queue tracks progress
- Checkpointing allows resume after crashes
- Rate limiting prevents API bans
