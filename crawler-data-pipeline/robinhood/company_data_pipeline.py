"""
Company Data Extraction Pipeline
Orchestrates all three phases: URL Search, Link Extraction, and Data Extraction
"""

from phase_a_url_search import PhaseAURLSearcher, RootUrlAnalysis
from phase_b_link_extraction import PhaseBLinkExtractor, PhaseBResults
from phase_c_data_extraction import PhaseCDataExtractor, CompanySchema
import pandas as pd
from typing import Optional, Tuple


class CompanyDataPipeline:
    """
    Complete pipeline for company data extraction
    Integrates Phase A (URL Search), Phase B (Link Extraction), and Phase C (Data Extraction)
    """
    
    def __init__(self):
        """Initialize all three phases"""
        self.phase_a = PhaseAURLSearcher()
        self.phase_b = PhaseBLinkExtractor()
        self.phase_c = PhaseCDataExtractor()
        print("✅ Complete Company Data Pipeline initialized.")
    
    def extract_company_data(self, company_query: str, 
                            save_files: bool = True,
                            json_filename: str = "company_extraction.json",
                            csv_filename: str = "company_table.csv") -> Optional[Tuple[RootUrlAnalysis, PhaseBResults, CompanySchema, pd.DataFrame]]:
        """
        Complete end-to-end extraction pipeline
        
        Args:
            company_query: Name of the company to search for
            save_files: Whether to save results to JSON and CSV files
            json_filename: Name of the JSON output file
            csv_filename: Name of the CSV output file
            
        Returns:
            Tuple of (Phase A analysis, Phase B results, Phase C data, DataFrame) or None if failed
        """
        print(f"\n{'='*60}")
        print(f"Starting extraction pipeline for: {company_query}")
        print(f"{'='*60}\n")
        
        # ============ PHASE A: URL SEARCH ============
        print("\n🔍 PHASE A: Searching for official company URL...")
        phase_a_result = self.phase_a.process_query(company_query)
        
        if not phase_a_result or not phase_a_result.is_root_found:
            print(f"\n❌ Pipeline failed: Could not find official URL for {company_query}")
            return None
        
        root_url = phase_a_result.root_url
        print(f"\n✅ Phase A Complete: Found root URL: {root_url}")
        
        # ============ PHASE B: LINK EXTRACTION ============
        print("\n🔗 PHASE B: Extracting internal links and social media...")
        phase_b_result = self.phase_b.process_url(root_url)
        
        if not phase_b_result:
            print(f"\n❌ Pipeline failed: Could not extract links from {root_url}")
            return None
        
        print(f"\n✅ Phase B Complete: Extracted links successfully")
        
        # ============ PHASE C: DATA EXTRACTION ============
        print("\n📊 PHASE C: Extracting structured company data...")
        phase_c_data, df = self.phase_c.process_company(
            root_url, 
            phase_b_result,
            url_selection_reason=phase_a_result.reason,
            http_status=phase_a_result.http_verification,
            save_files=save_files
        )
        
        if save_files:
            # Override filenames if specified
            if json_filename != "company_extraction.json" or csv_filename != "company_table.csv":
                self.phase_c.save_to_files(phase_c_data, json_filename, csv_filename)
        
        print(f"\n✅ Phase C Complete: Data extracted successfully")
        
        # ============ FINAL SUMMARY ============
        print(f"\n{'='*60}")
        print(f"🎉 PIPELINE COMPLETE FOR: {company_query}")
        print(f"{'='*60}")
        print(f"\n📋 Extracted Data Summary:")
        print(df.to_string())
        
        return phase_a_result, phase_b_result, phase_c_data, df
    
    def batch_extract(self, company_queries: list, 
                     save_individual_files: bool = True) -> pd.DataFrame:
        """
        Process multiple companies in batch
        
        Args:
            company_queries: List of company names to process
            save_individual_files: Whether to save individual JSON/CSV for each company
            
        Returns:
            Combined DataFrame with all companies
        """
        all_dataframes = []
        
        for i, query in enumerate(company_queries, 1):
            print(f"\n{'#'*60}")
            print(f"Processing {i}/{len(company_queries)}: {query}")
            print(f"{'#'*60}")
            
            try:
                if save_individual_files:
                    # Create unique filenames for each company
                    json_file = f"company_{query.replace(' ', '_').lower()}.json"
                    csv_file = f"company_{query.replace(' ', '_').lower()}.csv"
                    result = self.extract_company_data(query, True, json_file, csv_file)
                else:
                    result = self.extract_company_data(query, False)
                
                if result:
                    _, _, _, df = result
                    all_dataframes.append(df)
                else:
                    print(f"⚠️  Skipping {query} due to extraction failure")
                    
            except Exception as e:
                print(f"❌ Error processing {query}: {e}")
                continue
        
        # Combine all dataframes
        if all_dataframes:
            combined_df = pd.concat(all_dataframes, ignore_index=True)
            combined_df.to_csv("all_companies.csv", index=False)
            print(f"\n✅ Batch processing complete: {len(all_dataframes)} companies extracted")
            print(f"📁 Combined results saved to: all_companies.csv")
            return combined_df
        else:
            print("\n❌ No companies were successfully extracted")
            return pd.DataFrame()


def main():
    """Main function demonstrating the complete pipeline"""
    
    # Example 1: Single company extraction
    print("\n" + "="*60)
    print("EXAMPLE 1: Single Company Extraction")
    print("="*60)
    
    pipeline = CompanyDataPipeline()
    result = pipeline.extract_company_data("Dhaka Property Services Ltd.")
    
    if result:
        phase_a, phase_b, phase_c, df = result
        print("\n✅ Single extraction completed successfully!")
    
    # Example 2: Batch processing (commented out by default)
    """
    print("\n" + "="*60)
    print("EXAMPLE 2: Batch Company Extraction")
    print("="*60)
    
    test_queries = [
        "BD Digital Scales Technology",
        "PANAM GROUP",
        "Mazumder Enterprise",
        "Bangladesh Hartland Ceramics Ltd.",
        "TEX STITCH CONCEPT LTD"
    ]
    
    pipeline = CompanyDataPipeline()
    combined_df = pipeline.batch_extract(test_queries, save_individual_files=True)
    
    print("\n✅ Batch extraction completed!")
    print(f"\nFinal combined data:\n{combined_df.to_string()}")
    """


if __name__ == "__main__":
    main()