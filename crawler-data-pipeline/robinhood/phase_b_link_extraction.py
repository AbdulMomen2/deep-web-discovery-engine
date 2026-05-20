import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import Optional, List
from pydantic import BaseModel, Field
import warnings

# Suppress SSL warnings
warnings.filterwarnings("ignore")


class PhaseBResults(BaseModel):
    """Model to hold the results of Phase B - extracted links from homepage"""
    about_url: Optional[str] = None
    contact_url: Optional[str] = None
    services_url: Optional[str] = None
    social_links: List[str] = Field(default_factory=list)


class PhaseBLinkExtractor:
    """
    Phase B: Homepage Link Extraction
    Extracts About, Contact, Services pages and Social Media links from a company homepage
    """
    
    # Regex for Social Media (Handles standard profiles, excludes sharing buttons)
    SOCIAL_REGEX = re.compile(
        r"(facebook\.com/(?!sharer)|linkedin\.com/(company|in)|twitter\.com|x\.com|instagram\.com|youtube\.com|pinterest\.com)", 
        re.IGNORECASE
    )
    
    # Heuristic Keywords for internal links
    KEYWORDS = {
        "about": ["about", "who-we-are", "company-profile", "our-story"],
        "contact": ["contact", "get-in-touch", "reach-us", "location"],
        "services": ["service", "product", "what-we-do", "solutions", "expertise"]
    }
    
    def __init__(self):
        """Initialize the link extractor"""
        print("✅ Phase B Link Extractor initialized.")
    
    def get_homepage_soup(self, url: str) -> Optional[BeautifulSoup]:
        """
        Fetch and parse the HTML content of a URL
        
        Args:
            url: The URL to fetch
            
        Returns:
            BeautifulSoup object or None if failed
        """
        print(f"🌐 Fetching: {url}")
        try:
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
            response = requests.get(url, timeout=15, headers=headers, verify=False)
            if response.status_code == 200:
                return BeautifulSoup(response.text, 'html.parser')
        except Exception as e:
            print(f"❌ Error fetching HTML: {e}")
        return None
    
    def extract_company_links(self, soup: BeautifulSoup, base_url: str) -> PhaseBResults:
        """
        Extract About, Contact, Services pages and Social Media links from the homepage
        
        Args:
            soup: BeautifulSoup object of the homepage
            base_url: Base URL of the website
            
        Returns:
            PhaseBResults object with extracted links
        """
        results = {"about": None, "contact": None, "services": None}
        socials = set()
        
        base_domain = urlparse(base_url).netloc
        anchors = soup.find_all('a', href=True)
        
        print(f"🧐 Scanning {len(anchors)} links...")

        for a in anchors:
            href = a['href'].strip()
            text = a.get_text().lower().strip()
            full_url = urljoin(base_url, href)
            
            # A. Match Social Links via Regex
            if self.SOCIAL_REGEX.search(full_url):
                clean_social = full_url.split('?')[0].rstrip('/')
                socials.add(clean_social)
                print(f"   🔗 Found SOCIAL: {clean_social}")
                continue

            # B. Match Internal Links via Keywords
            # Only check links belonging to the same company domain
            if urlparse(full_url).netloc == base_domain:
                for category, keys in self.KEYWORDS.items():
                    if not results[category]:  # Find the first match
                        if any(k in text or k in href.lower() for k in keys):
                            results[category] = full_url
                            print(f"   📍 Found {category.upper()}: {full_url}")

        print(f"\n✅ Extraction complete:")
        print(f"   - Found {len(socials)} social links: {list(socials)}")
        print(f"   - About: {results['about']}")
        print(f"   - Contact: {results['contact']}")
        print(f"   - Services: {results['services']}")

        return PhaseBResults(
            about_url=results["about"],
            contact_url=results["contact"],
            services_url=results["services"],
            social_links=list(socials)
        )
    
    def process_url(self, target_url: str) -> Optional[PhaseBResults]:
        """
        Complete workflow: Fetch homepage and extract all relevant links
        
        Args:
            target_url: The company homepage URL
            
        Returns:
            PhaseBResults object or None if failed
        """
        soup = self.get_homepage_soup(target_url)
        
        if soup:
            data_b = self.extract_company_links(soup, target_url)
            
            print("\n--- FINAL PHASE B OUTPUT ---")
            print(f"About Page:    {data_b.about_url}")
            print(f"Contact Page:  {data_b.contact_url}")
            print(f"Service Page:  {data_b.services_url}")
            print(f"Social Links:  {data_b.social_links}")
            
            return data_b
        else:
            print("Failed to process the URL.")
            return None


def main():
    """Main function to test Phase B with a sample URL"""
    # Change this to the result you got from Phase A
    target_url = "https://cloudly.com.bd/" 
    
    extractor = PhaseBLinkExtractor()
    results = extractor.process_url(target_url)
    
    if results:
        print("\n✅ Phase B completed successfully!")
    else:
        print("\n❌ Phase B failed!")


if __name__ == "__main__":
    main()