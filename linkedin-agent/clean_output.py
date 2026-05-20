#!/usr/bin/env python3
"""
Clean redundant raw text from output JSON files.

This script removes:
1. `_raw_text` fields from posts (redundant scraped HTML)
2. Excessive raw text from profile `raw.main_profile` field (keep only essential data)
3. Any other `_raw` fields that are redundant

Usage:
    python clean_output.py [output_folder]
    
Example:
    python clean_output.py output/hrarfin
"""

import json
import os
import sys
from pathlib import Path
from typing import Any


def clean_posts_file(file_path: Path) -> tuple[int, int]:
    """
    Clean a posts JSON file by removing _raw_text fields.
    
    Returns:
        tuple: (original_size_kb, new_size_kb)
    """
    print(f"Cleaning posts file: {file_path}")
    
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    original_size = file_path.stat().st_size / 1024  # KB
    
    if isinstance(data, list):
        cleaned_count = 0
        for post in data:
            if '_raw_text' in post:
                del post['_raw_text']
                cleaned_count += 1
        
        print(f"  Removed _raw_text from {cleaned_count} posts")
    
    # Write back
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    new_size = file_path.stat().st_size / 1024  # KB
    
    print(f"  Size: {original_size:.1f} KB → {new_size:.1f} KB (saved {original_size - new_size:.1f} KB)")
    
    return original_size, new_size


def clean_profile_file(file_path: Path) -> tuple[int, int]:
    """
    Clean a profile JSON file by trimming excessive raw text.
    
    Returns:
        tuple: (original_size_kb, new_size_kb)
    """
    print(f"Cleaning profile file: {file_path}")
    
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    original_size = file_path.stat().st_size / 1024  # KB
    
    # Remove comprehensive field if it exists
    if 'comprehensive' in data:
        del data['comprehensive']
        print(f"  Removed 'comprehensive' field")
    
    # Remove enhanced field if it exists
    if 'enhanced' in data:
        del data['enhanced']
        print(f"  Removed 'enhanced' field")
    
    # Trim raw.main_profile to first 1000 characters (keep some context)
    if 'raw' in data and isinstance(data['raw'], dict):
        if 'main_profile' in data['raw']:
            original_len = len(data['raw']['main_profile'])
            if original_len > 1000:
                data['raw']['main_profile'] = data['raw']['main_profile'][:1000] + "\n\n[... truncated for storage efficiency. Full data available in 'structured' field ...]"
                print(f"  Trimmed raw.main_profile: {original_len} → 1000 chars")
    
    # Write back
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    new_size = file_path.stat().st_size / 1024  # KB
    
    print(f"  Size: {original_size:.1f} KB → {new_size:.1f} KB (saved {original_size - new_size:.1f} KB)")
    
    return original_size, new_size


def clean_output_folder(folder_path: Path) -> None:
    """
    Recursively clean all JSON files in an output folder.
    """
    if not folder_path.exists():
        print(f"Error: Folder not found: {folder_path}")
        return
    
    print(f"\n{'='*60}")
    print(f"Cleaning output folder: {folder_path}")
    print(f"{'='*60}\n")
    
    total_original = 0
    total_new = 0
    files_cleaned = 0
    
    # Find all JSON files
    for json_file in folder_path.rglob('*.json'):
        try:
            if 'posts' in str(json_file):
                orig, new = clean_posts_file(json_file)
            elif 'personal_profiles' in str(json_file) or 'company_profiles' in str(json_file):
                orig, new = clean_profile_file(json_file)
            else:
                # Generic cleaning for other files
                orig, new = clean_profile_file(json_file)
            
            total_original += orig
            total_new += new
            files_cleaned += 1
            print()
        
        except Exception as e:
            print(f"  Error cleaning {json_file}: {e}\n")
    
    print(f"{'='*60}")
    print(f"Summary:")
    print(f"  Files cleaned: {files_cleaned}")
    print(f"  Total size: {total_original:.1f} KB → {total_new:.1f} KB")
    print(f"  Total saved: {total_original - total_new:.1f} KB ({((total_original - total_new) / total_original * 100):.1f}%)")
    print(f"{'='*60}\n")


def main():
    if len(sys.argv) > 1:
        folder = Path(sys.argv[1])
    else:
        # Default to output folder
        folder = Path(__file__).parent / 'output'
    
    if folder.is_file():
        # Single file
        if 'posts' in str(folder):
            clean_posts_file(folder)
        else:
            clean_profile_file(folder)
    else:
        # Folder
        clean_output_folder(folder)


if __name__ == '__main__':
    main()
