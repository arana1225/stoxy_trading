"""
Comprehensive Data Leakage Detection System
=============================================

Detects multiple types of data leakage that can cause unrealistically high accuracy:
1. Temporal leakage: Using future data for predictions
2. Feature leakage: Features computed with future information
3. Target leakage: Using target or correlated future values as features
4. Corporate action leakage: Using future dividend/split announcements
5. Look-ahead bias: Information-theoretic leakage
6. Accuracy anomalies: Statistical red flags

Usage:
    from services.learning.leakage_detection import LeakageDetector, comprehensive_leakage_report
    
    detector = LeakageDetector(df, date_col='date', target_col='target', horizon=1)
    report = detector.detect_all_leakage()
    if report['has_leakage']:
        raise RuntimeError(f"Data leakage detected: {report['findings']}")
"""

import re
import numpy as np
import pandas as pd
import logging
from typing import Dict, List, Tuple, Optional, Any, Set
from pathlib import Path
import json
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

# =====================================================================
# 1. TEMPORAL LEAKAGE DETECTION
# =====================================================================

class TemporalLeakageDetector:
    """
    Detects if training/validation/test data have overlapping dates
    or if future data is used in feature computation.
    """
    
    def __init__(self, date_col: str = "date"):
        self.date_col = date_col
        self.findings = []
    
    def check_split_overlap(
        self, 
        train_df: pd.DataFrame,
        val_df: pd.DataFrame, 
        test_df: pd.DataFrame
    ) -> Dict[str, Any]:
        """Verify train/val/test sets don't overlap temporally."""
        self.findings = []
        checks_passed = True
        
        train_dates = pd.to_datetime(train_df[self.date_col])
        val_dates = pd.to_datetime(val_df[self.date_col])
        test_dates = pd.to_datetime(test_df[self.date_col])
        
        # Check train/val overlap
        if not train_df.empty and not val_df.empty:
            if train_dates.max() >= val_dates.min():
                self.findings.append(
                    f"CRITICAL: Train/Val overlap - "
                    f"train.max={train_dates.max().date()} >= "
                    f"val.min={val_dates.min().date()}"
                )
                checks_passed = False
        
        # Check val/test overlap
        if not val_df.empty and not test_df.empty:
            if val_dates.max() >= test_dates.min():
                self.findings.append(
                    f"CRITICAL: Val/Test overlap - "
                    f"val.max={val_dates.max().date()} >= "
                    f"test.min={test_dates.min().date()}"
                )
                checks_passed = False
        
        # Check embargo period (minimum 1 day gap)
        if not train_df.empty and not val_df.empty:
            gap = (val_dates.min() - train_dates.max()).days
            if gap < 1:
                self.findings.append(
                    f"WARNING: Minimal embargo between train/val - "
                    f"gap={gap} days (recommend >= 1)"
                )
        
        if not val_df.empty and not test_df.empty:
            gap = (test_dates.min() - val_dates.max()).days
            if gap < 1:
                self.findings.append(
                    f"WARNING: Minimal embargo between val/test - "
                    f"gap={gap} days (recommend >= 1)"
                )
        
        return {
            "passed": checks_passed,
            "findings": self.findings,
            "train_date_range": (train_dates.min(), train_dates.max()) if not train_df.empty else None,
            "val_date_range": (val_dates.min(), val_dates.max()) if not val_df.empty else None,
            "test_date_range": (test_dates.min(), test_dates.max()) if not test_df.empty else None,
        }
    
    def check_feature_future_references(
        self,
        df: pd.DataFrame,
        feature_cols: List[str],
        horizon: int = 1
    ) -> Dict[str, Any]:
        """
        Detect features with future references like:
        - 'close_t+1', 'return_t+5', 'target_t+21'
        - Features computed on future-looking windows
        """
        self.findings = []
        leakage_features = []
        
        # Pattern for future-pointing features
        future_pattern = re.compile(r".*_t\+\d+")
        forward_pattern = re.compile(r".*(future|forward|next|ahead).*", re.IGNORECASE)
        
        for col in feature_cols:
            if future_pattern.match(col):
                leakage_features.append(col)
                self.findings.append(f"CRITICAL: Future reference in feature '{col}'")
            elif forward_pattern.match(col):
                leakage_features.append(col)
                self.findings.append(f"WARNING: Suspicious feature name '{col}' (contains 'future/forward/next/ahead')")
        
        return {
            "passed": len(leakage_features) == 0,
            "leakage_features": leakage_features,
            "findings": self.findings,
        }


