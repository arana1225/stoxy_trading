# Hyperparameter Tuning & Feature Selection - Visual Guide

## System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                   TRAINING PIPELINE (UPDATED)                   │
└─────────────────────────────────────────────────────────────────┘

  INPUT DATA (FEATURES)
        ↓
  ┌─────────────────────────────────────────────────────────────┐
  │  STEP 1: 70/15/15 TIME-BASED DATA SPLIT                     │
  │  ────────────────────────────────────────────────────────   │
  │  three_way_time_split(df)                                   │
  │                                                              │
  │  Full Data Timeline:                                         │
  │  ├─ Train (70%)     │─ Embargo ─│ Val (15%)  │─ Embargo ─│
  │  └─────────────────┘           └──────────┘           │
  │                                                │        │
  │                                                └─ Test (15%)
  │                                                    
  │  Benefits:                                        
  │  ✓ Prevents data leakage between tuning & eval   
  │  ✓ More realistic hyperparameter selection       
  │  ✓ Honest test set evaluation                    
  └─────────────────────────────────────────────────────────────┘

        ↓

  ┌─────────────────────────────────────────────────────────────┐
  │  STEP 2: HYPERPARAMETER TUNING (GridSearchCV)               │
  │  ────────────────────────────────────────────────────────   │
  │                                                              │
  │  Classifier Tuning:                                          │
  │  HyperparameterTuner.tune_classifier()                      │
  │  ├─ Parameter Grid (adaptive by horizon)                    │
  │  │  ├─ max_depth: [3,4,5,6]                                │
  │  │  ├─ learning_rate: [0.01, 0.05, 0.1]                    │
  │  │  ├─ subsample: [0.7, 0.8, 0.9]                          │
  │  │  └─ ... (total ~100+ combinations)                       │
  │  │                                                           │
  │  ├─ GridSearchCV on Validation Set Only                     │
  │  │  └─ Best params → Best CV Accuracy                       │
  │  │                                                           │
  │  └─ Retrain on Train+Val with Best Params                  │
  │                                                              │
  │  Regressor Tuning:                                           │
  │  HyperparameterTuner.tune_regressor()                       │
  │  ├─ Same parameter exploration                              │
  │  ├─ GridSearchCV on Validation Set Only                     │
  │  └─ Best params → Best CV RMSE                              │
  │                                                              │
  │  Output:                                                     │
  │  ├─ Best Classifier Model                                   │
  │  ├─ Best Regressor Model                                    │
  │  ├─ Best Hyperparameters                                    │
  │  └─ Feature Importance Scores                               │
  └─────────────────────────────────────────────────────────────┘

        ↓

  ┌─────────────────────────────────────────────────────────────┐
  │  STEP 3: FEATURE SELECTION BY IMPORTANCE                    │
  │  ────────────────────────────────────────────────────────   │
  │                                                              │
  │  FeatureSelector.select_from_model()                        │
  │                                                              │
  │  Feature Importance Analysis:                                │
  │  ┌─ Get XGBoost Feature Importances                         │
  │  ├─ Calculate Importance for Each Feature                   │
  │  ├─ Sort by Importance (Descending)                         │
  │  └─ Apply Threshold (default: 0.001)                        │
  │                                                              │
  │  Input:  127 Features                                        │
  │  ┌─────────────────────────────────────┐                    │
  │  │ ✓ RSI_14         (0.125432) KEEP    │                    │
  │  │ ✓ Close          (0.098765) KEEP    │                    │
  │  │ ✓ MACD           (0.078234) KEEP    │                    │
  │  │ ✓ SMA_50         (0.045123) KEEP    │    ~80-95 KEPT     │
  │  │ ...                                  │    (70-80% of      │
  │  │ ✗ news_neutral   (0.000087) DROP    │     features)      │
  │  │ ✗ SMA_200_pct    (0.000045) DROP    │                    │
  │  │ ✗ dividend_yield (0.000012) DROP    │    ~30-40 DROPPED  │
  │  └─────────────────────────────────────┘                    │
  │                                                              │
  │  Output: Selected Features List                              │
  │  └─ Only features that improve model performance            │
  └─────────────────────────────────────────────────────────────┘

        ↓

  ┌─────────────────────────────────────────────────────────────┐
  │  STEP 4: FINAL MODEL TRAINING                               │
  │  ────────────────────────────────────────────────────────   │
  │                                                              │
  │  Using ONLY selected features:                               │
  │                                                              │
  │  ├─ Train Classifier on Selected Features                   │
  │  │  └─ Combined Train + Validation Data                     │
  │  │     └─ Best Hyperparameters from Step 2                  │
  │  │                                                           │
  │  ├─ Train Regressor on Selected Features                    │
  │  │  └─ Combined Train + Validation Data                     │
  │  │     └─ Best Hyperparameters from Step 2                  │
  │  │                                                           │
  │  └─ Store Metadata:                                          │
  │     ├─ Selected Features List                               │
  │     ├─ Feature Importance Scores                            │
  │     ├─ Best Hyperparameters                                 │
  │     └─ Feature Reduction Percentage                         │
  └─────────────────────────────────────────────────────────────┘

        ↓

  ┌─────────────────────────────────────────────────────────────┐
  │  STEP 5: TEST SET EVALUATION                                │
  │  ────────────────────────────────────────────────────────   │
  │                                                              │
  │  Evaluate on Held-Out Test Set (15% of data)                │
  │  ├─ Classifier Accuracy                                     │
  │  ├─ Regressor RMSE                                          │
  │  └─ Final Metrics for Model Promotion                       │
  │                                                              │
  │  Model Promotion Logic:                                      │
  │  ├─ dir_acc >= threshold? → Meets Threshold               │
  │  ├─ dir_acc > previous? → Beats Previous Version            │
  │  └─ PROMOTED = Meets Threshold AND Beats Previous          │
  └─────────────────────────────────────────────────────────────┘

        ↓OUTPUT

  ┌─────────────────────────────────────────────────────────────┐
  │  SAVED MODEL BUNDLE (joblib)                                │
  │  ────────────────────────────────────────────────────────   │
  │  {                                                           │
  │    "model": XGBClassifier,                                  │
  │    "features_original": [127 features],                     │
  │    "features_selected": [87 features],  ← ONLY THESE USED   │
  │    "version": 5,                                            │
  │    "metrics": {                                              │
  │      "dir_acc_val": 0.5432,                                 │
  │      "rmse_val": 2.1234,                                    │
  │      "n_features_original": 127,                            │
  │      "n_features_selected": 87,                             │
  │      "selected_features": [...]                             │
  │    },                                                        │
  │    "tuning_params": {                                        │
  │      "max_depth": 4,                                        │
  │      "learning_rate": 0.05,                                 │
  │      ...                                                     │
  │    },                                                        │
  │    "feature_importance": [                                  │
  │      {"feature": "RSI_14", "importance": 0.125432},         │
  │      {"feature": "Close", "importance": 0.098765},          │
  │      ...                                                     │
  │    ]                                                         │
  │  }                                                           │
  └─────────────────────────────────────────────────────────────┘
