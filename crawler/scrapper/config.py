import re

# Centralized User Agents (used by fetcher.py)
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
]

# Your provided detailed keywords
STRICT_PATH_KEYWORDS = {
    "about": [
        "about", "about-us", "who-we-are", "our-story", "our-company",
        "company", "company-info", "company-profile", "profile",
        "overview", "whoami", "mission", "vision", "mission-vision", "values",
        "our-mission", "our-vision", "core-values", "history", "our-history", 
        "background", "team", "our-team", "leadership", "management",
        "founders", "board-of-directors", "executive-team", "why-us", 
        "why-choose-us", "about-company", "aboutus", "about_us"
    ],
    "contact": [
        "contact", "contact-us", "get-in-touch", "reach-us", "connect", 
        "connect-with-us", "support", "help", "help-center", "helpdesk",
        "customer-support", "customer-service", "service-center", 
        "contactus", "contact_us", "enquiry", "enquiries", "inquiry", 
        "inquiries", "request-info", "request-quote", "quote", "feedback", 
        "complaint", "location", "locations", "find-us", "visit-us", "office-location"
    ],
    "service": [
        "services", "service", "solutions", "what-we-do", "capabilities",
        "offerings", "our-services", "our-solutions", "products-and-services",
        "expertise", "our-expertise", "specialties", "industries", 
        "practice-areas", "consulting", "advisory", "products", "product", 
        "features", "platform", "use-cases", "case-study", "portfolio", 
        "work", "our-work", "projects", "solutions-overview"
    ],
    "job": [
        "careers", "career", "jobs", "job", "join-us", "work-with-us",
        "hiring", "vacancies", "openings", "job-openings", "current-openings", 
        "opportunities", "employment", "apply", "apply-now", "recruitment", 
        "talent", "join-our-team", "internship", "graduate-program", 
        "trainee-program", "life-at", "career-opportunities", "job-listings",
        "we-are-hiring", "hiring-now"
    ],
}

REJECT_PATH_SEGMENTS = {
    "classified-listing", "yellow-pages", "yp-data", "yp-sc", 
    "alphabetic-subcategory", "goadurl", "privacy-policy", 
    "terms-of-use", "site-map", "advertise-with-us"
}

SOCIAL_DOMAINS = ["linkedin.com", "facebook.com", "twitter.com", "x.com", "instagram.com", "youtube.com", "github.com", "tiktok.com"]

# Extraction Regex
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"[\+]?[(]?[0-9]{1,4}[)]?[\s.\-]?[(]?[0-9]{1,4}[)]?[\s.\-]?[0-9]{3,4}[\s.\-]?[0-9]{3,6}")

SITEMAP_LOCATIONS = ["/sitemap.xml", "/sitemap_index.xml", "/sitemap-main.xml", "/robots.txt"]

# Fetcher settings
MAX_RETRIES = 2
FETCH_TIMEOUT = 30  # seconds 