import pandas as pd
import json
import html2text
import requests
from bs4 import BeautifulSoup
from typing import List, Optional
from pydantic import BaseModel, Field
from openai import OpenAI
import warnings

# Suppress warnings
warnings.filterwarnings("ignore")


class CompanySchema(BaseModel):
    """Pydantic schema for company data extraction"""
    company_name: str = Field(description="Official name of the company")
    owner_name: Optional[str] = Field(description="Name of the founder, CEO, or owner")
    phone_number: Optional[str] = Field(description="Primary contact phone number")
    email: Optional[str] = Field(description="Primary corporate email address")
    founded_date: Optional[str] = Field(description="The date or year the company was founded")
    business_type: List[str] = Field(description="Tags like B2B, B2C, SAAS, RMG, etc.")
    location: Optional[str] = Field(description="Full physical address of the headquarters")
    website: str = Field(description="The root URL of the company")
    http_status: Optional[str] = Field(description="HTTP response status code of the website")
    social_links: List[str] = Field(default_factory=list, description="Links to FB, LinkedIn, Twitter, Instagram, YouTube, etc.")
    mission_vision: Optional[str] = Field(description="The company's mission and/or vision statement")
    core_values: Optional[str] = Field(description="The company's core values or guiding principles")
    url_selection_reason: Optional[str] = Field(description="The reason why this URL was selected as the official company website")


