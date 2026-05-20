
from __future__ import annotations 

import sys
import asyncio


if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import subprocess, sys, os, httpx, trafilatura
from contextlib import asynccontextmanager
from urllib.parse import urlparse
from typing import Dict, Type, Optional

from fastapi import FastAPI, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, HttpUrl, field_validator

# ── Normal Imports after install ──────────────────────────────────
from app.core.config import settings
from app.core.interfaces import SiteProfile
from app.core.logger import get_logger
from app.crawler_engine import CrawlerEngine
from app.services.browser_mgr import BrowserManager
from app.services.extractors import TrafilaturaExtractor, PlaywrightImageExtractor
from app.services.storage import LocalStorageManager
from app.services.site_profiler import OpenAISiteProfiler
from app.services.blog_parser import PlaywrightBlogParser, PlaywrightBlogFetcher
from app.services.blog_translator import GroqBlogLocalizer as GroqBlogTranslator
from app.services.summarizer import GroqSummarizer
from app.services.strategies import (
    TextOnlyStrategy, ImageOnlyStrategy,
    HybridStrategy, BlogOnlyStrategy,
)
from app.prompts.prompt_engine import GroqPromptEngine

log = get_logger("Main")

# ── 2. Schemas ──────────────────────────────────────────────────────
class CrawlRequest(BaseModel):
    url: str  # plain str — avoids Pydantic v2 HttpUrl serialization issues
    max_pages: int = 20
    mode: str = "hybrid"  # text | image | hybrid | blog
    translate: bool = False
    summarize: bool = False

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return v

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        valid = {"text", "image", "hybrid", "blog"}
        if v not in valid:
            raise ValueError(f"mode must be one of {sorted(valid)}")
        return v

class CrawlResponse(BaseModel):
    message: str
    url: str
    mode: str
    translate: bool
    model: str

# ── 3. Strategy Factory (Open/Closed Principle) ───────────────────
class StrategyFactory:
    """Handles the creation of crawling strategies based on mode."""
    
    @staticmethod
    async def get_strategy(req: CrawlRequest, storage: LocalStorageManager, profile: Optional[SiteProfile]):
        text_ext = TrafilaturaExtractor()
        img_ext = PlaywrightImageExtractor()

        if req.mode == "blog":
            translator = GroqBlogTranslator() if req.translate else None
            summarizer = GroqSummarizer() if req.summarize else None
            return BlogOnlyStrategy(
                storage=storage,
                blog_parser=PlaywrightBlogParser(),
                blog_fetcher=PlaywrightBlogFetcher(),
                prompt_engine=GroqPromptEngine(),
                site_profile=profile,
                translator=translator,
                translate=req.translate,
            )
        
        strategies = {
            "text":   lambda: TextOnlyStrategy(text_ext, storage,
                                summarizer=GroqSummarizer() if req.summarize else None,
                                summarize=req.summarize),
            "image":  lambda: ImageOnlyStrategy(img_ext, storage),
            "hybrid": lambda: HybridStrategy(text_ext, img_ext, storage,
                                summarizer=GroqSummarizer() if req.summarize else None,
                                summarize=req.summarize),
        }

        if req.mode not in strategies:
            raise ValueError(f"Unknown mode: {req.mode}")
        
        return strategies[req.mode]()

# ── 4. Business Logic Services (SRP) ──────────────────────────────
class SiteProfileService:
    @staticmethod
    async def detect(url: str, domain: str) -> SiteProfile:
        fallback = SiteProfile(
            domain=domain, site_type="blog",
            niche="organic spices Kerala India",
            locale="in", language="en",
            extra_context="Farm-fresh organic spices. Target: BD and India market.",
        )
        if not settings.GROQ_API_KEY:
            return fallback
        try:
            async with httpx.AsyncClient(timeout=12, follow_redirects=True) as client:
                r = await client.get(url)
            text = trafilatura.extract(r.text) or r.text[:2500]
            return await OpenAISiteProfiler().profile(domain, text)
        except Exception as exc:
            log.warning(f"SiteProfiler failed ({exc}). Using defaults.")
            return fallback

class CrawlOrchestrator:
    """Orchestrates the crawling process."""
    def __init__(self, browser_mgr: BrowserManager):
        self.browser_mgr = browser_mgr

    async def run_job(self, req: CrawlRequest):
        url = str(req.url)
        domain = urlparse(url).netloc
        storage = LocalStorageManager(domain)
        limit = None if req.max_pages == 0 else req.max_pages

        # Profile detection only for blog mode
        profile = None
        if req.mode == "blog":
            profile = await SiteProfileService.detect(url, domain)
            log.info(f"Blog Mode Active | Niche: {profile.niche} | Translate: {req.translate}")

        # Strategy Selection
        strategy = await StrategyFactory.get_strategy(req, storage, profile)

        # Engine Execution
        engine = CrawlerEngine(
            start_url=url,
            browser_mgr=self.browser_mgr,
            strategy=strategy,
            max_pages=limit,
            max_concurrency=settings.MAX_CONCURRENCY,
        )
        await engine.run()

# ── 5. FastAPI App Setup ──────────────────────────────────────────
browser_mgr = BrowserManager()
orchestrator = CrawlOrchestrator(browser_mgr)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await browser_mgr.start()
    yield
    await browser_mgr.stop()

app = FastAPI(
    title="EnterpriseCrawler v5",
    description="Blog-aware crawler | SOLID Design | EN+BN Support",
    version=settings.VERSION,
    lifespan=lifespan,
)

# ── 6. Endpoints (Interface Layer) ────────────────────────────────
@app.post("/crawl", response_model=CrawlResponse, status_code=202)
async def start_crawl(req: CrawlRequest, bg: BackgroundTasks):
    bg.add_task(orchestrator.run_job, req)
    return CrawlResponse(
        message="Crawl job started.",
        url=req.url,
        mode=req.mode,
        translate=req.translate,
        model=settings.GROQ_MODEL,
    )

@app.exception_handler(422)
async def validation_error_handler(request: Request, exc):
    log.error(f"422 Validation error: {exc}")
    return JSONResponse(status_code=422, content={"detail": str(exc)})

@app.get("/health")
async def health():
    return {
        "status": "ok", 
        "version": settings.VERSION,
        "model": settings.GROQ_MODEL,
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)