import json
import logging
import time
from pathlib import Path
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup

from fetcher import fetch_html
from discovery import get_social_links, find_lead_urls
from extractor import extract_leads, get_clean_main_content, extract_text_content, extract_jobs, extract_services

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

def get_domain_slug(url: str) -> str:
    return urlparse(url).netloc.replace("www.", "").replace(".", "_")

def process_single_domain(base_url: str, output_dir: Path):
    domain_slug = get_domain_slug(base_url)
    out_file = output_dir / f"{domain_slug}.json"
    
    if out_file.exists():
        log.info(f"[{domain_slug}] ✓ Skipping (already exists)")
        return

    log.info(f"[{domain_slug}] ━━━ Starting scrape ━━━")
    try:
        homepage_html = fetch_html(base_url)
        if not homepage_html:
            log.error(f"[{domain_slug}] ✖ Failed to fetch homepage")
            return

        log.info(f"[{domain_slug}] Homepage fetched ({len(homepage_html)} chars)")
        soup = BeautifulSoup(homepage_html, "html.parser")
        socials = get_social_links(soup)
        log.info(f"[{domain_slug}] Found {len(socials)} social links")
        
        target_urls_dict = find_lead_urls(soup, base_url)
        
        # Prepare structured scrape list
        urls_to_scrape = [{"url": base_url, "category": "home"}]
        for category, links in target_urls_dict.items():
            for link in links:
                if not any(d["url"] == link for d in urls_to_scrape):
                    urls_to_scrape.append({"url": link, "category": category})
        
        log.info(f"[{domain_slug}] Will scrape {len(urls_to_scrape)} pages: {[p['category'] for p in urls_to_scrape]}")

        # --- Master Data Structure ---
        master_data = {
            "domain": urlparse(base_url).netloc.replace("www.", ""),
            "main_url": base_url,
            "company_name": None,
            "social_links": socials,
            "leads": {
                "emails": set(),
                "phones": set(),
                "addresses": set()
            },
            "services_offered": set(),
            "job_openings": set(),
            "scraped_pages": []
        }

        # --- Deep Scrape ---
        for page_info in urls_to_scrape:
            page_url = page_info["url"]
            category = page_info["category"]
            
            log.info(f"[{domain_slug}] Scraping {category}: {page_url}")
            
            p_html = fetch_html(page_url) if page_url != base_url else homepage_html
            if not p_html:
                log.warning(f"[{domain_slug}] Failed to fetch {category} page")
                continue
                
            p_soup = BeautifulSoup(p_html, "html.parser")
            
            # 1. Extract Leads
            leads = extract_leads(p_soup, page_url)
            master_data["leads"]["emails"].update(leads["emails"])
            master_data["leads"]["phones"].update(leads["phones"])
            if leads["address"]: master_data["leads"]["addresses"].add(leads["address"])
            if leads["company_name"]: master_data["company_name"] = leads["company_name"]

            # 2. Extract Jobs (Only if it's a job/career page)
            if category == "job":
                jobs = extract_jobs(p_soup)
                master_data["job_openings"].update(jobs)

            # 3. Extract Services (Only if it's a service/home page)
            if category in ["service", "home"]:
                services = extract_services(p_soup)
                master_data["services_offered"].update(services)

            # 4. Extract Clean Text
            clean_soup = get_clean_main_content(p_soup)
            paragraphs = extract_text_content(clean_soup)
            
            log.info(f"[{domain_slug}] Extracted {len(paragraphs)} paragraphs from {category} page")
            
            if paragraphs:
                master_data["scraped_pages"].append({
                    "url": page_url,
                    "category": category,
                    "text_content": paragraphs
                })
            else:
                log.warning(f"[{domain_slug}] No text content extracted from {category} page")

        # Format sets to lists for JSON
        master_data["leads"]["emails"] = list(master_data["leads"]["emails"])
        master_data["leads"]["phones"] = list(master_data["leads"]["phones"])
        master_data["leads"]["addresses"] = list(master_data["leads"]["addresses"])
        master_data["services_offered"] = list(master_data["services_offered"])
        master_data["job_openings"] = list(master_data["job_openings"])

        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(master_data, f, indent=2, ensure_ascii=False)
        
        summary = (
            f"emails={len(master_data['leads']['emails'])}, "
            f"phones={len(master_data['leads']['phones'])}, "
            f"services={len(master_data['services_offered'])}, "
            f"jobs={len(master_data['job_openings'])}, "
            f"pages={len(master_data['scraped_pages'])}"
        )
        log.info(f"[{domain_slug}] ✓ Complete: {summary}")

    except Exception as e:
        log.error(f"[{domain_slug}] ✖ Fatal pipeline error: {e}")

def main():
    start_time = time.time()
    input_file = Path("urls.txt")
    output_dir = Path("output")
    output_dir.mkdir(exist_ok=True)

    if not input_file.exists():
        log.error("Missing 'urls.txt'.")
        return

    urls_to_process = [f"https://{u.strip()}" if not u.startswith("http") else u.strip() for u in input_file.read_text().splitlines() if u.strip()]

    if not urls_to_process:
        return

    log.info(f"=== Starting Lead Generation Scraper for {len(urls_to_process)} websites ===")
    
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(process_single_domain, url, output_dir): url for url in urls_to_process}
        completed = 0
        for future in as_completed(futures):
            completed += 1
            if completed % 5 == 0:
                log.info(f"--- Progress: {completed}/{len(urls_to_process)} websites processed ---")

    log.info(f"=== SCRAPE COMPLETE in {round(time.time() - start_time, 2)} seconds ===")

if __name__ == "__main__":
    main()