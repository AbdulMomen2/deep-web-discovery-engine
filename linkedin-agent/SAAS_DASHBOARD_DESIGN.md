# LeadRadar — SaaS Dashboard Design Guide

> A complete product design specification for the lead intelligence platform.
> Based on full backend analysis of the LinkedIn MCP agent, pipeline, and API.

---

## 1. Product Vision

**LeadRadar** is a B2B lead intelligence platform that finds, qualifies, and prepares outreach for potential customers — automatically. It combines LinkedIn scraping, Google Maps discovery, website analysis, AI signal detection, and psychological profiling into one unified workspace.

**Core promise:** we tell you who your ideal customer is. It finds them, scores their intent, and writes the first message — before you even open LinkedIn.

---

## 2. User Mental Model

The user thinks in three modes:

| Mode | Question | Dashboard Section |
|------|----------|-------------------|
| **Hunt** | Who should I talk to today? | Lead Feed, Signal Board |
| **Qualify** | Is this person worth my time? | Lead Profile, Intent Score |
| **Reach** | What do I say to them? | Outreach Studio |

Every screen should serve one of these three modes. Never mix them.

---

## 3. Information Architecture

```
LeadRadar
├── Home (Command Center)
├── Campaigns
│   ├── Campaign List
│   ├── Campaign Builder
│   └── Campaign Detail
├── Lead Feed
│   ├── All Leads
│   ├── Hot (T1)
│   ├── Warm (T2)
│   ├── Nurture (T3)
│   └── Archived
├── Lead Profile (per lead)
│   ├── Overview
│   ├── Signals
│   ├── Activity (Posts)
│   ├── Company
│   └── Outreach
├── Discovery
│   ├── LinkedIn Search
│   ├── Bulk Scrape
│   ├── Google Maps
│   └── Website Scraper
├── Outreach Studio
│   ├── Message Queue
│   ├── Templates
│   └── Sent History
├── Analytics
│   ├── Pipeline Overview
│   ├── Signal Performance
│   ├── Token Usage
│   └── Job Monitor
└── Settings
    ├── ICP Builder
    ├── Signal Weights
    ├── Integrations
    └── API Keys
```

---

## 4. Screen-by-Screen Design

---

### 4.1 Home — Command Center

**Purpose:** Give the user a single-glance answer to "what needs my attention right now?"

**Layout:** Full-width, 3-column grid at top, then a vertical feed below.

#### Top Row — 4 Stat Cards

```
┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
│  🔥 Hot Leads   │ │  📥 New Today   │ │  ✉️ Outreach    │ │  ⚡ Active Jobs  │
│      24         │ │      87         │ │  Ready: 12      │ │      3          │
│  T1 this week   │ │  scraped        │ │  Pending: 5     │ │  running        │
└─────────────────┘ └─────────────────┘ └─────────────────┘ └─────────────────┘
```

#### Middle Row — 3 Panels

**Left: Signal Activity Feed (real-time)**
- Live stream of detected signals as scraping runs
- Each item: avatar + name + signal type badge + time
- Signal types color-coded: red = pain point, orange = hiring, green = funding, blue = job change
- Clicking any item opens the Lead Profile

**Center: Intent Score Distribution (donut chart)**
- T1 (Hot ≥70): red slice
- T2 (Warm 40–69): orange slice
- T3 (Nurture 20–39): yellow slice
- Dropped (<20): gray slice
- Center shows total qualified leads
- Below chart: "vs last week" delta

**Right: Active Bulk Jobs**
- Each running job as a progress bar card
- Shows: job name, % complete, ETA, leads found so far
- Pause / Resume buttons inline
- "View Details" link

#### Bottom: Today's Hot Leads Table
- Columns: Avatar | Name | Title | Company | Top Signal | Intent Score | Tier badge | Action
- Action column: "View Profile" + "Send Message" buttons
- Sorted by intent score descending
- Max 10 rows, "See all T1 leads →" link

---

### 4.2 Campaigns

**Purpose:** Organize all scraping and qualification work around a specific ICP and product.