# =====================================================================
# 2. FEATURE ENGINEERING LEAKAGE DETECTION
# =====================================================================

class FeatureEngineeringLeakageDetector:
    """
    Detects leakage in how features are computed:
    - Using future corporate actions (dividends/splits announced in future)
    - Using future technical indicators
    - Using information not available at prediction time
    """
    
    def __init__(self):
        self.findings = []
    
    def check_corporate_action_timing(
        self,
        df: pd.DataFrame,
        action_cols: List[str],
        announcement_col: str = "announcement_date",
        ex_date_col: str = "ex_date",
        event_date_col: str = "event_date",
    ) -> Dict[str, Any]:
        """
        Verify corporate actions are NOT used before their announcement/ex-dates.
        
        Leakage pattern: Using dividend/split data dated 2024-01-15 to predict
        prices on 2024-01-10 (announcement hasn't happened yet).
        """
        self.findings = []
        issues = []
        
        if announcement_col not in df.columns:
            return {
                "passed": True,
                "findings": ["No announcement_date column - skipping corporate action timing check"],
                "issues": []
            }
        
        for action_col in action_cols:
            if action_col not in df.columns:
                continue
            
            # Check if action is being used before announcement
            df_copy = df.copy()
            df_copy[announcement_col] = pd.to_datetime(df_copy[announcement_col], errors='coerce')
            df_copy['date'] = pd.to_datetime(df_copy['date'], errors='coerce')
            
            # Rows where action exists but announcement is in future
            future_use = df_copy[
                (df_copy[action_col].notna()) & 
                (df_copy[announcement_col] > df_copy['date'])
            ]
            
            if not future_use.empty:
                issues.append(f"{action_col}: {len(future_use)} rows use action before announcement")
                self.findings.append(
                    f"CRITICAL: {action_col} leakage - "
                    f"{len(future_use)} rows use action before announcement date"
                )
        
        return {
            "passed": len(issues) == 0,
            "findings": self.findings,
            "issues": issues,
        }
    
    def check_indicator_lookback_consistency(
        self,
        df: pd.DataFrame,
        indicator_cols: List[str],
        min_lookback_rows: int = 20
    ) -> Dict[str, Any]:
        """
        Verify technical indicators have sufficient lookback.
        A 20-day MA computed with <20 rows suggests using future data to fill backward.
        """
        self.findings = []
        issues = []
        
        for col in indicator_cols:
            if col not in df.columns:
                continue
            
            # Count leading NaN values (legitimate lookback period)
            first_valid_idx = df[col].first_valid_index()
            if first_valid_idx is None:
                issues.append(f"{col}: All NaN - cannot verify")
                continue
            
            lookback_rows = first_valid_idx
            if lookback_rows < min_lookback_rows:
                issues.append(
                    f"{col}: Only {lookback_rows} row lookback "
                    f"(expected >= {min_lookback_rows})"
                )
                self.findings.append(
                    f"WARNING: {col} has only {lookback_rows} rows of lookback"
                )
        
        return {
            "passed": len(issues) == 0,
            "findings": self.findings,
            "issues": issues,
        }


# =====================================================================
# 3. TARGET LEAKAGE DETECTION
# =====================================================================

