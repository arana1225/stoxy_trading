# Data Leakage Prevention System
## Complete Guide for Stoxy Model Training

**Created:** April 26, 2026  
**Purpose:** Prevent data leakage that causes unrealistically high model accuracy (e.g., 100%)

---

## 📋 What is Data Leakage?

Data leakage occurs when information from outside the training period leaks into features or targets, allowing models to achieve unrealistically high accuracy on test data while failing in production.

**RED FLAG SYMPTOM: 100% accuracy on test set**

---

## 🚨 Common Data Leakage Patterns in Stock Trading

### 1. **Temporal Leakage: Using Future Data**
```python
# ❌ BAD: Using tomorrow's close to predict today
X_train = df[['close_t+1', 'volume']]  # close_t+1 is the FUTURE
y_train = df['direction']  # predict if direction goes up

# ✅ GOOD: Only use past and current data
X_train = df[['close', 'volume', 'ma_20']]  # All available at decision time
y_train = df['direction_t+1']  # Target is future (that's OK)
```

### 2. **Corporate Action Leakage: Using Future Announcements**
```python
# ❌ BAD: Using dividend announced tomorrow
features['dividend'] = future_dividend_announcement  # Announced after prediction

# ✅ GOOD: Use ex-dividend date only if available before trade
features['dividend'] = historical_dividend  # Only use announced dividends
```

### 3. **Target Leakage: Using Target or Its Function as Feature**
```python
# ❌ BAD: Using next-day return to predict return
X = df[['return_t+1', 'volume']]  # return_t+1 is the target!
y = df['return']

# ✅ GOOD: Use only historical information
X = df[['return', 'volume', 'rsi']]  # All past indicators
y = df['return_t+1']  # Future is target
```

### 4. **Look-ahead Bias: Information Not Available Yet**
```python
# ❌ BAD: Using indicator computed on future data
ma_20 = df['close'].rolling(20).mean()  # Uses 10 future days to compute current

# ✅ GOOD: Use only lookback windows
ma_20 = df['close'].rolling(20, min_periods=20).mean()  # Must have 20 past days
```

---

## ✅ The Two-Module Leakage Detection System

### **Module 1: leakage_detection.py**
Comprehensive leakage detector with 6 checks:

```python
from services.learning.leakage_detection import LeakageDetector, generate_leakage_report

# Create detector
detector = LeakageDetector(
    df=your_data,
    date_col='date',
    target_col='direction',
    horizon=1  # 1-day prediction
)

# Run all checks
report = detector.detect_all_leakage(
    train_df=train,
    val_df=val,
    test_df=test,
    feature_cols=X.columns,
    X_test=X_test,
    y_test=y_test,
    y_pred=model_predictions,
    test_acc=accuracy_score(y_test, y_pred)
)

# Generate report
report_text = generate_leakage_report(report, output_path="leakage_report.txt")

# Check results
if report['has_leakage']:
    raise RuntimeError(f"⚠️ LEAKAGE DETECTED:\n{report['critical_findings']}")
```

**Checks Performed:**
1. ✅ Temporal overlap detection
2. ✅ Future feature references (`_t+N` patterns)
3. ✅ Target-like features in X
4. ✅ Information leakage via high correlation (>0.95)
5. ✅ Accuracy sanity checks (flags >99%)
6. ✅ Permutation test (shuffle target labels)

---

### **Module 2: corporate_action_validator.py**
Validates corporate action timing:

```python
from services.learning.corporate_action_validator import CorporateActionTimingValidator

validator = CorporateActionTimingValidator()

# Check dividend timing
div_result = validator.validate_dividend_timing(
    df=features,
    date_col='date',
    dividend_col='dividend',
    announcement_col='announcement_date',
    ex_date_col='ex_date'
)

if not div_result['passed']:
    print(f"❌ Dividend leakage: {div_result['issues']}")

# Check split timing
split_result = validator.validate_split_timing(
    df=features,
    date_col='date',
    split_col='split_ratio',
    announcement_col='split_announcement_date'
)

if not split_result['passed']:
    print(f"❌ Split leakage: {split_result['issues']}")

# Check forward-filling is correct
forward_result = validator.validate_forward_fill_correctness(
    df=features,
    date_col='date',
    dividend_col='dividend',
    ex_date_col='ex_date',
    max_forward_days=1  # Should forward fill for only 1 day
)
```