#### Campaign List
- Card grid layout (not table)
- Each card shows: campaign name, ICP summary, total leads, T1/T2/T3 breakdown bar, last activity, status badge (active/paused/draft)
- "New Campaign" button top right — prominent

#### Campaign Builder (multi-step wizard)

**Step 1 — Identity**
- Campaign name
- Product/service description (textarea)
- Pain angle (what problem you solve)
- Value proposition

**Step 2 — ICP Definition**
- Entity type toggle: Person / Company / Business Listing
- Role/title keywords (tag input)
- Industries (multi-select with search)
- Geography: Country → Region → City (cascading dropdowns)
- Company size range (dual slider)
- Hard constraints builder (field + operator + value rows, add/remove)

**Step 3 — Signal Weights**
- Visual table of all 25+ signal types
- Each row: signal name | description | weight slider (0–100) | hot/warm/cold window (days)
- Grouped sections: Person Signals, Company Signals, Business Listing Signals, Job Signals
- "Reset to defaults" button
- Tier threshold sliders: T1 ≥ ___, T2 ≥ ___, T3 ≥ ___

**Step 4 — Outreach Context**
- Primary channel: LinkedIn / Email / WhatsApp / Phone
- Tone guidance (textarea)
- Social proof options (add up to 5 items)
- Competitor names (tag input)
- Call to action

**Step 5 — Review & Launch**
- Summary of all settings
- "Save as Draft" or "Activate Campaign"

---

### 4.3 Lead Feed

**Purpose:** The daily working list. Where the user decides who to contact.

#### Layout
- Left sidebar: filter panel (collapsible)
- Main area: lead cards or table (toggle)

#### Filter Panel
- Campaign (multi-select)
- Intent Tier (T1 / T2 / T3 checkboxes)
- Signal Types (multi-select from all 25+ types)
- Source (LinkedIn Profile / LinkedIn Post / Google Maps / Website)
- Location (country → city)
- Company size
- Date scraped (date range picker)
- Has outreach ready (toggle)
- Contacted / Not contacted (toggle)

#### Lead Card (card view)
```
┌──────────────────────────────────────────────────────────┐
│  [Avatar]  John Doe                          [T1] 82/100 │
│            Founder & CEO · TechStartup                   │
│            📍 Dhaka, Bangladesh                          │
│                                                          │
│  🔥 Posted pain point 2 days ago                        │
│  "Struggling to find customers for our SaaS..."         │
│                                                          │
│  📊 3 signals detected  ·  12 posts analyzed            │
│                                                          │
│  [View Profile]  [Outreach Ready ✓]  [···]              │
└──────────────────────────────────────────────────────────┘
```

#### Lead Table (table view)
Columns: Select | Avatar+Name | Title | Company | Location | Top Signal | Score | Tier | Source | Scraped | Actions

Bulk actions bar (appears when rows selected):
- Export CSV
- Move to campaign
- Mark as contacted
- Archive

---

### 4.4 Lead Profile

**Purpose:** Everything about one person/company in one place. The user's research hub before reaching out.

#### Header
- Large avatar (LinkedIn photo if available)
- Name, headline, location
- Intent score ring (large, colored by tier)
- Tier badge (T1/T2/T3)
- Source badge (LinkedIn / Google Maps / Website)
- Action buttons: "Open LinkedIn" | "Send Message" | "Add to Sequence" | "Archive"

#### Tab Navigation
`Overview` · `Signals` · `Posts` · `Company` · `Outreach`

---

**Tab: Overview**

Two-column layout:

Left column — Profile Data
- About section (full text)
- Current role + company
- Experience timeline (visual, like LinkedIn)
- Education
- Skills tags
- Certifications
- Languages
- Contact info (email, phone, website — if scraped)

Right column — Intelligence Summary
- ICP match status (green checkmark or red X with reason)
- Signal summary: "3 strong signals, 2 moderate"
- Top 3 signals as highlighted cards
- Psychological profile summary (communication style, ego anchor, skepticism level)
- Recommended outreach angle (1 sentence, highlighted box)

---

**Tab: Signals**

