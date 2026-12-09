# services/db/migrations/20250916_add_indexes.py
from services.db import db_session, Base, engine
from services.db import models
from sqlalchemy import text, inspect

def run():
    inspector = inspect(engine)

    # Ensure tables exist
    if not inspector.has_table("usertrade"):
        print("usertrade table not found. Creating all tables...")
        Base.metadata.create_all(bind=engine)

    # Now safe to add indexes
    db_session.execute(text("CREATE INDEX IF NOT EXISTS idx_usertrade_origin ON usertrade (origin)"))
    db_session.execute(text("CREATE INDEX IF NOT EXISTS idx_usertrade_status ON usertrade (status)"))
    db_session.execute(text("CREATE INDEX IF NOT EXISTS idx_usertrade_confidence_desc ON usertrade (confidence)"))
    db_session.commit()
    print("Indexes applied successfully.")

if __name__ == "__main__":
    run()