class TargetLeakageDetector:
    """
    Detects if the target or closely related future values are in feature set.
    Common patterns:
    - 'future_return' used as feature to predict 'return'
    - 'next_day_close' in features when predicting 'direction'
    """
    
    def __init__(self):
        self.findings = []
    
    def detect_target_like_features(
        self,
        feature_cols: List[str],
        target_col: str,
        horizon: int = 1
    ) -> Dict[str, Any]:
        """Identify features that match target patterns."""
        self.findings = []
        matches = []
        
        # Extract base target name (e.g., 'return' from 'return_t+1')
        target_base = target_col.split('_t')[0] if '_t' in target_col else target_col
        
        suspicious_patterns = [
            f"{target_base}_t\\+",  # return_t+1, return_t+5, etc.
            f"target.*{horizon}",    # target_1d, target_5d, etc.
            f"future.*{target_base}",
            f"next.*{target_base}",
            f"{target_base}_forward",
            f"{target_base}_ahead",
        ]
        
        for feat in feature_cols:
            for pattern in suspicious_patterns:
                if re.search(pattern, feat, re.IGNORECASE):
                    matches.append(feat)
                    self.findings.append(f"CRITICAL: Target-like feature '{feat}' detected")
                    break
        
        return {
            "passed": len(matches) == 0,
            "target_like_features": list(set(matches)),
            "findings": self.findings,
        }
    
    def check_information_leakage_correlation(
        self,
        X: pd.DataFrame,
        y: pd.Series,
        correlation_threshold: float = 0.95,
        top_n: int = 10
    ) -> Dict[str, Any]:
        """
        Detect features suspiciously correlated with target.
        Very high correlation (>0.95) often indicates leakage.
        """
        self.findings = []
        suspicious_features = []
        
        try:
            correlations = []
            for col in X.columns:
                try:
                    corr = X[col].corr(y)
                    if not np.isnan(corr):
                        correlations.append((col, abs(corr)))
                except:
                    pass
            
            # Sort by absolute correlation
            correlations.sort(key=lambda x: x[1], reverse=True)
            
            # Flag very high correlations
            for col, corr in correlations[:top_n]:
                if corr >= correlation_threshold:
                    suspicious_features.append(col)
                    self.findings.append(
                        f"CRITICAL: Feature '{col}' has {corr:.4f} correlation "
                        f"with target (threshold={correlation_threshold})"
                    )
            
            return {
                "passed": len(suspicious_features) == 0,
                "suspicious_features": suspicious_features,
                "top_correlations": correlations[:top_n],
                "findings": self.findings,
            }
        except Exception as e:
            return {
                "passed": True,
                "findings": [f"Could not compute correlation check: {e}"],
                "suspicious_features": [],
                "top_correlations": [],
            }


# =====================================================================
# 4. ACCURACY SANITY CHECKS
# =====================================================================

