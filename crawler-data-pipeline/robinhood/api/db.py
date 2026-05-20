import os
import urllib.parse
from dotenv import load_dotenv
from sqlmodel import create_engine, Session

load_dotenv()

DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_HOST = os.getenv("DB_HOST", "101.2.165.190")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "crm_devm")

# URL-encode the password to handle special characters (@, !, #, etc.)
safe_password = urllib.parse.quote_plus(DB_PASSWORD)

# Use +psycopg2 for synchronous connection
DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{safe_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

engine = create_engine(
    DATABASE_URL, 
    echo=True,
    pool_pre_ping=True
)

def get_session():
    with Session(engine) as session:
        yield session