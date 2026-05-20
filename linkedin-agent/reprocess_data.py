#!/usr/bin/env python3
"""Reprocess existing scraped data with enhanced parsers.

This script takes existing output files and runs them through the new
enhanced parsers to get better structured data.

Usage:
    python reprocess_data.py --input-dir output/abdullahmatin6920
    python reprocess_data.py --type posts --input-file output/posts.json
"""

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).parent))

from pipeline.post_parser import parse_post, parse_posts_batch
from pipeline.job_parser import parse_job, parse_jobs_batch
from pipeline.company_parser import parse_company, parse_companies_batch

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


async def reprocess_posts(input_file: Path, output_file: Path) -> None:
    """Reprocess posts file with enhanced parser."""
    logger.info("Loading posts from: %s", input_file)
    
    with open(input_file) as f:
        data = json.load(f)
    
    # Extract raw text
    if isinstance(data, list):
        raw_texts = [item.get("text", "") for item in data if item.get("text")]
    elif isinstance(data, dict):
        raw_texts = [data.get("text", "")]
    else:
        logger.error("Unexpected data format")
        return
    
    logger.info("Found %d raw post texts to parse", len(raw_texts))
    
    # Parse with enhanced parser
    parsed_posts = await parse_posts_batch(raw_texts)
    
    logger.info("Parsed %d structured posts", len(parsed_posts))
    
    # Save results
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(parsed_posts, f, indent=2)
    
    logger.info("Saved to: %s", output_file)
    
    # Print summary
    print("\n" + "="*60)
    print("POSTS REPROCESSING SUMMARY")
    print("="*60)
    print(f"Input file: {input_file}")
    print(f"Output file: {output_file}")
    print(f"Raw texts processed: {len(raw_texts)}")
    print(f"Structured posts extracted: {len(parsed_posts)}")
    
    if parsed_posts:
        # Count by type
        type_counts = {}
        for post in parsed_posts:
            post_type = post.get("post_type", "unknown")
            type_counts[post_type] = type_counts.get(post_type, 0) + 1
        
        print("\nPost types:")
        for post_type, count in sorted(type_counts.items(), key=lambda x: x[1], reverse=True):
            print(f"  - {post_type}: {count}")
        
        # Count reposts
        reposts = sum(1 for p in parsed_posts if p.get("post", {}).get("is_repost"))
        print(f"\nReposts: {reposts}")
        print(f"Original posts: {len(parsed_posts) - reposts}")


async def reprocess_jobs(input_file: Path, output_file: Path) -> None:
    """Reprocess jobs file with enhanced parser."""
    logger.info("Loading job from: %s", input_file)
    
    with open(input_file) as f:
        data = json.load(f)
    
    # Extract raw text
    raw_text = data.get("raw", {}).get("job_posting", "")
    if not raw_text:
        logger.error("No job_posting found in raw data")
        return
    
    logger.info("Parsing job posting...")
    
    # Parse with enhanced parser
    parsed_job = await parse_job(raw_text)
    
    if not parsed_job:
        logger.error("Failed to parse job")
        return
    
    # Merge with original data
    result = {
        **data,
        "enhanced_structured": parsed_job
    }
    
    # Save results
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(result, f, indent=2)
    
    logger.info("Saved to: %s", output_file)
    
    # Print summary
    print("\n" + "="*60)
    print("JOB REPROCESSING SUMMARY")
    print("="*60)
    print(f"Input file: {input_file}")
    print(f"Output file: {output_file}")
    print(f"\nJob: {parsed_job.get('job', {}).get('title', 'Unknown')}")
    print(f"Company: {parsed_job.get('job', {}).get('company', 'Unknown')}")
    print(f"Location: {parsed_job.get('job', {}).get('location', 'Unknown')}")
    print(f"Work type: {parsed_job.get('job', {}).get('work_type', 'Unknown')}")
    
    requirements = parsed_job.get('description', {}).get('requirements', {})
    print(f"\nRequired skills: {len(requirements.get('required', []))}")
    print(f"Preferred skills: {len(requirements.get('preferred', []))}")
    
    tech_stack = parsed_job.get('description', {}).get('tech_stack', [])
    if tech_stack:
        print(f"\nTech stack: {', '.join(tech_stack[:5])}")


