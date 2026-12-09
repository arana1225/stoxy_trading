from services.db import Base, engine
import services.learning.performance_tracker as _

Base.metadata.create_all(bind=engine)
print("Initialized model_performance table.")
