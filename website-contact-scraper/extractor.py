import re
import json
import logging
from bs4 import BeautifulSoup

from config import EMAIL_RE, PHONE_RE

log = logging.getLogger(__name__)

class DeepExtractor:
    def __init__(self):
        self.false_email_extensions = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.js', '.css')

    def _extract_schema_org(self, soup: BeautifulSoup) -> dict:
        """Extracts hidden JSON-LD SEO data."""
        extracted = {"email": None, "phone": None, "address": None, "company_name": None}
        for script in soup.find_all("script", type="application/ld+json"):
            if not script.string: continue
            try:
                js_data = json.loads(script.string.strip(), strict=False)
                items = js_data if isinstance(js_data, list) else [js_data]
                for item in items:
                    if not isinstance(item, dict): continue
                    schema_type = str(item.get("@type", ""))
                    if "Organization" in schema_type or "LocalBusiness" in schema_type:
                        if item.get("email"): extracted["email"] = str(item.get("email")).split(',')[0].strip()
                        if item.get("telephone"): extracted["phone"] = str(item.get("telephone")).strip()
                        if item.get("name"): extracted["company_name"] = str(item.get("name")).strip()
                        addr = item.get("address")
                        if isinstance(addr, dict):
                            parts = [addr.get("streetAddress"), addr.get("addressLocality"), addr.get("addressRegion")]
                            extracted["address"] = ", ".join([p for p in parts if p])
                        elif isinstance(addr, str):
                            extracted["address"] = addr
            except Exception as e:
                log.debug(f"[Extractor] Schema.org parse error: {e}")
        return extracted

    def clean_dom(self, soup: BeautifulSoup) -> BeautifulSoup:
        """Removes visual noise and boilerplate HTML while preserving main content."""
        clean_soup = BeautifulSoup(str(soup), "html.parser")
        
        # Remove scripts, styles, and other non-content elements
        for tag in clean_soup(["script", "style", "noscript", "svg", "iframe", "meta", "link"]):
            tag.decompose()
        
        # Only remove header/nav/footer if they exist (some sites put content in these)
        for tag in clean_soup.find_all(["header", "nav", "footer"], recursive=False):
            tag.decompose()
            
        # Remove cookie banners and popups (but not all asides - some contain content)
        for el in clean_soup.find_all(class_=re.compile(r'(cookie|popup|modal|banner)', re.I)):
            el.decompose()
        
        remaining_text = clean_soup.get_text(strip=True)
        log.debug(f"[Extractor] Cleaned DOM: {len(remaining_text)} chars remaining")
        return clean_soup

    def extract_leads(self, soup: BeautifulSoup, url: str) -> dict:
        schema_data = self._extract_schema_org(soup)
        raw_text = soup.get_text(" ", strip=True)
        clean_soup = self.clean_dom(soup)
        
        log.debug(f"[Extractor] Processing {url} ({len(raw_text)} chars of text)")
        
        # --- Emails ---
        emails = set()
        if schema_data["email"] and "@" in schema_data["email"]: emails.add(schema_data["email"].lower())
        for e in EMAIL_RE.findall(raw_text):
            e_lower = e.lower()
            if not e_lower.endswith(self.false_email_extensions) and len(e_lower) < 50:
                emails.add(e_lower)

        # --- Phones ---
        phones = set()
        if schema_data["phone"]: phones.add(schema_data["phone"])
        for p in PHONE_RE.findall(raw_text):
            p_clean = p.strip()
            if 7 <= len(re.sub(r"\D", "", p_clean)) <= 15:
                phones.add(p_clean)

        # --- Address (Flawless NLP Logic) ---
        address = schema_data["address"] or ""
        if not address:
            addr_tag = soup.find("address")
            if addr_tag:
                address = addr_tag.get_text(" ", strip=True)
            else:
                # Iterate through all raw visible text nodes
                for text in clean_soup.stripped_strings:
                    if 15 < len(text) < 200:
                        t_lower = text.lower()
                        # Intelligence: An address usually contains a region/city AND a building/street identifier
                        has_city = any(c in t_lower for c in ['dhaka', 'bangladesh', 'chittagong', 'sylhet', 'city', 'state', 'country'])
                        has_bldg = any(b in t_lower for b in ['house', 'level', 'floor', 'road', 'rd', 'street', 'st', 'avenue', 'ave', 'block', 'sector', 'tower', 'center', 'centre', 'plaza', 'bhaban'])
                        has_num  = any(char.isdigit() for char in text)
                        
                        if has_city and (has_bldg or has_num):
                            address = text
                            break # Found the best match!

        return {
            "company_name": schema_data["company_name"],
            "emails": list(emails),
            "phones": list(phones)[:5],
            "address": address
        }

    def extract_jobs(self, soup: BeautifulSoup) -> list:
        jobs = set()
        clean_soup = self.clean_dom(soup)
        job_keywords = ['manager', 'engineer', 'executive', 'developer', 'officer', 'specialist', 'analyst', 'director', 'intern', 'architect']
        
        for el in clean_soup.find_all(['h2', 'h3', 'h4', 'a', 'li']):
            text = el.get_text(" ", strip=True)
            if 5 < len(text) < 70 and any(k in text.lower() for k in job_keywords):
                # Don't grab paragraphs that just mention managers
                if len(text.split()) < 12: 
                    jobs.add(text.title())
        return list(jobs)

    def extract_services(self, soup: BeautifulSoup) -> list:
        """Filters out Call-To-Action buttons and generic headers."""
        services = set()
        clean_soup = self.clean_dom(soup)
        
        # Words that indicate this is a CTA or Garbage, NOT a service
        noise_words = ['welcome', 'follow', 'contact', 'query', 'project', 'us', 'read more', 'learn more', 'copyright', 'all rights', 'let\'s', 'login', 'subscribe', 'submit', 'message']
        
        for el in clean_soup.find_all(['h2', 'h3', 'h4', 'li']):
            text = el.get_text(" ", strip=True)
            if 4 < len(text) < 60:
                t_lower = text.lower()
                # If it doesn't contain garbage words and isn't just a number
                if not any(noise in t_lower for noise in noise_words) and not text.isdigit():
                    services.add(text.title())
                    
        return list(services)

    def extract_text_content(self, clean_soup: BeautifulSoup) -> list[str]:
        """Ultimate Text Extraction: Looks for meaningful text blocks."""
        paragraphs = []
        
        # First try to find main content areas
        main_content = clean_soup.find(['main', 'article']) or clean_soup.find(class_=re.compile(r'(content|main|body)', re.I)) or clean_soup
        
        # Extract from paragraph tags first (most reliable)
        for p in main_content.find_all(['p', 'div'], recursive=True):
            text = p.get_text(" ", strip=True)
            # Meaningful paragraphs: > 50 chars and > 5 words
            if len(text) > 50 and len(text.split()) > 5:
                # Avoid JS code and duplicates
                if "{" not in text and "function(" not in text and text not in paragraphs:
                    paragraphs.append(text)
        
        # Fallback: if no paragraphs found, try stripped_strings
        if not paragraphs:
            for text in main_content.stripped_strings:
                if len(text) > 80 and len(text.split()) > 10:
                    if "{" not in text and "function(" not in text and text not in paragraphs:
                        paragraphs.append(text)
        
        log.debug(f"[Extractor] Found {len(paragraphs)} text paragraphs")
        return paragraphs[:8]  # Keep top 8 paragraphs

extractor = DeepExtractor()
def extract_leads(soup, url): return extractor.extract_leads(soup, url)
def get_clean_main_content(soup): return extractor.clean_dom(soup)
def extract_text_content(soup): return extractor.extract_text_content(soup)
def extract_jobs(soup): return extractor.extract_jobs(soup)
def extract_services(soup): return extractor.extract_services(soup)