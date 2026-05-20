#!/usr/bin/env python3
"""Process LinkedIn posts through the multi-agent intelligence pipeline.

This script:
1. Loads scraped profile data with posts
2. Parses posts into structured format
3. Runs each post through the 5-layer pipeline
4. Outputs qualified leads with outreach recommendations

Usage:
    python process_posts.py --profile-dir output/profiles/search_term
    python process_posts.py --campaign-config config/campaign_example.json
"""

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from agent.graph import process_lead
from pipeline.post_parser import (
    parse_post,
    detect_signals_from_post,
    extract_posts_from_profile_raw,
)
from pipeline import output_manager as output_mgr

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


async def process_profile_posts(
    profile_data: Dict[str, Any],
    campaign_config: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Process all posts from a profile through the pipeline.
    
    Args:
        profile_data: Scraped profile data with raw sections
        campaign_config: Campaign configuration
        
    Returns:
        List of processed lead states for each post
    """
    results = []
    
    # Extract posts from raw data
    raw_sections = profile_data.get("raw", {})
    posts_text = extract_posts_from_profile_raw(raw_sections)
    
    if not posts_text:
        logger.warning("No posts found in profile data")
        return results
    
    logger.info("Found %d posts to process", len(posts_text))
    
    # Process each post
    for i, post_text in enumerate(posts_text):
        logger.info("Processing post %d/%d", i + 1, len(posts_text))
        
        try:
            # Parse post structure
            parsed_post = await parse_post(post_text)
            if not parsed_post:
                logger.warning("Failed to parse post %d", i + 1)
                continue
            
            # Detect signals from post
            signals = await detect_signals_from_post(
                parsed_post,
                {
                    "product": campaign_config["product"],
                    "pain_angle": campaign_config["outreach"]["pain_angle"],
                    "competitor_names": campaign_config["outreach"]["competitor_names"],
                }
            )
            
            parsed_post["detected_signals"] = signals
            
            # Build raw_data for pipeline
            raw_data = {
                "post": parsed_post.get("post", {}),
                "author": parsed_post.get("author", {}),
                "signals": signals,
                "structured": profile_data.get("structured", {}),
                "raw": raw_sections,
                "url": profile_data.get("url", ""),
            }
            
            # Process through pipeline
            result = await process_lead(
                raw_data=raw_data,
                source_type="linkedin_post",
                campaign_config=campaign_config,
                run_id=f"post_{i+1}",
            )
            
            results.append(result)
            
            # Log result
            if result.get("icp_match"):
                logger.info(
                    "Post %d: ICP MATCH - Score: %.2f, Signals: %d",
                    i + 1,
                    result.get("raw_intent_score", 0),
                    len(result.get("signals_scored", []))
                )
            else:
                logger.info(
                    "Post %d: ICP FAIL - %s",
                    i + 1,
                    result.get("icp_fail_reason", "Unknown")
                )
        
        except Exception as e:
            logger.error("Error processing post %d: %s", i + 1, e, exc_info=True)
            continue
    
    return results


async def process_directory(
    profile_dir: Path,
    campaign_config: Dict[str, Any],
    output_dir: Path,
) -> None:
    """Process all profiles in a directory.
    
    Args:
        profile_dir: Directory containing profile JSON files
        campaign_config: Campaign configuration
        output_dir: Directory to save results
    """
    profile_files = list(profile_dir.glob("*.json"))
    logger.info("Found %d profile files in %s", len(profile_files), profile_dir)
    
    all_results = []
    
    for profile_file in profile_files:
        logger.info("Processing profile: %s", profile_file.name)
        
        try:
            with open(profile_file) as f:
                profile_data = json.load(f)
            
            results = await process_profile_posts(profile_data, campaign_config)
            all_results.extend(results)
            
        except Exception as e:
            logger.error("Error processing %s: %s", profile_file.name, e)
            continue
    
    # Save results
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "processed_leads.json"
    
    with open(output_file, "w") as f:
        json.dump(all_results, f, indent=2)
    
    logger.info("Saved %d processed leads to %s", len(all_results), output_file)
    
    # Generate summary
    qualified = [r for r in all_results if r.get("icp_match")]
    dropped = [r for r in all_results if not r.get("icp_match")]
    
    logger.info("\n" + "="*60)
    logger.info("PROCESSING SUMMARY")
    logger.info("="*60)
    logger.info("Total posts processed: %d", len(all_results))
    logger.info("ICP matches: %d (%.1f%%)", len(qualified), 100 * len(qualified) / max(len(all_results), 1))
    logger.info("Dropped: %d (%.1f%%)", len(dropped), 100 * len(dropped) / max(len(all_results), 1))
    
    if qualified:
        avg_score = sum(r.get("raw_intent_score", 0) for r in qualified) / len(qualified)
        logger.info("Average intent score (qualified): %.2f", avg_score)
        
        # Top signals
        all_signals = []
        for r in qualified:
            all_signals.extend(r.get("signals_scored", []))
        
        if all_signals:
            signal_counts = {}
            for sig in all_signals:
                sig_type = sig["type"]
                signal_counts[sig_type] = signal_counts.get(sig_type, 0) + 1
            
            logger.info("\nTop signals detected:")
            for sig_type, count in sorted(signal_counts.items(), key=lambda x: x[1], reverse=True)[:5]:
                logger.info("  - %s: %d occurrences", sig_type, count)


async def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Process LinkedIn posts through intelligence pipeline")
    parser.add_argument(
        "--profile-dir",
        type=Path,
        help="Directory containing profile JSON files"
    )
    parser.add_argument(
        "--campaign-config",
        type=Path,
        default=Path("config/campaign_example.json"),
        help="Campaign configuration JSON file"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output/processed_leads"),
        help="Output directory for results"
    )
    
    args = parser.parse_args()
    
    # Load campaign config
    if not args.campaign_config.exists():
        logger.error("Campaign config not found: %s", args.campaign_config)
        return
    
    with open(args.campaign_config) as f:
        campaign_config = json.load(f)
    
    logger.info("Loaded campaign: %s", campaign_config["campaign_name"])
    
    # Process profiles
    if args.profile_dir:
        if not args.profile_dir.exists():
            logger.error("Profile directory not found: %s", args.profile_dir)
            return
        
        await process_directory(args.profile_dir, campaign_config, args.output_dir)
    else:
        logger.error("Please specify --profile-dir")
        return


if __name__ == "__main__":
    asyncio.run(main())
