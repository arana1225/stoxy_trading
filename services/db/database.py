from services.db.session import Base, SessionLocal, engine
import os

# Use env var for flexibility, fallback to sqlite for MVP
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///stoxy.db")

# Export shared session and engine from services.db.session
# This keeps the two common DB modules aligned.

db_session = SessionLocal()