Full signal breakdown table:
- Signal type | Evidence (quote from post/profile) | Source | Days ago | Base weight | Recency multiplier | Final score | Strength badge
- Sorted by final score
- Color-coded rows: green (strong), yellow (moderate), gray (weak)

Below table: Raw intent score + AI-calibrated intent score comparison

---

**Tab: Posts**

Post feed showing all scraped posts:
- Each post card: date, text, engagement (likes/comments/reposts), detected signals from this post (badges), sentiment badge, post type badge
- Filter by: signal type, sentiment, date range
- "Analyze this post" button → runs signal detection on demand

---

**Tab: Company**

If person is associated with a company:
- Company name, industry, size, headquarters, website
- About text
- Specialties tags
- Followers count
- Company signals (hiring, funding, growth)
- Open jobs list (if scraped)
- Recent company posts

---

**Tab: Outreach**

The money tab. Shows AI-generated outreach sequence:

```
┌─────────────────────────────────────────────────────────┐
│  DM 1 — Opener                              [Edit] [Copy]│
│  ─────────────────────────────────────────────────────  │
│  "Saw your post about finding SaaS customers.           │
│   Been there. What's your current process?"             │
│                                                         │
│  Channel: LinkedIn  ·  Max 35 words  ·  Tone: Casual   │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  DM 2 — Follow-up                           [Edit] [Copy]│
│  ─────────────────────────────────────────────────────  │
│  "We built a system that finds founders actively        │
│   looking for solutions like yours..."                  │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  DM 3 — Backup                              [Edit] [Copy]│
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  Email — Subject + Body                     [Edit] [Copy]│
└─────────────────────────────────────────────────────────┘
```

Below messages:
- "Regenerate all" button (re-runs Layer 5 AI)
- "Regenerate with different angle" dropdown
- Psychological profile used (collapsible): communication style, ego anchor, skepticism level, trigger event

---

### 4.5 Discovery

**Purpose:** The scraping control center. Where the user tells the system who to find.

#### Sub-section: LinkedIn Search

Form layout:
- Keywords input (with autocomplete suggestions)
- Location (country/city, or region preset dropdown: US Major Cities, EU Cities, APAC, etc.)
- Seniority levels (multi-select chips: Junior, Mid, Senior, Lead, Staff, Director, VP, C-Level)
- Max results slider
- Sections to scrape (checkboxes: experience, education, contact_info, skills, certifications, about, posts)
- Parse with AI toggle
- Save results toggle

**Query Plan Preview** (appears as user types):
- "This will generate ~240 queries"
- "Estimated leads: 2,400 (before dedup)"
- Sample queries list (first 5)

Run button → launches bulk job → redirects to Job Monitor

---

#### Sub-section: Bulk Scrape

For when you already have a list of LinkedIn URLs/usernames:

- Textarea: paste usernames or URLs (one per line)
- OR: upload CSV file
- Sections to scrape
- Concurrent toggle
- Delay between profiles slider

Shows: "X profiles detected, Y already in database (will skip)"

---

#### Sub-section: Google Maps

**This is a key differentiator.** Finds local businesses as leads.

Form:
- Business category (e.g. "restaurant", "dental clinic", "law firm")
- Location (city, radius slider)
- Filters: min reviews, max rating (to find struggling businesses), has website toggle, new listing toggle

Signal preview: shows which signals will be auto-detected (no website, low rating, Facebook as website, etc.)

Results appear as a map + list split view:
- Map: pins colored by signal strength
- List: business cards with signal badges

---

#### Sub-section: Website Scraper

For enriching leads with website data:

- Input: domain or URL
- What to extract: contact info, tech stack, pricing page, about page, job listings
- Bulk mode: paste list of domains

Results feed into the lead's Company tab.

---

### 4.6 Outreach Studio

**Purpose:** Manage the actual sending workflow.

#### Message Queue

Table of leads with outreach ready:
- Lead name | Campaign | DM1 preview | Channel | Status | Action

Status badges: Draft | Ready | Sent | Replied | Bounced

Action: "Open in LinkedIn" (deep link) | "Mark as Sent" | "Edit"

