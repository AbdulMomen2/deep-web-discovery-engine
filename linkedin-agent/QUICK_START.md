# Quick Start Guide - Lead Intelligence Pipeline

## What You Have Now

A working 2-layer lead intelligence system that:
- ✅ Parses LinkedIn posts into structured data
- ✅ Normalizes any data source to universal schema
- ✅ Detects 20+ intent signals automatically
- ✅ Filters leads by ICP constraints
- ✅ Scores signals with recency decay
- ✅ Processes batches of profiles

## 5-Minute Test

```bash
cd linkedin-agent

# Test the pipeline with sample data
python test_pipeline.py
```

Expected output:
```
✅ TEST PASSED: Lead qualified through ICP filter
Entity Name: John Doe
ICP Match: True
Raw Intent Score: 48.00
Signals Detected: 2
Top Signal: posted_pain_point (score: 42.75)
```

## Process Real Data

### Step 1: Scrape LinkedIn Profiles

```bash
# Scrape a single profile with posts
python run.py scrape-person username --sections experience,education,posts

# Or search and scrape multiple profiles
python run.py search-and-scrape "SaaS Founder" --location "Bangladesh" --max-results 10
```

### Step 2: Process Through Pipeline

```bash
# Process all scraped profiles
python process_posts.py \
  --profile-dir output/profiles/search_term \
  --campaign-config config/campaign_example.json \
  --output-dir output/processed_leads
```

### Step 3: Review Results

```bash
# View results
cat output/processed_leads/processed_leads.json | jq '.[0]'
```

## Customize Your Campaign

Edit `config/campaign_example.json`:

### Change Target Geography
```json
{
  "icp": {
    "countries": ["Bangladesh", "India", "Pakistan"],
    "cities": ["Dhaka", "Mumbai", "Karachi"]
  }
}
```

### Change Target Roles
```json
{
  "icp": {
    "categories": [
      "Founder",
      "CEO",
      "Head of Sales",
      "VP Marketing"
    ]
  }
}
```

### Adjust Signal Weights
```json
{
  "scoring": {
    "signal_weights": {
      "posted_pain_point": {
        "weight": 50,              // Higher = more important
        "hot_window_days": 7,      // Fresh signals
        "warm_window_days": 14,
        "cold_window_days": 30     // Ignore after 30 days
      }
    }
  }
}
```

### Change Tier Thresholds
```json
{
  "scoring": {
    "tier_thresholds": {
      "T1": 70,   // Contact within 24 hours
      "T2": 40,   // Contact within this week
      "T3": 20,   // Add to nurture
      "drop": 0   // Archive
    }
  }
}
```

## Understanding the Output

### Qualified Lead Example
```json
{
  "entity": {
    "name": "John Doe",
    "type": "person",
    "category": "Founder & CEO",
    "location": {
      "country": "Bangladesh",
      "city": "Dhaka"
    }
  },
  "icp_match": true,
  "raw_intent_score": 85.5,
  "signals_scored": [
    {
      "type": "posted_pain_point",
      "value": "Struggling to find customers for our SaaS product",
      "base_weight": 45,
      "recency_multiplier": 0.95,
      "final_score": 42.75,
      "strength": "strong"
    },
    {
      "type": "asked_for_recommendation",
      "value": "Anyone have recommendations for lead generation tools?",
      "base_weight": 50,
      "recency_multiplier": 0.85,
      "final_score": 42.50,
      "strength": "strong"
    }
  ],
  "current_layer": 2,
  "should_drop": false
}
```

### Dropped Lead Example
```json
{
  "entity": {
    "name": "Jane Smith",
    "location": {
      "country": "United States"
    }
  },
  "icp_match": false,
  "icp_fail_reason": "Country 'United States' not in ICP countries ['Bangladesh']",
  "should_drop": true
}
```

## Common Use Cases

### 1. Find SaaS Founders in Bangladesh
```json
{
  "campaign_id": "saas-founders-bd",
  "icp": {
    "entity_type": "person",
    "categories": ["Founder", "CEO"],
    "countries": ["Bangladesh"]
  },
  "scoring": {
    "signal_weights": {
      "posted_pain_point": {"weight": 45},
      "hiring_signal": {"weight": 35},
      "raised_funding": {"weight": 40}
    }
  }
}
```