---

## 🔍 Six-Check Leakage Detection System

### **Check 1: Temporal Overlap Detection**
Ensures train/val/test sets don't overlap chronologically.

**What it checks:**
- Train max date < Val min date
- Val max date < Test min date
- Minimum 1-day embargo between sets

**How to pass:**
```python
# Use sequential time-based splits
train_end_idx = int(0.70 * len(df))
val_end_idx = train_end_idx + int(0.15 * len(df))

train = df[:train_end_idx]
val = df[train_end_idx:val_end_idx]
test = df[val_end_idx:]

# Verify
assert train['date'].max() < val['date'].min()
assert val['date'].max() < test['date'].min()
```

---

### **Check 2: Future Feature References**
Detects columns like `close_t+1`, `future_return`, etc.

**What it checks:**
- Columns matching pattern `*_t+<number>`
- Columns containing "future", "forward", "next", "ahead"

**How to pass:**
```python
# ✅ Good feature names
'rsi_14'
'ma_20'
'momentum_10'
'return_1d'  # This is OK - means 1-day return

# ❌ Bad feature names
'close_t+1'  # Future close
'return_t+5'  # Future return
'future_price'
'next_day_close'
```

---

### **Check 3: Target-Like Features**
Detects if target or its future values are in the feature set.

**What it checks:**
- Features matching target column name + future suffix
- Very high correlation with target (>0.95)

**How to pass:**
```python
# Ensure target isn't in features
forbidden_features = [col for col in X.columns if 'target' in col.lower()]
X = X.drop(columns=forbidden_features)

# Check correlations
for col in X.columns:
    corr = X[col].corr(y)
    if abs(corr) > 0.95:
        print(f"⚠️ WARNING: {col} has very high correlation {corr:.3f} with target")
        # Investigate this feature for leakage
```

---

### **Check 4: Information Leakage Correlation**
Flags features with suspiciously high correlation to target.

**What it checks:**
- Feature correlation with target >= 0.95 (critical threshold)
- Top correlations for investigation

**Red flag examples:**
- `price_change` correlated 0.99 with `direction` (likely is the direction!)
- `future_announcement` correlated 0.98 with `price_move` (future info)

**How to pass:**
```python
# Review feature-target correlations
correlations = {}
for col in X.columns:
    corr = X[col].corr(y)
    if abs(corr) > 0.80:  # Even 0.80 is suspicious
        print(f"⚠️ Investigate: {col} (corr={corr:.3f})")
        correlations[col] = corr

# Manually verify each high-correlation feature
# Ask: "Is this information available at prediction time?"
```

---

### **Check 5: Accuracy Sanity Check**
Flags unrealistically high accuracy (>95-99%).

**What it checks:**
- Test accuracy >= 99% (critical)
- Test accuracy >= 95% (warning)
- Large gap between train and test accuracy (overfitting indicator)

**Real-world benchmarks:**
- Stock direction prediction: 52-58% (coin flip is 50%)
- With strong signals: 60-65%
- >75% is extremely rare and suspicious

**How to pass:**
```python
# If test_acc > 0.95, investigate immediately
if test_accuracy > 0.95:
    raise RuntimeError(
        f"Test accuracy {test_accuracy:.3f} looks unrealistic. "
        "Likely data leakage. Check features for future information."
    )

# Compare to baseline
baseline = (y_test.value_counts() / len(y_test)).max()  # Most common class
print(f"Baseline accuracy: {baseline:.3f}")
print(f"Test accuracy: {test_accuracy:.3f}")
print(f"Improvement: {test_accuracy - baseline:.3f}")

# Improvement should be modest (5-15%)
if test_accuracy - baseline > 0.20:
    print("⚠️ Warning: Unusually high improvement over baseline")
```