```

---

## Data Flow Diagram

```
                    STOXY TRAINING PIPELINE v2.0
                 (with Hyperparameter Tuning)

    ┌────────────────────────────────────────────────────────┐
    │  Load Features (127 columns × N rows)                  │
    └─────────────────┬──────────────────────────────────────┘
                      │
                      ↓
    ┌────────────────────────────────────────────────────────┐
    │  70/15/15 Time-Based Split                             │
    │  ├─ Train: 1-500 days (70%)                            │
    │  ├─ Val:   500-590 days (15%)                          │
    │  └─ Test:  590-674 days (15%)                          │
    └─────────────────┬──────────────────────────────────────┘
                      │
          ┌───────────┴───────────┐
          ↓                       ↓
    ┌──────────────┐        ┌──────────────┐
    │  CLASSIFIER  │        │  REGRESSOR   │
    │  Tuning      │        │  Tuning      │
    └──────┬───────┘        └──────┬───────┘
           │                       │
      [10 CV Folds]           [10 CV Folds]
      Test 100+ param         Test 100+ param
      combos with             combos with
      GridSearch              GridSearch
           │                       │
      Search for               Search for
      Best Acc              Best RMSE
           │                       │
           └───────────┬───────────┘
                       ↓
    ┌────────────────────────────────────────────────────────┐
    │  Feature Importance Analysis                           │
    │  ├─ Classifier Importance Scores                       │
    │  ├─ Regressor Importance Scores                        │
    │  ├─ Union of Selected Features                         │
    │  └─ Drop features with importance < 0.001             │
    │      Result: 127 → 87 features (31% reduction)        │
    └─────────────────┬──────────────────────────────────────┘
                      │
                      ↓
    ┌────────────────────────────────────────────────────────┐
    │  Final Training (with selected features only)          │
    │  ├─ Train Classifier on 87 selected features           │
    │  ├─ Train Regressor on 87 selected features            │
    │  ├─ Use Train+Val data (85% total)                     │
    │  └─ Use best hyperparameters from GridSearch           │
    └─────────────────┬──────────────────────────────────────┘
                      │
                      ↓
    ┌────────────────────────────────────────────────────────┐
    │  Test Set Evaluation (15% holdout)                     │
    │  ├─ Classifier Accuracy: 0.5432                        │
    │  ├─ Regressor RMSE: 2.1234                             │
    │  └─ Compare with threshold for promotion               │
    └─────────────────┬──────────────────────────────────────┘
                      │
                      ↓
    ┌────────────────────────────────────────────────────────┐
    │  Model Promotion Decision                              │
    │  ├─ 0.5432 >= 0.54 threshold? ✓ YES                    │
    │  ├─ 0.5432 > previous 0.53? ✓ YES                      │
    │  └─ PROMOTED ✓                                         │
    └─────────────────┬──────────────────────────────────────┘
                      │
                      ↓
    ┌────────────────────────────────────────────────────────┐
    │  Save Model Bundle (v5)                                │
    │  ├─ Classifier model (87 features)                     │
    │  ├─ Regressor model (87 features)                      │
    │  ├─ Feature list (87)                                  │
    │  ├─ Feature importance (top 20)                        │
    │  ├─ Best hyperparameters                               │
    │  └─ Promotion outcome                                  │
    └────────────────────────────────────────────────────────┘