#### Templates

Library of reusable message templates:
- Template name | Campaign | Type (DM1/DM2/DM3/Email) | Last used | Performance (reply rate if tracked)
- Create from scratch or from AI-generated message

#### Sent History

Timeline of all outreach sent:
- Date | Lead | Message preview | Channel | Response status

---

### 4.7 Analytics

**Purpose:** Understand what's working and where the pipeline is spending resources.

#### Pipeline Overview

Funnel visualization (horizontal):
```
Scraped → ICP Matched → Signals Detected → T1/T2/T3 → Outreach Ready → Contacted
  8,420  →    3,210    →      2,180       →   847    →      312       →    89
```

Below funnel: conversion rates at each stage

Time series chart: leads per day (last 30 days), colored by tier

---

#### Signal Performance

Bar chart: which signal types are most common in T1 leads
Table: signal type | count | avg final score | % of T1 leads

Insight cards:
- "Pain point posts are your strongest signal (avg score: 38)"
- "Hiring signals have low recency — most are 30+ days old"

---

#### Token Usage

Real-time token budget dashboard:
- Gauge: used / budget (colored: green → yellow → red)
- Cost today / this week / this month
- Breakdown by model (gpt-4o-mini, gpt-4o)
- Breakdown by purpose (parse_person, parse_post, detect_signals, etc.)
- Cost per lead metric
- "Reset session" button

---

#### Job Monitor

Table of all bulk jobs:
- Job ID | Campaign | Status badge | Progress bar | ETA | Leads found | Failed | Started | Actions

Status badges: Running (animated) | Done | Paused | Failed

Actions: Pause | Resume | View Failures | Retry Failed | Download Results

Clicking a job row expands:
- Query queue progress (done/total queries)
- Failed leads list with error messages
- "Retry all failed" button

---

### 4.8 Settings

#### ICP Builder
Same as Campaign Builder Step 2, but as a standalone default ICP that applies to all campaigns unless overridden.

#### Signal Weights
Same as Campaign Builder Step 3, but as global defaults.

#### Integrations
- LinkedIn MCP Server: connection status, URL, reconnect button, tool list
- OpenAI: API key (masked), model selection, budget cap input
- Google Maps API: key input, status
- Webhook: URL input for sending qualified leads to external CRM
- CSV Auto-export: toggle + folder path

#### API Keys
- Show current API key for the LeadRadar REST API
- Regenerate key button
- Usage stats per key

---

## 5. Design System

### Color Palette

| Token | Value | Usage |
|-------|-------|-------|
| `--tier-t1` | `#EF4444` (red-500) | Hot leads, T1 badge |
| `--tier-t2` | `#F97316` (orange-500) | Warm leads, T2 badge |
| `--tier-t3` | `--yellow-500` | Nurture, T3 badge |
| `--tier-drop` | `#6B7280` (gray-500) | Archived, dropped |
| `--signal-pain` | `#DC2626` (red-600) | Pain point signals |
| `--signal-hiring` | `#7C3AED` (violet-600) | Hiring signals |
| `--signal-funding` | `#059669` (emerald-600) | Funding signals |
| `--signal-job-change` | `#2563EB` (blue-600) | Job change signals |
| `--signal-competitor` | `#D97706` (amber-600) | Competitor signals |
| `--bg-primary` | `#0F172A` (slate-900) | Main background (dark mode) |
| `--bg-surface` | `#1E293B` (slate-800) | Cards, panels |
| `--bg-elevated` | `#334155` (slate-700) | Hover states, inputs |
| `--text-primary` | `#F1F5F9` | Primary text |
| `--text-secondary` | `#94A3B8` | Secondary text, labels |
| `--accent` | `#6366F1` (indigo-500) | Primary actions, links |

**Dark mode first.** The target user is a founder or sales person staring at this for hours. Dark mode reduces fatigue and looks more premium.

### Typography

- **Font:** Inter (system fallback: -apple-system)
- **Scale:** 12 / 14 / 16 / 20 / 24 / 32 / 48px
- **Weights:** 400 (body), 500 (labels), 600 (headings), 700 (stats)
- **Monospace:** JetBrains Mono — for IDs, scores, token counts

