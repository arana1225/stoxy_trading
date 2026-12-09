from services.db.session import engine
from services.db.models import Base

if __name__ == "__main__":
    print("Creating SQLite tables...")
    Base.metadata.create_all(bind=engine)
    print("Done.")