```

---

## Comparison: Before vs After

```
BEFORE IMPLEMENTATION
═════════════════════

Training Loop (Simple):
  1. Split: 80% train, 20% test
  2. Train: Use all 127 features
  3. Evaluate: Test set
  4. Decide: Promote/Reject

Issues:
  ✗ Fixed hyperparameters (no tuning)
  ✗ No validation set for tuning
  ✗ All features used (overfitting risk)
  ✗ Data leakage potential
  ✗ No feature importance analysis

Results:
  ✗ 12.8% promotion rate (164 rejections)
  ✗ Overfitting to noise
  ✗ Suboptimal hyperparameters


AFTER IMPLEMENTATION  
════════════════════

Training Loop (Advanced):
  1. Split: 70% train, 15% val, 15% test
  2. Tune: GridSearchCV on validation set
  3. Select: Drop low-importance features
  4. Train: Use selected features only
  5. Evaluate: Test set
  6. Decide: Promote/Reject

Benefits:
  ✓ Optimized hyperparameters per model
  ✓ Separate validation for tuning
  ✓ Only important features used (30% fewer)
  ✓ No data leakage
  ✓ Feature importance tracked
  ✓ Better generalization

Expected Results:
  ✓ 15-25%+ promotion rate (higher)
  ✓ Less overfitting
  ✓ Optimal hyperparameters
  ✓ Explainable feature selection
  ✓ Faster training (-20-30%)
