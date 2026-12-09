from services.db import Base, engine  # ensures Base is bound
import services.db.models_learning as _  # register models
Base.metadata.create_all(bind=engine)
print("Initialized learning tables.")