class AccuracySanityChecker:
    """
    Red flags for suspiciously high accuracy that indicate leakage.
    """
    
    def __init__(self, random_seed: int = 42):
        self.random_seed = random_seed
        self.findings = []
    
    def check_accuracy_too_high(
        self,
        train_acc: float,
        val_acc: float,
        test_acc: float,
        baseline_acc: float = 0.5,
        critical_threshold: float = 0.99,
        warning_threshold: float = 0.95,
    ) -> Dict[str, Any]:
        """
        Flag accuracies that are unrealistically high.
        """
        self.findings = []
        issues = []
        
        # Check for near-perfect accuracy
        if test_acc >= critical_threshold:
            issues.append(f"CRITICAL")
            self.findings.append(
                f"CRITICAL: Test accuracy {test_acc:.4f} >= {critical_threshold} "
                f"(almost perfect, likely leakage)"
            )
        elif test_acc >= warning_threshold:
            issues.append(f"WARNING")
            self.findings.append(
                f"WARNING: Test accuracy {test_acc:.4f} >= {warning_threshold} "
                f"(very high, possible leakage)"
            )
        
        # Check train/val/test consistency
        if train_acc > test_acc + 0.20:
            self.findings.append(
                f"WARNING: Large train/test gap - "
                f"train={train_acc:.4f}, test={test_acc:.4f} "
                f"(gap={train_acc - test_acc:.4f})"
            )
        
        # Check vs baseline
        if test_acc - baseline_acc < 0.05:
            self.findings.append(
                f"INFO: Test accuracy {test_acc:.4f} only marginally better than "
                f"baseline {baseline_acc:.4f} (may indicate weak signal)"
            )
        
        return {
            "suspicious": len(issues) > 0,
            "issues": issues,
            "train_acc": train_acc,
            "val_acc": val_acc,
            "test_acc": test_acc,
            "baseline_acc": baseline_acc,
            "findings": self.findings,
        }
    
    def check_permutation_test(
        self,
        y_true: np.ndarray,
        y_pred: np.ndarray,
        n_permutations: int = 100,
        p_value_threshold: float = 0.05
    ) -> Dict[str, Any]:
        """
        Run permutation test: shuffle target labels and re-evaluate.
        If accuracy doesn't drop significantly, indicates leakage.
        """
        self.findings = []
        
        from sklearn.metrics import accuracy_score as acc_score
        
        baseline_acc = acc_score(y_true, y_pred)
        shuffled_accs = []
        
        rng = np.random.RandomState(self.random_seed)
        for _ in range(n_permutations):
            y_shuffled = rng.permutation(y_true)
            shuffled_acc = acc_score(y_shuffled, y_pred)
            shuffled_accs.append(shuffled_acc)
        
        shuffled_accs = np.array(shuffled_accs)
        p_value = (shuffled_accs >= baseline_acc).mean()
        
        if p_value >= p_value_threshold:
            self.findings.append(
                f"CRITICAL: Permutation test p-value={p_value:.4f} >= {p_value_threshold} "
                f"(predictions not distinguishing target labels - likely leakage)"
            )
        
        return {
            "baseline_acc": baseline_acc,
            "mean_shuffled_acc": shuffled_accs.mean(),
            "std_shuffled_acc": shuffled_accs.std(),
            "p_value": p_value,
            "significant_leakage": p_value >= p_value_threshold,
            "findings": self.findings,
        }


# =====================================================================
# 5. INTEGRATED LEAKAGE DETECTOR
# =====================================================================

