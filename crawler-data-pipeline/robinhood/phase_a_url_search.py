import requests
import warnings
from typing import Optional, List
from pydantic import BaseModel, Field
from openai import OpenAI
from ddgs import DDGS
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from dotenv import load_dotenv


# Load environment variables
load_dotenv()

# Suppress resource warnings
warnings.filterwarnings("ignore", category=ResourceWarning)


# Block list for social media and generic sites
BLOCK_LIST = [
    "facebook.com", "youtube.com", "twitter.com", "x.com", 
    "instagram.com", "wikipedia.org", "linkedin.com", 
    "pinterest.com", "tiktok.com"
]


class RootUrlAnalysis(BaseModel):
    """Pydantic model for LLM analysis results"""
    is_root_found: bool = Field(description="True if an official corporate root URL is identified among results.")
    root_url: Optional[str] = Field(description="The cleaned official root domain (e.g., https://company.com/)")
    reason: str = Field(description="Detailed analysis of patterns in URL, Title, and Metadata.")
    http_verification: str = Field(description="Note on the HTTP status of the chosen URL.")


class PhaseAURLSearcher:
    """
    Phase A: Company URL Search and Analysis
    Searches for official company websites and analyzes results using LLM
    """
    
    def __init__(self, block_list: List[str] = None):
        """
        Initialize the URL searcher
        
        Args:
            block_list: List of domains to exclude from search results
        """
        self.block_list = block_list or BLOCK_LIST
        self.client = OpenAI()
    
    def search_official_sites(self, query: str, max_results: int = 15) -> List[dict]:
        """
        Search for official company websites using DuckDuckGo
        
        Args:
            query: Company name to search for
            max_results: Maximum number of results to retrieve
            
        Returns:
            List of dictionaries containing title, url, metadata, and confidence score
        """
        exclusions = " ".join([f"-site:{site}" for site in self.block_list])
        final_query = f'"{query}" official website {exclusions}'
        print(f"\n🚀 Searching: {final_query}")
        valid_results = []
        
        try:
            with DDGS() as ddgs:
                response = ddgs.text(final_query, max_results=max_results)
                for r in response:
                    url = r.get("href", "").lower()
                    is_blocked = any(domain in url for domain in self.block_list)
                    if not is_blocked:
                        valid_results.append({
                            "title": r.get("title", ""),
                            "url": r.get("href", ""),
                            "metadata": r.get("body", "")
                        })
            
            if not valid_results:
                return []
            
            # Calculate confidence scores using TF-IDF
            corpus = [query]
            for r in valid_results:
                corpus.append(f"{r['title']} {r['metadata']}")
            
            vectorizer = TfidfVectorizer(stop_words='english')
            tfidf_matrix = vectorizer.fit_transform(corpus)
            scores = cosine_similarity(tfidf_matrix[0:1], tfidf_matrix[1:]).flatten()
            
            for i, score in enumerate(scores):
                valid_results[i]['confidence'] = round(float(score) * 100, 2)
            
            top_5 = sorted(valid_results, key=lambda x: x['confidence'], reverse=True)[:5]
            return top_5
            
        except Exception as e:
            print(f"Error: {e}")
            return []
    
    def check_url_status(self, url: str) -> str:
        """
        Verifies if the URL returns a 200 OK response
        
        Args:
            url: URL to check
            
        Returns:
            HTTP status code or "Connection Failed"
        """
        try:
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
            response = requests.get(url, timeout=15, headers=headers)
            return response.status_code
        except Exception:
            return "Connection Failed"
    
    def analyze_with_llm(self, query: str, results_with_status: List[dict]) -> RootUrlAnalysis:
        """
        Analyze search results using LLM to identify the official root URL
        
        Args:
            query: Original company name query
            results_with_status: List of search results with HTTP status
            
        Returns:
            RootUrlAnalysis object with LLM analysis
        """
        context = ""
        for i, res in enumerate(results_with_status, 1):
            context += (f"Result {i}:\nURL: {res['url']}\nTITLE: {res['title']}\n"
                        f"METADATA: {res['metadata']}\nHTTP STATUS: {res['http_status']}\n\n")

        prompt = f"""
    
  Analyze the following search results to determine the PRIMARY official
website for the given {query}.

Goal:
Identify the best possible FIRST-PARTY website representing the query.

CRITICAL DEFINITIONS:
- FIRST-PARTY URL: Owned or controlled by the entity itself.
- THIRD-PARTY URL: Listings, aggregators, databases, analytics platforms,
  registries, or profiles that describe the entity but are NOT owned by it.

Matching Logic:

1. Authority Class Rule (MANDATORY):
   - NEVER select third-party platforms as the final root URL.
   - Examples of third-party platforms include:
     directories, registries, analytics sites, data aggregators,
     trade intelligence platforms (e.g., Volza, TradeAtlas, ImportYeti),
     even if the URL exactly matches the entity name.
   - These sites may be used ONLY as evidence to discover
     a referenced official website.

2. Direct URL Match:
   - If the query directly matches a domain or obvious brand variation,
     select it as a strong candidate.

3. Third-Party Reference Inference (IMPORTANT):
   - If multiple independent third-party sources consistently reference
     the SAME external URL as the official website,
     that referenced URL is a valid candidate.
   - The third-party page itself must NOT be selected.

4. Content Alignment Signal:
   - Page title and metadata should reasonably align with the query.
   - Weak or missing metadata is acceptable if external references
     clearly indicate ownership.

5. URL Structure Handling:
   - URLs may be root or sub-URLs.
   - If a sub-URL is found, extract and return the ROOT domain
     unless the sub-URL is the primary resource.

6. HTTP Status Handling:
   - 200 OK = strong signal.
   - 403 Forbidden is acceptable for first-party sites.
   - Do NOT accept a third-party site regardless of HTTP status.

7. Selection Rule:
   - Prefer FIRST-PARTY domains over ALL third-party platforms,
     even if the third-party page has stronger branding signals.

8. Rejection Rule:
   - Set is_root_found = false ONLY if:
       • no first-party URL is found AND
       • no external references point to one.

Output Requirements:
- Return ONLY the first-party root URL if found.
- Provide ONE short sentence explaining WHY it was selected or rejected.
- Do NOT provide long explanations.




    
    {context}
    """

        completion = self.client.beta.chat.completions.parse(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a web forensic expert identifying official business URLs."},
                {"role": "user", "content": prompt}
            ],
            response_format=RootUrlAnalysis
        )
        return completion.choices[0].message.parsed
    
    def process_query(self, query: str) -> RootUrlAnalysis:
        """
        Complete workflow: Search, validate, and analyze a company query
        
        Args:
            query: Company name to search for
            
        Returns:
            RootUrlAnalysis object with final analysis
        """
        # Search for official sites
        top_results = self.search_official_sites(query)
        
        if not top_results:
            print(f"No results found for {query}")
            return None
        
        # Validate HTTP status
        print(f"Validating HTTP status for top {len(top_results)} results...")
        for res in top_results:
            res['http_status'] = self.check_url_status(res['url'])
        
        # Analyze with LLM
        analysis = self.analyze_with_llm(query, top_results)
        
        # Print results
        print(f"\n--- FINAL LLM ANALYSIS FOR: {query} ---")
        if analysis.is_root_found:
            print(f"✅ ROOT URL: {analysis.root_url}")
        else:
            print("❌ ROOT URL: Not Identified")
        
        print(f"📝 REASON:   {analysis.reason}")
        print(f"🌐 STATUS:   {analysis.http_verification}")
        print("-" * 50)
        
        return analysis


def main():
    """Main function to test Phase A with sample queries"""
    test_queries = [
        "BD Digital Scales Technology",
        "PANAM GROUP",
        "Mazumder Enterprise",
        "Bangladesh Hartland Ceramics Ltd.",
        "TEX STITCH CONCEPT LTD",
        "HEIFER INTERNATIONAL BANGLADESH",
        "AGENCE FRANCAISE DE DEVELOPPEMENT",
        "OPENAI"
    ]
    
    searcher = PhaseAURLSearcher()
    
    for q in test_queries:
        searcher.process_query(q)


if __name__ == "__main__":
    main()
