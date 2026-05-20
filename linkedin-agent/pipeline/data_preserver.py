"""Data preservation layer - ensures NO data is ever lost.

This module wraps all parsing operations to guarantee that:
1. Original raw data is ALWAYS preserved
2. Parse errors never result in data loss
3. All intermediate states are saved
4. Failed parses can be retried later
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class DataPreserver:
    """Ensures all data is preserved, even when parsing fails."""
    
    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Create subdirectories
        self.raw_dir = self.output_dir / "raw"
        self.enhanced_dir = self.output_dir / "enhanced"
        self.failed_dir = self.output_dir / "failed_parses"
        
        for d in [self.raw_dir, self.enhanced_dir, self.failed_dir]:
            d.mkdir(parents=True, exist_ok=True)
    
    def save_with_preservation(
        self,
        data_id: str,
        raw_data: Any,
        enhanced_data: Optional[Any] = None,
        parse_status: str = "success",
        error: Optional[str] = None,
        data_type: str = "unknown",
    ) -> Dict[str, Path]:
        """Save data with full preservation.
        
        Args:
            data_id: Unique identifier for this data
            raw_data: Original raw data (ALWAYS saved)
            enhanced_data: Parsed/enhanced data (if available)
            parse_status: Status of parsing (success/failed/skipped)
            error: Error message if parsing failed
            data_type: Type of data (post/job/company/profile)
            
        Returns:
            Dict with paths to saved files
        """
        timestamp = datetime.utcnow().isoformat()
        safe_id = self._sanitize_filename(data_id)
        
        saved_files = {}
        
        # ALWAYS save raw data
        raw_file = self.raw_dir / f"{safe_id}_{data_type}_raw.json"
        raw_record = {
            "data_id": data_id,
            "data_type": data_type,
            "saved_at": timestamp,
            "raw_data": raw_data,
            "parse_status": parse_status,
        }
        if error:
            raw_record["error"] = error
        
        with open(raw_file, "w") as f:
            json.dump(raw_record, f, indent=2)
        saved_files["raw"] = raw_file
        logger.debug("Saved raw data to: %s", raw_file)
        
        # Save enhanced data if available
        if enhanced_data is not None:
            enhanced_file = self.enhanced_dir / f"{safe_id}_{data_type}_enhanced.json"
            enhanced_record = {
                "data_id": data_id,
                "data_type": data_type,
                "saved_at": timestamp,
                "parse_status": parse_status,
                "raw_data": raw_data,  # Include raw for reference
                "enhanced_data": enhanced_data,
            }
            
            with open(enhanced_file, "w") as f:
                json.dump(enhanced_record, f, indent=2)
            saved_files["enhanced"] = enhanced_file
            logger.debug("Saved enhanced data to: %s", enhanced_file)
        
        # Save to failed directory if parsing failed
        if parse_status != "success" or error:
            failed_file = self.failed_dir / f"{safe_id}_{data_type}_failed.json"
            failed_record = {
                "data_id": data_id,
                "data_type": data_type,
                "saved_at": timestamp,
                "parse_status": parse_status,
                "error": error,
                "raw_data": raw_data,
                "enhanced_data": enhanced_data,
            }
            
            with open(failed_file, "w") as f:
                json.dump(failed_record, f, indent=2)
            saved_files["failed"] = failed_file
            logger.warning("Saved failed parse to: %s", failed_file)
        
        return saved_files
    
    def save_batch_with_preservation(
        self,
        batch_id: str,
        items: List[Dict[str, Any]],
        data_type: str = "unknown",
    ) -> Dict[str, Any]:
        """Save a batch of items with preservation.
        
        Args:
            batch_id: Unique identifier for this batch
            items: List of items, each with raw_data and optional enhanced_data
            data_type: Type of data
            
        Returns:
            Summary of saved files
        """
        timestamp = datetime.utcnow().isoformat()
        safe_id = self._sanitize_filename(batch_id)
        
        summary = {
            "batch_id": batch_id,
            "data_type": data_type,
            "saved_at": timestamp,
            "total_items": len(items),
            "successful_parses": 0,
            "failed_parses": 0,
            "saved_files": [],
        }
        
        for i, item in enumerate(items):
            item_id = f"{batch_id}_{i:04d}"
            
            raw_data = item.get("raw_data") or item.get("_raw_text") or item
            enhanced_data = item.get("enhanced_data")
            parse_status = item.get("_parse_status", "unknown")
            error = item.get("_error")
            
            saved = self.save_with_preservation(
                data_id=item_id,
                raw_data=raw_data,
                enhanced_data=enhanced_data,
                parse_status=parse_status,
                error=error,
                data_type=data_type,
            )
            
            summary["saved_files"].append(saved)
            
            if parse_status == "success":
                summary["successful_parses"] += 1
            else:
                summary["failed_parses"] += 1
        
        # Save batch summary
        summary_file = self.output_dir / f"{safe_id}_batch_summary.json"
        with open(summary_file, "w") as f:
            json.dump(summary, f, indent=2)
        
        logger.info(
            "Batch %s: %d items saved (%d successful, %d failed)",
            batch_id,
            len(items),
            summary["successful_parses"],
            summary["failed_parses"],
        )
        
        return summary
    
    def get_failed_parses(self, data_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get all failed parses for retry.
        
        Args:
            data_type: Optional filter by data type
            
        Returns:
            List of failed parse records
        """
        failed_files = list(self.failed_dir.glob("*_failed.json"))
        
        if data_type:
            failed_files = [
                f for f in failed_files if f"_{data_type}_" in f.name
            ]
        
        failed_records = []
        for file in failed_files:
            try:
                with open(file) as f:
                    record = json.load(f)
                    record["failed_file_path"] = str(file)
                    failed_records.append(record)
            except Exception as e:
                logger.error("Failed to load failed parse file %s: %s", file, e)
        
        return failed_records
    
    def retry_failed_parse(
        self,
        failed_record: Dict[str, Any],
        enhanced_data: Any,
        parse_status: str = "success",
    ) -> Dict[str, Path]:
        """Retry a failed parse with new enhanced data.
        
        Args:
            failed_record: Original failed record
            enhanced_data: New parsed data
            parse_status: New parse status
            
        Returns:
            Dict with paths to saved files
        """
        data_id = failed_record["data_id"]
        raw_data = failed_record["raw_data"]
        data_type = failed_record["data_type"]
        
        # Save with new enhanced data
        saved = self.save_with_preservation(
            data_id=data_id,
            raw_data=raw_data,
            enhanced_data=enhanced_data,
            parse_status=parse_status,
            data_type=data_type,
        )
        
        # Remove from failed directory if successful
        if parse_status == "success" and "failed_file_path" in failed_record:
            try:
                Path(failed_record["failed_file_path"]).unlink()
                logger.info("Removed failed parse file after successful retry")
            except Exception as e:
                logger.warning("Could not remove failed file: %s", e)
        
        return saved
    
    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """Sanitize a string for use as filename."""
        # Replace invalid characters
        safe = re.sub(r'[^\w\-_.]', '_', name)
        # Limit length
        return safe[:200]


# Global preserver instance
_preserver: Optional[DataPreserver] = None


def get_preserver(output_dir: Optional[Path] = None) -> DataPreserver:
    """Get or create the global data preserver."""
    global _preserver
    
    if _preserver is None:
        if output_dir is None:
            output_dir = Path("output/preserved_data")
        _preserver = DataPreserver(output_dir)
    
    return _preserver


def save_with_preservation(
    data_id: str,
    raw_data: Any,
    enhanced_data: Optional[Any] = None,
    **kwargs
) -> Dict[str, Path]:
    """Convenience function to save data with preservation."""
    preserver = get_preserver()
    return preserver.save_with_preservation(
        data_id=data_id,
        raw_data=raw_data,
        enhanced_data=enhanced_data,
        **kwargs
    )


import re
