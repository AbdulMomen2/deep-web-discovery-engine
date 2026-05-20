import re
import traceback
from typing import Optional
from fastapi import FastAPI, HTTPException, Depends
from sqlmodel import Session, SQLModel
from api.db import get_session, engine
from api.models import ClientCompany
from company_data_pipeline import CompanyDataPipeline

app = FastAPI(title="Company Extraction CRM API")
pipeline = CompanyDataPipeline()


@app.on_event("startup")
def on_startup():
    print("Checking/Creating database tables...")
    # This creates the 'client_companies' table if it doesn't exist
    SQLModel.metadata.create_all(engine)
    print("Database tables verified.")

def extract_year_from_string(date_val: Optional[str]) -> Optional[int]:
    if not date_val:
        return None
    match = re.search(r'\b(19|20)\d{2}\b', str(date_val))
    return int(match.group(0)) if match else None

@app.post("/extract-company", response_model=ClientCompany)
def run_extraction(company_name: str, session: Session = Depends(get_session)):
    print(f"\n[API] Triggering extraction for: {company_name}")
    
    result = pipeline.extract_company_data(company_name, save_files=False)
    
    if not result:
        raise HTTPException(status_code=404, detail="Pipeline failed to return results.")

    # Unpack variables
    phase_a, phase_b, phase_c, _ = result

    # --- ROBUST DATA MAPPING ---
    try:
        new_company = ClientCompany(
            comp_name=getattr(phase_c, "company_name", company_name),
            owner_name=getattr(phase_c, "owner_name", None),
            account_name=getattr(phase_c, "company_name", company_name), # Match name if missing
            
            phone_number=getattr(phase_c, "phone_number", None),
            email=getattr(phase_c, "email", None),
            website=phase_a.root_url,
            
            founded_year=extract_year_from_string(getattr(phase_c, "founded_date", None)),
            location=getattr(phase_c, "location", None),
            mission_vision=getattr(phase_c, "mission_vision", None),
            
            # Map list to comma-separated string for "how_comp_works"
            how_comp_works=", ".join(phase_c.business_type) if phase_c.business_type else None,
            
            # CRITICAL FIX: Wrap string/list in Dict for PostgreSQL JSONB
            core_values={"data": phase_c.core_values} if phase_c.core_values else None,
            social_links={"links": phase_b.social_links} if phase_b.social_links else None,
            
            website_url=phase_a.root_url,
            http_status=str(phase_a.http_verification),
            url_selection_reason=phase_a.reason
        )

        # 4. Save to PostgreSQL
        session.add(new_company)
        session.commit()
        session.refresh(new_company)
        print(f"✅ Successfully saved to DB with ID: {new_company.id}")
        return new_company

    except Exception as e:
        session.rollback()
        # Print the full error to your terminal so you can see exactly why Postgres rejected it
        print("\n❌ DATABASE ERROR:")
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"DB Error: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)