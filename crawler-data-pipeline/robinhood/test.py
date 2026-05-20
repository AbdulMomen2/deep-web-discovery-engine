"""
Simple direct test of social link extraction from a URL
"""
import re
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import requests
import warnings

warnings.filterwarnings("ignore")

# The regex pattern
SOCIAL_REGEX = re.compile(
    r"(facebook\.com/(?!sharer)|linkedin\.com/(company|in)|twitter\.com|x\.com|instagram\.com|youtube\.com|pinterest\.com)", 
    re.IGNORECASE
)

def test_url(url):
    print("="*80)
    print(f"Testing: {url}")
    print("="*80)
    
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        response = requests.get(url, timeout=15, headers=headers, verify=False)
        
        if response.status_code != 200:
            print(f"❌ HTTP {response.status_code}")
            return []
        
        soup = BeautifulSoup(response.text, 'html.parser')
        anchors = soup.find_all('a', href=True)
        
        print(f"✓ Found {len(anchors)} total links")
        
        socials = set()
        checked_count = 0
        
        for a in anchors:
            href = a['href'].strip()
            full_url = urljoin(url, href)
            checked_count += 1
            
            # Check if it matches social media pattern
            if SOCIAL_REGEX.search(full_url):
                clean_social = full_url.split('?')[0].rstrip('/')
                socials.add(clean_social)
                print(f"  ✅ FOUND: {clean_social}")
        
        print(f"\n✓ Checked {checked_count} links")
        print(f"✓ Found {len(socials)} social media links\n")
        
        if socials:
            print("Social Links:")
            for s in sorted(socials):
                print(f"  - {s}")
        else:
            print("⚠️  No social links found")
            print("\nFirst 10 links for manual inspection:")
            for i, a in enumerate(anchors[:10]):
                href = a.get('href', '')
                print(f"  {i+1}. {href}")
        
        return list(socials)
        
    except Exception as e:
        print(f"❌ Error: {e}")
        return []

# Test multiple URLs
test_urls = [
    "https://www.panamgroupbd.com/",
    "https://www.microsoft.com/",
    "https://www.nike.com/",
]

print("\n" + "="*80)
print("SOCIAL LINK EXTRACTION TEST")
print("="*80 + "\n")

all_results = {}
for test_url_str in test_urls:
    result = test_url(test_url_str)
    all_results[test_url_str] = result
    print()

print("\n" + "="*80)
print("SUMMARY")
print("="*80)
for url, links in all_results.items():
    print(f"\n{url}")
    print(f"  Found {len(links)} social links")
    if links:
        for link in links:
            print(f"    - {link}")