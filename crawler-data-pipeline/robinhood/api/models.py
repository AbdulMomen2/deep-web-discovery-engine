from typing import Optional, List, Dict, Any
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import String, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB

class ClientCompany(SQLModel, table=True):
    __tablename__ = "client_companies"

    # Use primary_key=True, but let Postgres handle the auto-increment
    id: Optional[int] = Field(default=None, primary_key=True)
    
    comp_name: Optional[str] = Field(default=None, sa_column=Column(String))
    owner_name: Optional[str] = Field(default=None, sa_column=Column(String))
    account_name: Optional[str] = Field(default=None, sa_column=Column(String))

    phone_number: Optional[str] = Field(default=None, sa_column=Column(String))
    email: Optional[str] = Field(default=None, sa_column=Column(String))
    website: Optional[str] = Field(default=None, sa_column=Column(String))

    founded_year: Optional[int] = Field(default=None, sa_column=Column(SmallInteger))

    organization_size: Optional[str] = Field(default=None, sa_column=Column(String))
    location: Optional[str] = Field(default=None, sa_column=Column(String))

    how_comp_works: Optional[str] = Field(default=None, sa_column=Column(String))
    mission_vision: Optional[str] = Field(default=None, sa_column=Column(String))

    # Explicitly using Any/Dict for JSONB compatibility
    core_values: Optional[Any] = Field(default=None, sa_column=Column(JSONB))
    social_links: Optional[Any] = Field(default=None, sa_column=Column(JSONB))

    # Metadata
    website_url: Optional[str] = Field(default=None, sa_column=Column(String))
    http_status: Optional[str] = Field(default=None, sa_column=Column(String))
    url_selection_reason: Optional[str] = Field(default=None, sa_column=Column(String))