class PhaseCDataExtractor:
    """
    Phase C: Company Data Extraction
    Extracts structured company data from homepage, about, and contact pages using LLM
    """
    
    def __init__(self):
        """Initialize the data extractor"""
        self.client = OpenAI()
        print("✅ Phase C Data Extractor initialized.")
    
    def get_page_soup(self, url: str) -> Optional[BeautifulSoup]:
        """
        Fetch and parse the HTML content of a URL
        
        Args:
            url: The URL to fetch
            
        Returns:
            BeautifulSoup object or None if failed
        """
        try:
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
            response = requests.get(url, timeout=15, headers=headers, verify=False)
            if response.status_code == 200:
                return BeautifulSoup(response.text, 'html.parser')
        except Exception as e:
            print(f"❌ Error fetching {url}: {e}")
        return None
    
    def clean_html_for_llm(self, soup: BeautifulSoup) -> str:
        """
        Removes junk tags but keeps nav, footer, and main content.
        Strips all inline CSS and Scripts.
        
        Args:
            soup: BeautifulSoup object to clean
            
        Returns:
            Cleaned markdown text
        """
        # 1. Tags to completely vanish
        junk_tags = ['script', 'style',  'noscript', 'iframe', 'canvas', 'video', 'audio', 'path', 'symbol']
        for tag in soup(junk_tags):
            tag.decompose()

        # 2. Remove all attributes except 'href' (needed for links/socials)
        for tag in soup.find_all(True):
            allowed_attrs = ['href']
            attrs = dict(tag.attrs)
            for attr in attrs:
                if attr not in allowed_attrs:
                    del tag[attr]

        # 3. Use html2text to convert to structural markdown
        converter = html2text.HTML2Text()
        converter.ignore_links = False  # WE NEED LINKS for social/nav extraction
        converter.ignore_images = True
        converter.body_width = 0
        
        return converter.handle(str(soup))
    
    def extract_final_table_data(self, root_url: str, phase_b_results, url_selection_reason: str = None, http_status: str = None) -> CompanySchema:
        """
        Extract structured company data from homepage, about, and contact pages
        
        Args:
            root_url: The root URL of the company website
            phase_b_results: PhaseBResults object containing extracted links
            url_selection_reason: The reason why this URL was selected (from Phase A)
            http_status: HTTP status code from Phase A
            
        Returns:
            CompanySchema object with extracted data
        """
        # Identify which pages to visit
        pages_to_visit = {
            "Home": root_url,
            "About": phase_b_results.about_url,
            "Contact": phase_b_results.contact_url,
            "Services": phase_b_results.services_url
        }
        
        combined_markdown = ""
        
        for label, url in pages_to_visit.items():
            if url:
                print(f"🧹 Cleaning and converting {label}: {url}")
                soup = self.get_page_soup(url)
                if soup:
                    markdown = self.clean_html_for_llm(soup)
                    combined_markdown += f"\n\n--- SOURCE: {label} PAGE ---\n{markdown}"

        # Prompting the LLM with the combined "Clean" Markdown
        prompt = f"""
    Extract the company information for the table based on the provided website markdown.
    Pay close attention to the Nav and Footer for contact details.
    
    IMPORTANT INSTRUCTIONS:
    1. DO NOT extract social_links - this will be handled separately. Leave it as an empty list.
    
    2. For "mission_vision": 
       - Look for sections with headers like: "Mission", "Vision", "Our Mission", "Our Vision", "Mission Statement", "Vision Statement", "Mission & Vision"
       - Look in the About page, homepage, or services page
       - Extract the full text of mission and/or vision statements
       - If both mission and vision are present, include both
       - If you cannot find explicit mission/vision sections, look for "About Us" or "Who We Are" sections that describe the company's purpose and future goals
    
    3. For "core_values": 
       - Look for sections with headers like: "Core Values", "Our Values", "Values", "Principles", "What We Believe", "Our Principles"
       - Usually found in About page
       - Extract all listed values or principles
       - Format as a comma-separated list or short descriptive text
       - If you cannot find explicit core values, look for repeated themes about integrity, quality, sustainability, innovation, etc.

    
    
    MARKDOWN CONTENT:
    {combined_markdown[:15000]} 
    """

        completion = self.client.beta.chat.completions.parse(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a professional business data analyst. Extract data into the structured format."},
                {"role": "user", "content": prompt}
            ],
            response_format=CompanySchema
        )
        
        extracted_data = completion.choices[0].message.parsed
        
        # Override with Phase A and Phase B data (more reliable than LLM extraction)
        if url_selection_reason:
            extracted_data.url_selection_reason = url_selection_reason
        if http_status:
            extracted_data.http_status = http_status
        
        # Use Phase B's regex-extracted social links (more reliable than LLM)
        print(f"\n🔗 Receiving social links from Phase B: {phase_b_results.social_links}")
        extracted_data.social_links = phase_b_results.social_links
        print(f"✅ Final social links set: {extracted_data.social_links}")
        
        return extracted_data
    
    def save_to_files(self, company_data: CompanySchema, json_filename: str = "company_extraction.json", 
                      csv_filename: str = "company_table.csv") -> pd.DataFrame:
        """
        Save extracted company data to JSON and CSV files
        
        Args:
            company_data: CompanySchema object with extracted data
            json_filename: Name of the JSON output file
            csv_filename: Name of the CSV output file
            
        Returns:
            DataFrame with the company data
        """
        # Save to JSON
        with open(json_filename, "w") as jf:
            json.dump(company_data.model_dump(), jf, indent=4)
        
        # Save to CSV
        # We flatten lists for the CSV
        csv_dict = company_data.model_dump()
        csv_dict['business_type'] = ", ".join(csv_dict['business_type'])
        csv_dict['social_links'] = ", ".join(csv_dict['social_links'])
        
        df = pd.DataFrame([csv_dict])
        df.to_csv(csv_filename, index=False)
        
        print(f"\n🎉 SUCCESS: Data extracted and saved to {json_filename} and {csv_filename}")
        
        return df
    
    def process_company(self, root_url: str, phase_b_results, 
                       url_selection_reason: str = None,
                       http_status: str = None,
                       save_files: bool = True) -> tuple:
        """
        Complete workflow: Extract data and optionally save to files
        
        Args:
            root_url: The root URL of the company website
            phase_b_results: PhaseBResults object from Phase B
            url_selection_reason: The reason why this URL was selected (from Phase A)
            http_status: HTTP status code from Phase A
            save_files: Whether to save results to JSON and CSV
            
        Returns:
            Tuple of (CompanySchema object, DataFrame)
        """
        # Extract data
        final_output = self.extract_final_table_data(root_url, phase_b_results, url_selection_reason, http_status)
        
        # Save to files if requested
        if save_files:
            df = self.save_to_files(final_output)
        else:
            # Create DataFrame without saving
            csv_dict = final_output.model_dump()
            csv_dict['business_type'] = ", ".join(csv_dict['business_type'])
            csv_dict['social_links'] = ", ".join(csv_dict['social_links'])
            df = pd.DataFrame([csv_dict])
        
        return final_output, df


def main():
    """Main function to test Phase C (requires results from Phase A and B)"""
    # This is a placeholder - in real usage, you'd pass results from Phase A and B
    print("Phase C requires outputs from Phase A (root_url) and Phase B (link extraction)")
    print("Please use the CompanyDataPipeline class to run the complete workflow")


if __name__ == "__main__":
    main()