### Spacing

8px base grid. All spacing in multiples of 4px (4, 8, 12, 16, 24, 32, 48, 64).

### Component Patterns

**Intent Score Ring**
- SVG circle, stroke-dasharray animated on mount
- Color: red (T1) → orange (T2) → yellow (T3) → gray (dropped)
- Number in center, tier label below

**Signal Badge**
- Pill shape, colored by signal category
- Icon + label: 🔥 Pain Point | 💼 Job Change | 📢 Hiring | 💰 Funding
- Hover shows: evidence quote + recency

**Tier Badge**
- Solid colored pill: T1 (red), T2 (orange), T3 (yellow), Dropped (gray)
- Always uppercase

**Progress Bar (Bulk Jobs)**
- Thin bar (4px height)
- Animated shimmer while running
- Color transitions: blue → green as it completes

**Live Log Stream**
- Monospace font, small size (12px)
- Color-coded by level: INFO (gray), WARNING (yellow), ERROR (red)
- Auto-scroll to bottom
- Max height with scroll, not full page

---

## 6. Key Interaction Flows

### Flow 1: Launch a New Campaign

1. Click "New Campaign" from sidebar
2. Wizard: fill ICP → signal weights → outreach context
3. Preview query plan (instant, no API call)
4. Click "Launch" → bulk job starts
5. Redirect to Job Monitor with live progress
6. Notification when first T1 leads appear

### Flow 2: Process Today's Hot Leads

1. Open Home → see "Hot Leads" count
2. Click → filtered Lead Feed (T1 only)
3. Click a lead → Lead Profile opens
4. Review Signals tab → understand why they're hot
5. Click Outreach tab → read AI-generated DM
6. Edit if needed → click "Open in LinkedIn"
7. Send message manually → click "Mark as Sent"

### Flow 3: Bulk Scrape from LinkedIn Search

1. Discovery → LinkedIn Search
2. Enter keywords + region preset
3. See query plan preview ("240 queries, ~2,400 leads")
4. Click "Start Bulk Scrape"
5. Job Monitor shows live progress
6. Pause/resume as needed
7. When done → leads appear in Lead Feed

### Flow 4: Google Maps Lead Discovery

1. Discovery → Google Maps
2. Enter business category + city
3. Set filters (e.g. rating < 3.5, no website)
4. Click "Find Businesses"
5. Map + list view with signal badges
6. Select leads → "Add to Campaign"
7. Leads processed through pipeline → appear in Lead Feed

### Flow 5: Retry Failed Scrapes

1. Analytics → Job Monitor
2. Find job with failed leads
3. Click "View Failures" → see error list
4. Click "Retry All Failed"
5. Progress bar shows retry progress
6. Failed leads re-enter pipeline

---

## 7. Real-Time Features

The backend has SSE (Server-Sent Events) at `/logs/stream`. Use this for:

- **Live log panel** (collapsible, bottom of screen): shows pipeline activity in real time
- **Job progress updates**: bulk job cards update without page refresh
- **Signal feed on Home**: new signals appear as they're detected
- **Toast notifications**: "New T1 lead found: John Doe (score: 84)"

All real-time updates should be non-intrusive. Use a subtle slide-in animation for new items in feeds. Never interrupt the user's current action with a modal.

---

## 8. Empty States

Every empty state should tell the user exactly what to do next.

| Screen | Empty State Message | CTA |
|--------|--------------------|----|
| Lead Feed | "No leads yet. Start a campaign to find your first prospects." | "Start a Campaign" |
| T1 Leads | "No hot leads right now. Try adjusting your signal weights or ICP." | "Edit Campaign" |
| Outreach Queue | "No messages ready. Run the pipeline on your leads." | "Process Leads" |
| Job Monitor | "No jobs running. Launch a bulk search to start collecting leads." | "New Search" |
| Posts tab | "No posts scraped for this profile. Re-scrape with posts section enabled." | "Re-scrape" |

---

## 9. Navigation Structure