class LeakageDetector:
    """
    Comprehensive leakage detection system combining all checks.
    """
    
    def __init__(
        self,
        df: pd.DataFrame,
        date_col: str = "date",
        target_col: str = "target",
        horizon: int = 1,
        logger: Optional[logging.Logger] = None
    ):
        self.df = df
        self.date_col = date_col
        self.target_col = target_col
        self.horizon = horizon
        self.logger = logger or log
        
        self.temporal_detector = TemporalLeakageDetector(date_col)
        self.feature_detector = FeatureEngineeringLeakageDetector()
        self.target_detector = TargetLeakageDetector()
        self.accuracy_checker = AccuracySanityChecker()
    
    def detect_all_leakage(
        self,
        train_df: Optional[pd.DataFrame] = None,
        val_df: Optional[pd.DataFrame] = None,
        test_df: Optional[pd.DataFrame] = None,
        feature_cols: Optional[List[str]] = None,
        X_test: Optional[pd.DataFrame] = None,
        y_test: Optional[pd.Series] = None,
        y_pred: Optional[np.ndarray] = None,
        test_acc: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Run all leakage detection checks and return comprehensive report.
        """
        report = {
            "timestamp": datetime.now().isoformat(),
            "horizon": self.horizon,
            "target_col": self.target_col,
            "has_leakage": False,
            "critical_findings": [],
            "warnings": [],
            "checks": {}
        }
        
        # 1. TEMPORAL CHECK
        if train_df is not None and val_df is not None and test_df is not None:
            temporal_result = self.temporal_detector.check_split_overlap(
                train_df, val_df, test_df
            )
            report["checks"]["temporal_overlap"] = temporal_result
            if not temporal_result["passed"]:
                report["has_leakage"] = True
                report["critical_findings"].extend(temporal_result["findings"])
            self.logger.info(f"Temporal check: {temporal_result['passed']}")
        
        # 2. FUTURE REFERENCE CHECK
        if feature_cols is not None:
            future_result = self.temporal_detector.check_feature_future_references(
                self.df, feature_cols, self.horizon
            )
            report["checks"]["future_references"] = future_result
            if not future_result["passed"]:
                report["has_leakage"] = True
                report["critical_findings"].extend(future_result["findings"])
            self.logger.info(f"Future reference check: {future_result['passed']}")
        
        # 3. TARGET-LIKE FEATURES CHECK
        if feature_cols is not None:
            target_result = self.target_detector.detect_target_like_features(
                feature_cols, self.target_col, self.horizon
            )
            report["checks"]["target_like_features"] = target_result
            if not target_result["passed"]:
                report["has_leakage"] = True
                report["critical_findings"].extend(target_result["findings"])
            self.logger.info(f"Target-like features check: {target_result['passed']}")
        
        # 4. INFORMATION LEAKAGE CORRELATION CHECK
        if X_test is not None and y_test is not None:
            corr_result = self.target_detector.check_information_leakage_correlation(
                X_test, y_test
            )
            report["checks"]["correlation_leakage"] = corr_result
            if not corr_result["passed"]:
                report["warnings"].extend(corr_result["findings"])
            self.logger.info(f"Correlation check: {corr_result['passed']}")
        
        # 5. ACCURACY SANITY CHECK
        if test_acc is not None:
            acc_result = self.accuracy_checker.check_accuracy_too_high(
                train_acc=0.0,  # Placeholder
                val_acc=0.0,    # Placeholder
                test_acc=test_acc
            )
            report["checks"]["accuracy_sanity"] = acc_result
            if acc_result["suspicious"]:
                report["warnings"].extend(acc_result["findings"])
            self.logger.info(f"Accuracy sanity check: suspicious={acc_result['suspicious']}")
        
        # 6. PERMUTATION TEST
        if y_test is not None and y_pred is not None:
            try:
                perm_result = self.accuracy_checker.check_permutation_test(
                    y_test.values if hasattr(y_test, 'values') else y_test,
                    y_pred
                )
                report["checks"]["permutation_test"] = perm_result
                if perm_result["significant_leakage"]:
                    report["critical_findings"].extend(perm_result["findings"])
                    report["has_leakage"] = True
                self.logger.info(f"Permutation test: significant_leakage={perm_result['significant_leakage']}")
            except Exception as e:
                report["checks"]["permutation_test"] = {"error": str(e)}
        
        return report


# =====================================================================
# 6. REPORT GENERATION & LOGGING
# =====================================================================

def generate_leakage_report(
    report: Dict[str, Any],
    output_path: Optional[Path] = None
) -> str:
    """Generate human-readable leakage report."""
    lines = []
    lines.append("=" * 80)
    lines.append("DATA LEAKAGE DETECTION REPORT")
    lines.append("=" * 80)
    lines.append(f"Timestamp: {report['timestamp']}")
    lines.append(f"Horizon: {report['horizon']} days")
    lines.append(f"Target: {report['target_col']}")
    lines.append("")
    
    lines.append(f"HAS LEAKAGE: {'❌ YES' if report['has_leakage'] else '✅ NO'}")
    lines.append("")
    
    if report["critical_findings"]:
        lines.append("CRITICAL FINDINGS:")
        for finding in report["critical_findings"]:
            lines.append(f"  ❌ {finding}")
        lines.append("")
    
    if report["warnings"]:
        lines.append("WARNINGS:")
        for warning in report["warnings"]:
            lines.append(f"  ⚠️  {warning}")
        lines.append("")
    
    lines.append("DETAILED CHECKS:")
    for check_name, result in report["checks"].items():
        if isinstance(result, dict):
            status = "✅ PASS" if result.get("passed", not result.get("suspicious", False)) else "❌ FAIL"
            lines.append(f"  [{status}] {check_name}")
    
    lines.append("=" * 80)
    
    report_text = "\n".join(lines)
    
    if output_path:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            f.write(report_text)
            f.write("\n\nJSON DETAILS:\n")
            f.write(json.dumps(report, indent=2, default=str))
    
    return report_text


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    print("Leakage detection module loaded")
