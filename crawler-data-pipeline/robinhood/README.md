# Company Data Extraction Pipeline

A complete Python pipeline for automatically finding company websites and extracting structured business data.

## Overview

This project converts Jupyter notebook code into a production-ready Python application with three distinct phases:

- **Phase A**: Search for and identify official company URLs
- **Phase B**: Extract internal links (About, Contact, Services) and social media links
- **Phase C**: Extract structured company data using LLM analysis

## Project Structure

```
.
├── phase_a_url_search.py          # Phase A: URL search and validation
├── phase_b_link_extraction.py     # Phase B: Homepage link extraction
├── phase_c_data_extraction.py     # Phase C: Company data extraction
├── company_data_pipeline.py       # Main orchestrator integrating all phases
├── requirements.txt               # Python dependencies
└── README.md                      # This file
```

## Installation

1. **Clone or download the project files**

2. **Install dependencies:**
```bash
pip install -r requirements.txt
```

3. **Set up environment variables:**

Create a `.env` file in the project root:
```
OPENAI_API_KEY=your_openai_api_key_here
```

## Usage

### Method 1: Using the Complete Pipeline (Recommended)

```python
from company_data_pipeline import CompanyDataPipeline

# Initialize the pipeline
pipeline = CompanyDataPipeline()

# Extract data for a single company
result = pipeline.extract_company_data("PANAM GROUP")

if result:
    phase_a, phase_b, phase_c, df = result
    print("Extraction successful!")
    print(df)
```

### Method 2: Batch Processing Multiple Companies

```python
from company_data_pipeline import CompanyDataPipeline

# List of companies to process
companies = [
    "BD Digital Scales Technology",
    "PANAM GROUP",
    "Mazumder Enterprise",
    "Bangladesh Hartland Ceramics Ltd."
]

# Initialize and run batch extraction
pipeline = CompanyDataPipeline()
combined_df = pipeline.batch_extract(companies, save_individual_files=True)

print(combined_df)
```

### Method 3: Using Individual Phases

#### Phase A Only (URL Search):
```python
from phase_a_url_search import PhaseAURLSearcher

searcher = PhaseAURLSearcher()
analysis = searcher.process_query("PANAM GROUP")

if analysis and analysis.is_root_found:
    print(f"Found URL: {analysis.root_url}")
```

#### Phase B Only (Link Extraction):
```python
from phase_b_link_extraction import PhaseBLinkExtractor

extractor = PhaseBLinkExtractor()
results = extractor.process_url("https://www.panamgroup.com/")

print(f"About: {results.about_url}")
print(f"Contact: {results.contact_url}")
print(f"Services: {results.services_url}")
print(f"Social Links: {results.social_links}")
```

#### Phase C Only (Data Extraction):
```python
from phase_c_data_extraction import PhaseCDataExtractor
from phase_b_link_extraction import PhaseBResults

# Assuming you have phase_b_results from Phase B
extractor = PhaseCDataExtractor()
company_data, df = extractor.process_company(
    root_url="https://www.panamgroup.com/",
    phase_b_results=phase_b_results,
    save_files=True
)

print(df)
```

## Output Files

The pipeline generates the following output files:

### Single Company Extraction:
- `company_extraction.json` - JSON format with all extracted data
- `company_table.csv` - CSV format with flattened data

### Batch Extraction:
- `company_<company_name>.json` - Individual JSON for each company
- `company_<company_name>.csv` - Individual CSV for each company
- `all_companies.csv` - Combined CSV with all companies

## Extracted Data Schema

The pipeline extracts the following fields:

| Field | Description |
|-------|-------------|
| company_name | Official name of the company |
| owner_name | Name of founder/CEO/owner |
| phone_number | Primary contact phone |
| email | Primary corporate email |
| founded_date | Company founding date/year |
| business_type | Business tags (B2B, B2C, SAAS, etc.) |
| location | Full physical address |
| website | Root URL of the company |
| social_links | List of social media URLs |

## Features

### Phase A Features:
- ✅ DuckDuckGo search integration
- ✅ Social media site blocking
- ✅ TF-IDF confidence scoring
- ✅ HTTP status validation
- ✅ LLM-powered URL analysis

### Phase B Features:
- ✅ Automatic About/Contact/Services page detection
- ✅ Social media link extraction
- ✅ Regex-based link filtering
- ✅ Keyword-based heuristic matching

### Phase C Features:
- ✅ HTML to Markdown conversion
- ✅ Multi-page data aggregation
- ✅ LLM-powered data extraction
- ✅ JSON and CSV output formats
- ✅ Structured Pydantic schemas

## Important Notes

### Logic Preservation
All code has been converted from Jupyter notebooks to Python modules **without changing any**:
- ✅ Logic or algorithms
- ✅ Prompts or prompt formatting
- ✅ Field names or data structures
- ✅ Processing steps or workflows

### Environment Requirements
- Python 3.8+
- OpenAI API key (for GPT-4o-mini)
- Internet connection (for web search and scraping)

### API Usage
The pipeline uses:
- **OpenAI API**: For LLM analysis in Phase A and Phase C
- **DuckDuckGo Search**: Free web search (no API key needed)

## Troubleshooting

### Common Issues:

1. **"No module named 'openai'"**
   - Run: `pip install -r requirements.txt`

2. **"OpenAI API key not found"**
   - Create a `.env` file with `OPENAI_API_KEY=your_key`

3. **SSL Certificate errors**
   - The code uses `verify=False` for requests (warnings suppressed)

4. **No results found for a company**
   - The company may not have a strong web presence
   - Try adjusting the search query format

## Running Tests

Run the main pipeline to test all phases:

```bash
python company_data_pipeline.py
```

Run individual phase tests:

```bash
python phase_a_url_search.py
python phase_b_link_extraction.py
```

## Customization

### Modify Search Blocklist:
Edit `BLOCK_LIST` in `phase_a_url_search.py`:
```python
BLOCK_LIST = [
    "facebook.com", "youtube.com", # etc.
]
```

### Adjust Link Detection Keywords:
Edit `KEYWORDS` in `phase_b_link_extraction.py`:
```python
KEYWORDS = {
    "about": ["about", "who-we-are", ...],
    "contact": ["contact", "get-in-touch", ...],
    # etc.
}
```

### Change LLM Model:
In both `phase_a_url_search.py` and `phase_c_data_extraction.py`, change:
```python
model="gpt-4o-mini"  # Change to "gpt-4" or other models
```

## License

This code was converted from Jupyter notebooks for production use while preserving all original logic and functionality.

## Support

For issues or questions about the conversion, please refer to the original notebook implementation.