---

### **Check 6: Permutation Test**
Shuffles target labels and re-evaluates. If accuracy doesn't drop, indicates leakage.

**What it checks:**
- Predicted values should NOT correlate with shuffled targets
- Statistical test: p-value >= 0.05 means predictions are random

**How to pass:**
```python
# This is automatic in LeakageDetector.detect_all_leakage()
# But you can also run manually:

from services.learning.leakage_detection import AccuracySanityChecker

checker = AccuracySanityChecker()
perm_result = checker.check_permutation_test(
    y_test.values,
    y_pred,
    n_permutations=100
)

# p_value should be << 0.05 (predictions ARE distinguishing labels)
if perm_result['p_value'] >= 0.05:
    print("❌ CRITICAL: Permutation test failed!")
    print(f"p-value={perm_result['p_value']:.4f} indicates predictions random")
```

---

## 📊 Corporate Action Timing Validation

### **Dividend Leakage Prevention**

```python
# ❌ BAD: Using payment date
features['dividend_paid'] = df['payment_date']  # Future information!

# ✅ GOOD: Use only ex-dividend dates
features['dividend_ex_date'] = df['ex_date']  # On/before which you own stock

# ✅ BETTER: Only flag if ex-date has passed
features['div_ex_today'] = (df['date'] == df['ex_date']).astype(int)
features['div_after_ex'] = (df['date'] >= df['ex_date']).astype(int)
```

### **Stock Split Leakage Prevention**

```python
# ❌ BAD: Using split ratio from future announcement
features['split_ratio'] = df['future_split_ratio']  # Not announced yet!

# ✅ GOOD: Only use splits already announced and effective
features['split_ratio'] = df['historical_split_ratio']  # Already happened
features['split_applied'] = (df['date'] >= df['split_effective_date']).astype(int)
```

### **Forward-Filling Rules**

```python
# ❌ BAD: Forward-filling dividend for weeks
dividend_filled = df['dividend'].fillna(method='ffill', limit=None)  # Too long!

# ✅ GOOD: Forward-fill only for 1-2 business days (ex-dividend period)
dividend_filled = df['dividend'].fillna(method='ffill', limit=1)  # Only 1 day

# ✅ BEST: Use explicit logic
dividend_filled = df['dividend'].fillna(0)  # No forward-fill, use 0
# OR
df['dividend_flag'] = (df['dividend'] > 0).astype(int)
df['days_since_dividend'] = df['dividend_flag'].rolling(window=5).max()
```

---

## 🛠️ Integration with Training Pipeline

### **Step 1: Add Leakage Check After Feature Engineering**

Edit `pipelines/training_stocks_pipeline.py`:

```python
from services.learning.leakage_detection import LeakageDetector, generate_leakage_report
from services.learning.corporate_action_validator import CorporateActionLeakageReport

# After building features, before training
logger.info("Step 3: Checking for data leakage")

# Load feature data
X_features = pd.read_parquet(f"{base_dir}/features/{ticker}_features.parquet")

# Detect leakage
detector = LeakageDetector(
    df=X_features,
    date_col='date',
    target_col='direction',
    horizon=1
)

# Check feature references
future_check = detector.temporal_detector.check_feature_future_references(
    X_features, 
    X_features.columns.tolist(),
    horizon=1
)

if not future_check['passed']:
    logger.error(f"❌ Future references detected: {future_check['leakage_features']}")
    raise RuntimeError("Data leakage: Future features in dataset")

# Check corporate actions
corp_validator = CorporateActionLeakageReport(output_dir=f"{base_dir}/validation")
corp_report = corp_validator.generate_full_report(
    X_features,
    date_col='date',
    dividend_col='dividend',
    split_col='split_ratio'
)
logger.info(f"Corporate action validation:\n{corp_report}")

logger.info("✅ Leakage checks passed - safe to proceed with training")
```

