from __future__ import annotations
import os
from services.db.session import engine
from services.db.models import Base

# Ensure storage dir exists when using default SQLite path
os.makedirs("storage", exist_ok=True)

Base.metadata.create_all(bind=engine)
print("✅ SQLite schema initialized.")