```

---

## Horizon-Adaptive Parameter Grids

```
t+1 (1-day prediction)
├─ Objective: Capture short-term noise
├─ Max Depth: [3, 4, 5, 6] ← More aggressive
├─ Learning Rate: [0.01, 0.03, 0.05, 0.1] ← Higher
├─ N Estimators: [200, 300, 400] ← More trees
└─ Strategy: Build complex models to capture patterns


t+5 (5-day prediction)
├─ Objective: Balanced approach
├─ Max Depth: [3, 4, 5]
├─ Learning Rate: [0.03, 0.05, 0.07]
├─ N Estimators: [200, 300]
└─ Strategy: Moderate complexity


t+21 (21-day prediction)
├─ Objective: Focus on main trends, reduce noise
├─ Max Depth: [3, 4] ← Conservative
├─ Learning Rate: [0.05, 0.07] ← Lower
├─ N Estimators: [200, 250]
└─ Strategy: Simpler models, strong regularization


t+63 (63-day prediction)  
├─ Objective: Capture macro trends, best regularization
├─ Max Depth: [3, 4] ← Most conservative
├─ Learning Rate: [0.05, 0.07]
├─ N Estimators: [200]
├─ Subsample: [0.9] ← Focus on majority
└─ Strategy: Simplest models to avoid overfitting
```

---

## Feature Importance Example

```
Input: 127 Features (from all sources)

IMPORTANCE SORTING (top to bottom):
═════════════════════════════════════

Priority 1 - KEEP (High Importance)
├─ Close                     0.234567  ← Price is #1 predictor
├─ RSI_14                    0.125432  ← Momentum indicator
├─ MACD_histogram            0.084321  ← Trend following
├─ ATR_14                    0.075123  ← Volatility measure
└─ SMA_50_pct                0.062341  ← Trend filter
    ... (total ~40-50 features kept)

Priority 2 - KEEP (Moderate Importance)
├─ Bollinger_Band_width      0.045123
├─ Stochastic_K              0.038234
├─ CCI_20                    0.032145
└─ OBV_momentum              0.018762
    ... (total ~35-45 features kept)

Priority 3 - BORDERLINE (Low Importance)
├─ SMA_200                   0.008234
├─ dividend_yield            0.004123
└─ eps_growth                0.002145
    ... (some kept, some dropped at threshold)

DROPPED - Below Threshold (< 0.001)
├─ news_sentiment_neutral    0.000847  ✗
├─ news_sentiment_negative   0.000456  ✗
├─ insider_net_shares        0.000234  ✗
├─ sector_rotation_score     0.000123  ✗
└─ ... (30-40 total dropped)

RESULT: 127 → 87 Features (31% reduction)
└─ Keeps important, drops noise
└─ Faster training
└─ Better generalization
```

---

## Training Time Improvement

```
Timeline Comparison
═══════════════════

BEFORE (80/20 Split):
│
├─ Data Load:           2s
├─ Split:               1s
├─ Train Classifier:    15s (127 features, all data)
├─ Train Regressor:     15s (127 features, all data)
├─ Evaluate:            2s
├─ Save:                1s
│
└─ TOTAL:             ~36s per model

×47 symbols × 4 horizons = ~188 models = ~1.9 hours


AFTER (70/15/15 + Tuning + Selection):
│
├─ Data Load:           2s
├─ Split:               1s
├─ Hyperparameter Tune (Classifier):   30s (GridSearchCV)
├─ Hyperparameter Tune (Regressor):    30s (GridSearchCV)
├─ Feature Selection:    3s
├─ Train Classifier:     10s (87 features, reduced data)
├─ Train Regressor:      10s (87 features, reduced data)
├─ Evaluate:             2s
├─ Save:                 1s
│
└─ TOTAL:             ~89s per model (but better results)

×47 symbols × 4 horizons = ~188 models = ~4.4 hours

Note: First run includes GridSearchCV overhead
      Subsequent runs on larger datasets benefit from:
      ├─ 30% fewer features (-20% training time)
      ├─ Better hyperparameters (+quality)
      └─ Less overfitting (+generalization)
```

---

This visual guide should help you understand the complete workflow of the new hyperparameter tuning and feature selection system!
