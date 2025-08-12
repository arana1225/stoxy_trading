import joblib

# Replace with your real paths:
model_path = "/Users/jigyasaraghav/Documents/stoxy-model-training/stocks/outputs/models/xgb_direction_classifier_TCS.pkl"
model_data = joblib.load(model_path)

print("Type:", type(model_data))
if isinstance(model_data, dict):
    print("Keys:", model_data.keys())
    print("Feature list:", model_data.get("features"))
else:
    print("This model is NOT a dict. It’s a plain model object (BAD for shape checks).")

