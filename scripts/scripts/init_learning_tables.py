#!/usr/bin/env python3
"""
Creates tables used by learning/performance logging (idempotent).
Run:
  export PYTHONPATH=$(pwd)
  python3 -m scripts.init_learning_tables
"""
from services.db import Base, engine
# If your ORM models live elsewhere, import them so metadata knows:
try:
    # typical locations (add others if you have them)
    from services.learning.performance_tracker import ModelPerformance  # noqa: F401
except Exception:
    pass

def main():
    Base.metadata.create_all(bind=engine)
    print("✅ Created/verified learning & performance tables.")

if __name__ == "__main__":
    main()