async def reprocess_company(input_file: Path, output_file: Path) -> None:
    """Reprocess company file with enhanced parser."""
    logger.info("Loading company from: %s", input_file)
    
    with open(input_file) as f:
        data = json.load(f)
    
    # Extract raw text
    raw_text = data.get("raw", {}).get("about", "")
    if not raw_text:
        logger.error("No about section found in raw data")
        return
    
    logger.info("Parsing company profile...")
    
    # Parse with enhanced parser
    parsed_company = await parse_company(raw_text)
    
    if not parsed_company:
        logger.error("Failed to parse company")
        return
    
    # Merge with original data
    result = {
        **data,
        "enhanced_structured": parsed_company
    }
    
    # Save results
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(result, f, indent=2)
    
    logger.info("Saved to: %s", output_file)
    
    # Print summary
    print("\n" + "="*60)
    print("COMPANY REPROCESSING SUMMARY")
    print("="*60)
    print(f"Input file: {input_file}")
    print(f"Output file: {output_file}")
    print(f"\nCompany: {parsed_company.get('company', {}).get('name', 'Unknown')}")
    print(f"Industry: {parsed_company.get('company', {}).get('industry', 'Unknown')}")
    print(f"Size: {parsed_company.get('company', {}).get('size', 'Unknown')}")
    print(f"Followers: {parsed_company.get('company', {}).get('followers', 'Unknown')}")
    
    specialties = parsed_company.get('about', {}).get('specialties', [])
    if specialties:
        print(f"\nSpecialties ({len(specialties)}): {', '.join(specialties[:5])}")
    
    hiring = parsed_company.get('hiring', {})
    if hiring.get('is_hiring'):
        print(f"\nHiring: Yes ({hiring.get('open_positions_count', 0)} positions)")


async def reprocess_directory(input_dir: Path, output_dir: Path) -> None:
    """Reprocess all files in a directory."""
    logger.info("Scanning directory: %s", input_dir)
    
    # Find all JSON files
    post_files = list(input_dir.glob("**/posts/*.json"))
    job_files = list(input_dir.glob("**/jobs/*.json"))
    company_files = list(input_dir.glob("**/company_profile/*.json"))
    
    logger.info("Found %d post files, %d job files, %d company files",
                len(post_files), len(job_files), len(company_files))
    
    # Process posts
    for post_file in post_files:
        rel_path = post_file.relative_to(input_dir)
        output_file = output_dir / rel_path.parent / f"{rel_path.stem}_enhanced.json"
        try:
            await reprocess_posts(post_file, output_file)
        except Exception as e:
            logger.error("Failed to process %s: %s", post_file, e)
    
    # Process jobs
    for job_file in job_files:
        rel_path = job_file.relative_to(input_dir)
        output_file = output_dir / rel_path.parent / f"{rel_path.stem}_enhanced.json"
        try:
            await reprocess_jobs(job_file, output_file)
        except Exception as e:
            logger.error("Failed to process %s: %s", job_file, e)
    
    # Process companies
    for company_file in company_files:
        rel_path = company_file.relative_to(input_dir)
        output_file = output_dir / rel_path.parent / f"{rel_path.stem}_enhanced.json"
        try:
            await reprocess_company(company_file, output_file)
        except Exception as e:
            logger.error("Failed to process %s: %s", company_file, e)


async def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Reprocess scraped data with enhanced parsers")
    parser.add_argument(
        "--input-dir",
        type=Path,
        help="Directory containing scraped data"
    )
    parser.add_argument(
        "--input-file",
        type=Path,
        help="Single file to reprocess"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output/enhanced"),
        help="Output directory for enhanced data"
    )
    parser.add_argument(
        "--type",
        choices=["posts", "jobs", "company"],
        help="Type of data (required with --input-file)"
    )
    
    args = parser.parse_args()
    
    if args.input_dir:
        await reprocess_directory(args.input_dir, args.output_dir)
    elif args.input_file:
        if not args.type:
            logger.error("--type required with --input-file")
            return
        
        output_file = args.output_dir / f"{args.input_file.stem}_enhanced.json"
        
        if args.type == "posts":
            await reprocess_posts(args.input_file, output_file)
        elif args.type == "jobs":
            await reprocess_jobs(args.input_file, output_file)
        elif args.type == "company":
            await reprocess_company(args.input_file, output_file)
    else:
        logger.error("Either --input-dir or --input-file required")


if __name__ == "__main__":
    asyncio.run(main())