**Left sidebar** (fixed, collapsible to icon-only):

```
[Logo]

[Home]
[Campaigns]
[Lead Feed]  ← badge with T1 count
[Discovery]
[Outreach]
[Analytics]
[Settings]

─────────────
[MCP Status]  ← green/red dot
[Token Budget] ← mini gauge
[User Avatar]
```

The MCP status dot and token budget mini-gauge at the bottom of the sidebar give constant system health visibility without taking up screen space.

---

## 10. Mobile Considerations

The primary user is at a desktop. Mobile is secondary but should support:

- Lead Feed: read-only, swipe to archive
- Lead Profile: all tabs, read-only
- Notifications: push for new T1 leads
- Outreach: copy message to clipboard

Do not build the Discovery or Analytics sections for mobile in v1.

---

## 11. Backend API Mapping

Every UI element maps directly to an existing API endpoint:

| UI Element | API Endpoint |
|-----------|-------------|
| Home stats | `GET /leads` + `GET /db/stats` + `GET /scrape/bulk/jobs/list` |
| Live log feed | `GET /logs/stream` (SSE) |
| Lead Feed table | `GET /leads?tier=T1&limit=100` |
| Scrape single person | `POST /scrape/person` |
| Scrape people batch | `POST /scrape/people` |
| LinkedIn search | `POST /scrape/search-people` |
| Bulk job launch | `POST /scrape/bulk` |
| Bulk job status | `GET /scrape/bulk/{job_id}/status` |
| Pause job | `POST /scrape/bulk/{job_id}/pause` |
| Resume job | `POST /scrape/bulk/{job_id}/resume` |
| Retry failures | `POST /scrape/bulk/{job_id}/retry` |
| Scrape company | `POST /scrape/company` |
| Search jobs | `POST /scrape/jobs` |
| Query plan preview | `GET /query-plan/preview` |
| Region list | `GET /query-plan/regions` |
| Export CSV | `GET /export/csv` |
| Token usage | `GET /tokens/usage` |
| MCP health | `GET /health` |
| Output files | `GET /output/list` |
| Download file | `GET /output/download?path=...` |

---

## 12. V1 Scope vs Future

### V1 (Build First)
- Home command center
- Campaign builder (full wizard)
- Lead Feed with filters
- Lead Profile (all 5 tabs)
- LinkedIn Search + Bulk Scrape
- Job Monitor with pause/resume/retry
- Token usage dashboard
- Basic outreach message display

### V2 (After Validation)
- Google Maps discovery (backend normalizer exists, needs scraper)
- Website scraper integration
- Outreach Studio (message queue + sent tracking)
- Signal Performance analytics
- Layer 3–5 AI pipeline (intent qualifier, psych profiler, outreach writer — backend stubs exist)
- CRM webhook integration
- Team/multi-user support

### V3 (Scale)
- Automated sending via LinkedIn API
- Reply detection and follow-up sequencing
- A/B testing for outreach messages
- Custom signal types (user-defined)
- White-label / multi-tenant

---

## 13. Key Design Principles

1. **Score is king.** The intent score (0–100) and tier (T1/T2/T3) should be visible on every lead, everywhere. It's the primary sorting and filtering axis.

2. **Evidence over assertion.** Every signal must show its evidence — the actual quote from the post or profile that triggered it. Users won't trust a score they can't verify.

3. **One click to LinkedIn.** The user's job ends at "copy message + open LinkedIn." Make that path frictionless. Deep link directly to the person's LinkedIn profile.

4. **Real-time or nothing.** Bulk jobs run for minutes or hours. The UI must show live progress. A static "job submitted" screen is unacceptable.

5. **Token cost is always visible.** This is an AI product. Users are paying per token. Show them the cost per lead, the budget remaining, and alert them before they overspend.

6. **Dedup is invisible.** The backend deduplicates automatically. The UI should surface this as a positive: "87 scraped, 12 already in your database (skipped)" — not as an error.

7. **Failure is recoverable.** Scraping fails. LinkedIn blocks. The UI must make retrying failed leads a one-click action, not a debugging exercise.