### 2. Find Restaurants Without Websites
```json
{
  "campaign_id": "restaurants-no-website",
  "icp": {
    "entity_type": "business",
    "categories": ["Restaurant", "Cafe"],
    "countries": ["Bangladesh"]
  },
  "scoring": {
    "signal_weights": {
      "no_website": {"weight": 45},
      "facebook_as_website": {"weight": 35},
      "high_reviews_low_rating": {"weight": 25}
    }
  }
}
```

### 3. Find Companies Hiring Sales Roles
```json
{
  "campaign_id": "hiring-sales",
  "icp": {
    "entity_type": "business",
    "categories": ["Technology", "SaaS"]
  },
  "scoring": {
    "signal_weights": {
      "posted_job_recently": {"weight": 40},
      "hiring_for_role_type": {"weight": 35},
      "rapid_headcount_growth": {"weight": 30}
    }
  }
}
```

## Signal Types Reference

### High-Value Signals (Weight 40-50)
- `asked_for_recommendation` - Actively seeking solutions
- `posted_pain_point` - Explicit problem statement
- `no_website` - Clear need (for web services)
- `raised_funding` - Budget available

### Medium-Value Signals (Weight 25-39)
- `changed_jobs` - New role, evaluation mode
- `hiring_signal` - Growing, has budget
- `announced_initiative` - New project starting
- `commented_on_competitor` - Aware of category

### Low-Value Signals (Weight 5-24)
- `posted_about_topic` - General interest
- `follows_competitor` - Passive awareness
- `follows_influencer` - In the ecosystem

## Recency Matters

Same signal, different ages:

| Signal | Age | Multiplier | Final Score |
|--------|-----|------------|-------------|
| posted_pain_point (weight: 45) | 2 days | 0.95x | 42.75 |
| posted_pain_point (weight: 45) | 14 days | 0.70x | 31.50 |
| posted_pain_point (weight: 45) | 30 days | 0.40x | 18.00 |
| posted_pain_point (weight: 45) | 60 days | 0.15x | 6.75 |

**Key insight**: A 2-day-old signal is worth 6.3x more than a 60-day-old one!

## Next Steps

### Complete the Pipeline (Layers 3-5)

The system is ready for AI agents to be added:

1. **Layer 3: Intent Qualifier** - AI decides final tier
2. **Layer 4: Psychological Profiler** - Analyzes communication style
3. **Layer 5: Outreach Writer** - Writes personalized messages

See `IMPLEMENTATION_SUMMARY.md` for implementation guide.

### Scale to 1000+ Leads

```bash
# Use bulk processing
python run.py bulk-search-and-scrape \
  --queries queries.json \
  --concurrent \
  --target-leads 1000
```

### Integrate with CRM

```python
from agent.graph import process_lead

# Process lead
result = await process_lead(raw_data, source_type, campaign_config)

# Export to CRM
if result["icp_match"] and result["raw_intent_score"] > 70:
    crm.create_lead({
        "name": result["entity"]["name"],
        "score": result["raw_intent_score"],
        "signals": result["signals_scored"]
    })
```

## Troubleshooting

### No signals detected
- Check if posts are being extracted: `extract_posts_from_profile_raw()`
- Verify post text contains signal keywords
- Check campaign config signal weights

### All leads dropped
- Review ICP constraints in campaign config
- Check if geography/role matches your data
- Lower tier thresholds temporarily for testing

### Low intent scores
- Increase signal weights for relevant signals
- Check recency windows (signals may be too old)
- Verify signals are being detected correctly

## Documentation

- `PIPELINE_README.md` - Full system documentation
- `ARCHITECTURE.md` - Visual architecture diagrams
- `IMPLEMENTATION_SUMMARY.md` - Implementation details
- `lead-agent-system (1).md` - Complete specification

## Support

For issues or questions:
1. Check the documentation files above
2. Review the example campaign config
3. Run the test script to verify setup
4. Check logs for detailed error messages

## What's Working vs. What's Coming

### ✅ Working Now (Layers 1-2)
- Data normalization
- Signal detection
- ICP filtering
- Signal scoring
- Post parsing
- Batch processing

### ⏳ Coming Soon (Layers 3-5)
- AI intent qualification
- Psychological profiling
- Outreach message writing
- Automated sending
- A/B testing
- CRM integration

**Current Status**: Foundation complete, ready for AI layers!
