"""
Corporate Action Timing Validator
===================================

Prevents data leakage through corporate actions (dividends, splits).

Common leakage patterns:
1. Using dividend payment date to predict prices before announcement
2. Using ex-dividend date in features computed before announcement
3. Using split ratio before split is publicly announced
4. Not forward-filling dividend dates correctly

This module ensures:
- Features use announcement/ex-dates, NOT payment dates
- Features only use corporate actions available at prediction time
- Proper temporal alignment between feature and target
"""

import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Tuple, Optional, Any
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)


class CorporateActionTimingValidator:
    """
    Validates that corporate actions don't leak future information.
    """
    
    def __init__(self, logger: Optional[logging.Logger] = None):
        self.logger = logger or log
        self.findings = []
    
    def validate_dividend_timing(
        self,
        df: pd.DataFrame,
        date_col: str = "date",
        dividend_col: str = "dividend",
        announcement_col: Optional[str] = None,
        ex_date_col: Optional[str] = None,
        payment_col: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ensure dividend features don't use information from future announcements.
        
        Correct approach:
        - Use ex-dividend date (the cutoff for ownership)
        - Never use payment date (pure future information)
        
        Args:
            df: Feature dataframe with dates
            date_col: Name of prediction date column
            dividend_col: Name of dividend feature column
            announcement_col: Column containing announcement date (optional)
            ex_date_col: Column containing ex-dividend date (optional)
            payment_col: Column containing payment date (optional)
        
        Returns:
            Dict with validation results and findings
        """
        self.findings = []
        issues = []
        
        # Check 1: If using payment date as feature (bad)
        if payment_col and payment_col in df.columns:
            df_copy = df.copy()
            df_copy[date_col] = pd.to_datetime(df_copy[date_col], errors='coerce')
            df_copy[payment_col] = pd.to_datetime(df_copy[payment_col], errors='coerce')
            
            future_payment = df_copy[
                (df_copy[payment_col].notna()) & 
                (df_copy[payment_col] > df_copy[date_col])
            ]
            
            if not future_payment.empty:
                issues.append(f"payment_date leakage: {len(future_payment)} rows")
                self.findings.append(
                    f"CRITICAL: Using payment date as feature - "
                    f"{len(future_payment)} rows use future payment dates"
                )
        
        # Check 2: If using announcement date without filtering
        if announcement_col and announcement_col in df.columns:
            df_copy = df.copy()
            df_copy[date_col] = pd.to_datetime(df_copy[date_col], errors='coerce')
            df_copy[announcement_col] = pd.to_datetime(df_copy[announcement_col], errors='coerce')
            
            future_announcement = df_copy[
                (df_copy[announcement_col].notna()) & 
                (df_copy[announcement_col] > df_copy[date_col])
            ]
            
            if not future_announcement.empty:
                issues.append(f"announcement leakage: {len(future_announcement)} rows")
                self.findings.append(
                    f"CRITICAL: Using announcement before it happens - "
                    f"{len(future_announcement)} rows use future announcements"
                )
        
        # Check 3: Ex-date should be on or after announcement, before payment
        if ex_date_col and announcement_col:
            if ex_date_col in df.columns and announcement_col in df.columns:
                df_copy = df.copy()
                df_copy[ex_date_col] = pd.to_datetime(df_copy[ex_date_col], errors='coerce')
                df_copy[announcement_col] = pd.to_datetime(df_copy[announcement_col], errors='coerce')
                
                bad_order = df_copy[
                    (df_copy[ex_date_col].notna()) & 
                    (df_copy[announcement_col].notna()) & 
                    (df_copy[ex_date_col] < df_copy[announcement_col])
                ]
                
                if not bad_order.empty:
                    issues.append(f"ex-date/announcement order: {len(bad_order)} rows")
                    self.findings.append(
                        f"WARNING: Ex-date before announcement in {len(bad_order)} rows "
                        f"(should be after announcement)"
                    )
        
        return {
            "passed": len(issues) == 0,
            "issues": issues,
            "findings": self.findings,
        }
    
    def validate_split_timing(
        self,
        df: pd.DataFrame,
        date_col: str = "date",
        split_col: str = "split_ratio",
        announcement_col: Optional[str] = None,
        effective_date_col: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ensure stock split features don't leak future information.
        
        Correct approach:
        - Use effective date (when split takes effect)
        - Apply split adjustments retroactively (backward, not forward)
        - Never use split announced in future
        
        Args:
            df: Feature dataframe
            date_col: Name of prediction date column
            split_col: Name of split feature column
            announcement_col: Column with announcement date
            effective_date_col: Column with effective date
        
        Returns:
            Dict with validation results
        """
        self.findings = []
        issues = []
        
        # Check 1: Using split announced in future
        if announcement_col and announcement_col in df.columns:
            df_copy = df.copy()
            df_copy[date_col] = pd.to_datetime(df_copy[date_col], errors='coerce')
            df_copy[announcement_col] = pd.to_datetime(df_copy[announcement_col], errors='coerce')
            
            future_announcement = df_copy[
                (df_copy[split_col].notna()) & 
                (df_copy[announcement_col] > df_copy[date_col])
            ]
            
            if not future_announcement.empty:
                issues.append(f"split announcement leakage: {len(future_announcement)} rows")
                self.findings.append(
                    f"CRITICAL: Using split announced in future - "
                    f"{len(future_announcement)} rows"
                )
        
        # Check 2: Using split effective date in future
        if effective_date_col and effective_date_col in df.columns:
            df_copy = df.copy()
            df_copy[date_col] = pd.to_datetime(df_copy[date_col], errors='coerce')
            df_copy[effective_date_col] = pd.to_datetime(df_copy[effective_date_col], errors='coerce')
            
            future_effective = df_copy[
                (df_copy[split_col].notna()) & 
                (df_copy[effective_date_col] > df_copy[date_col])
            ]
            
            if not future_effective.empty:
                issues.append(f"split effective date leakage: {len(future_effective)} rows")
                self.findings.append(
                    f"CRITICAL: Using split before effective date - "
                    f"{len(future_effective)} rows"
                )
        
        # Check 3: Split ratios should be valid (not 0, not 1 as explicit change)
        if split_col in df.columns:
            invalid_ratios = df_copy[
                (df_copy[split_col].notna()) & 
                ((df_copy[split_col] <= 0) | (df_copy[split_col] == 1))
            ]
            
            if not invalid_ratios.empty:
                issues.append(f"invalid split ratios: {len(invalid_ratios)} rows")
                self.findings.append(
                    f"WARNING: {len(invalid_ratios)} rows with invalid split ratios "
                    f"(<=0 or ==1)"
                )
        
        return {
            "passed": len(issues) == 0,
            "issues": issues,
            "findings": self.findings,
        }
    
    def validate_forward_fill_correctness(
        self,
        df: pd.DataFrame,
        date_col: str = "date",
        dividend_col: str = "dividend",
        ex_date_col: str = "ex_date",
        max_forward_days: int = 1,  # Typically 1 trading day after ex-date
    ) -> Dict[str, Any]:
        """
        Verify forward-filling of dividends is done correctly:
        - Dividends should only be filled forward by 1-2 business days
        - Not filled for long periods (would indicate leakage)
        
        Args:
            df: Feature dataframe (must be sorted by date)
            date_col: Name of date column
            dividend_col: Name of dividend column
            ex_date_col: Name of ex-date column
            max_forward_days: Maximum days to forward fill (default 1)
        
        Returns:
            Dict with validation results
        """
        self.findings = []
        issues = []
        
        if dividend_col not in df.columns:
            return {
                "passed": True,
                "findings": [f"Column {dividend_col} not found - skipping check"],
                "issues": []
            }
        
        df_copy = df.copy()
        df_copy[date_col] = pd.to_datetime(df_copy[date_col], errors='coerce')
        df_copy = df_copy.sort_values(date_col)
        
        # Find rows where dividend is non-null
        dividend_rows = df_copy[df_copy[dividend_col].notna()].copy()
        
        if dividend_rows.empty:
            return {
                "passed": True,
                "findings": ["No dividends found in data"],
                "issues": []
            }
        
        # For each dividend, check how far forward it's filled
        for idx, row in dividend_rows.iterrows():
            event_date = row[date_col]
            
            # Find consecutive forward-filled rows with same dividend
            subsequent = df_copy[df_copy[date_col] > event_date]
            if subsequent.empty:
                continue
            
            # Count consecutive non-null rows after event
            filled_count = 0
            for _, next_row in subsequent.iterrows():
                if pd.notna(next_row[dividend_col]):
                    filled_count += 1
                    days_forward = (next_row[date_col] - event_date).days
                    
                    if days_forward > max_forward_days:
                        issues.append(
                            f"{dividend_col}: Filled {days_forward} days forward "
                            f"(max allowed: {max_forward_days})"
                        )
                        self.findings.append(
                            f"WARNING: Dividend forward-filled for {days_forward} days "
                            f"(exceeds max {max_forward_days})"
                        )
                else:
                    break  # Stop counting at first null
        
        return {
            "passed": len(issues) == 0,
            "issues": issues,
            "findings": self.findings,
        }


class CorporateActionLeakageReport:
    """Generates comprehensive corporate action validation report."""
    
    def __init__(self, output_dir: Path = Path(".")):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def generate_full_report(
        self,
        df: pd.DataFrame,
        date_col: str = "date",
        dividend_col: str = "dividend",
        ex_date_col: str = "ex_date",
        split_col: str = "split_ratio",
        effective_split_date_col: Optional[str] = None,
    ) -> str:
        """Run all validation checks and generate report."""
        
        validator = CorporateActionTimingValidator()
        
        report_lines = []
        report_lines.append("=" * 80)
        report_lines.append("CORPORATE ACTION LEAKAGE VALIDATION REPORT")
        report_lines.append("=" * 80)
        report_lines.append(f"Generated: {datetime.now().isoformat()}")
        report_lines.append(f"Dataset size: {len(df)} rows")
        report_lines.append("")
        
        # Dividend check
        div_result = validator.validate_dividend_timing(df, date_col, dividend_col, ex_date_col=ex_date_col)
        report_lines.append("DIVIDEND TIMING VALIDATION:")
        report_lines.append(f"  Status: {'✅ PASS' if div_result['passed'] else '❌ FAIL'}")
        for finding in div_result["findings"]:
            report_lines.append(f"    {finding}")
        report_lines.append("")
        
        # Split check
        split_result = validator.validate_split_timing(df, date_col, split_col, effective_date_col=effective_split_date_col)
        report_lines.append("SPLIT TIMING VALIDATION:")
        report_lines.append(f"  Status: {'✅ PASS' if split_result['passed'] else '❌ FAIL'}")
        for finding in split_result["findings"]:
            report_lines.append(f"    {finding}")
        report_lines.append("")
        
        # Forward-fill check
        forward_result = validator.validate_forward_fill_correctness(df, date_col, dividend_col, ex_date_col)
        report_lines.append("FORWARD-FILL CORRECTNESS:")
        report_lines.append(f"  Status: {'✅ PASS' if forward_result['passed'] else '❌ FAIL'}")
        for finding in forward_result["findings"]:
            report_lines.append(f"    {finding}")
        report_lines.append("")
        
        # Summary
        all_passed = div_result["passed"] and split_result["passed"] and forward_result["passed"]
        report_lines.append("=" * 80)
        report_lines.append(f"OVERALL: {'✅ NO LEAKAGE DETECTED' if all_passed else '❌ LEAKAGE DETECTED'}")
        report_lines.append("=" * 80)
        
        report_text = "\n".join(report_lines)
        
        # Save report
        timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        report_path = self.output_dir / f"corp_actions_validation_{timestamp}.txt"
        with open(report_path, "w") as f:
            f.write(report_text)
        
        return report_text


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    print("Corporate action timing validator module loaded")