### **Step 2: Add Leakage Check During Model Training**

Edit `stocks/models/train_xgboost_model.py`:

```python
from services.learning.leakage_detection import LeakageDetector, generate_leakage_report

# After training and getting predictions
logger.info("Checking for leakage in model predictions...")

detector = LeakageDetector(
    df=test_df,
    date_col='date',
    target_col='direction',
    horizon=1
)

leakage_report = detector.detect_all_leakage(
    train_df=train_df,
    val_df=val_df,
    test_df=test_df,
    feature_cols=X_test.columns,
    X_test=X_test,
    y_test=y_test,
    y_pred=model.predict(X_test),
    test_acc=accuracy_score(y_test, model.predict(X_test))
)

report_text = generate_leakage_report(
    leakage_report,
    output_path=f"{base_dir}/logs/leakage_report_{ticker}_{horizon}d.txt"
)

logger.warning(report_text)

# Block promotion if leakage detected
if leakage_report['has_leakage']:
    logger.error(f"❌ DATA LEAKAGE DETECTED - BLOCKING MODEL PROMOTION")
    logger.error(f"Critical findings: {leakage_report['critical_findings']}")
    return None  # Reject model

logger.info("✅ Leakage checks passed - model safe to promote")
```

---

## 📋 Pre-Training Checklist

Before running `training_stocks_pipeline.py`, verify:

```
□ Time-based splits created (70/15/15 train/val/test)
□ No overlapping dates between train/val/test
□ No columns matching pattern *_t+<N>
□ No 'future', 'forward', 'next', 'ahead' in feature names
□ Target column not in feature set
□ Corporate actions only use announcement/ex-dates (NOT payment dates)
□ Dividend forward-fill limited to 1-2 days
□ Split adjustments applied retroactively (backward, not forward)
□ All features computed using only past data
□ Feature correlations with target < 0.95 (except target itself)
□ Test accuracy 52-65% (reasonable for stock prediction)
□ Permutation test p-value < 0.05 (predictions distinguish labels)
```

---

## 🔴 CRITICAL: What 100% Accuracy Means

If your model ever achieves **100% or near-100% accuracy**:

1. **STOP IMMEDIATELY** - Do NOT use this model
2. **Check for leakage** - Run leakage detection suite
3. **Most likely causes:**
   - Using target value or future version as feature
   - Using future announcements in features
   - Not properly splitting train/val/test
   - Using future price movements in technical indicators

4. **Investigation steps:**
   ```python
   # Check 1: Are target-like features present?
   bad_features = [col for col in X.columns if 'target' in col or 'future' in col]
   
   # Check 2: Review feature-target correlations
   correlations = X.corr(y).sort_values(ascending=False)
   print(correlations[correlations > 0.95])  # Should be empty
   
   # Check 3: Do dates overlap?
   print(f"Train max: {train_df['date'].max()}")
   print(f"Test min: {test_df['date'].min()}")
   assert train_df['date'].max() < test_df['date'].min()
   
   # Check 4: Run full leakage detection
   report = detector.detect_all_leakage(...)
   ```

---

## 📚 References

- Kaggle: "Leakage in Machine Learning" blog posts
- MLExplore: "Data leakage" guide
- Academic: "Temporal data mining: challenges and approaches"

---

## 🎯 Summary

**The system provides:**
1. ✅ Temporal leakage detection (no date overlap)
2. ✅ Feature leakage detection (no future references)
3. ✅ Target leakage detection (no target in features)
4. ✅ Information leakage detection (no high correlations)
5. ✅ Accuracy sanity checks (realistic ranges)
6. ✅ Permutation tests (statistical validation)
7. ✅ Corporate action timing validation (dividend/split safety)

**Integration points:**
- Before training: Check feature engineering for leakage
- During training: Validate train/val/test splits
- After training: Check model predictions for leakage
- Always: Generate reports and block suspicious models

**Remember:** Perfect accuracy in ML is not a feature - it's a bug! 🐛

