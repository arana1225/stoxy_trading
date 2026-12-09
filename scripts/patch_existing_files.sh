#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[stoxy] Patching existing files…"

# -------- 1) Wire isotonic calibration in XGB training --------
TXGB="stocks/models/train_xgb_model.py"
if [[ -f "$TXGB" ]]; then
  grep -q "from stocks.calibration.calibrator import fit_isotonic, save_calibrator" "$TXGB" || \
  awk '
    BEGIN{done=0}
    /from core.logging_utils import setup_logging/ && !done{
      print $0
      print "from stocks.calibration.calibrator import fit_isotonic, save_calibrator"
      done=1; next
    }
    {print $0}
  ' "$TXGB" > "$TXGB.tmp" && mv "$TXGB.tmp" "$TXGB"

  grep -q "Saved isotonic calibrator for" "$TXGB" || \
  awk '
    BEGIN{done=0}
    /joblib.dump\(/ && !done{
      print $0
      print ""
      print "    # --- Fit isotonic calibrator on validation split (X_test) ---"
      print "    raw_val_prob = cls_model.predict_proba(X_test)[:, 1]"
      print "    calibrator   = fit_isotonic(y_dir_test.values, raw_val_prob)"
      print "    save_calibrator(calibrator, models_dir, symbol)"
      print "    logger.info(f\"Saved isotonic calibrator for {symbol}\")"
      done=1; next
    }
    {print $0}
  ' "$TXGB" > "$TXGB.tmp" && mv "$TXGB.tmp" "$TXGB"
else
  echo "[warn] $TXGB not found; skipping XGB training patch."
fi

# -------- 2) Add calibrated_confidence, uncertainty, explanation to XGB predict --------
PXGB="stocks/models/predict_xgboost.py"
if [[ -f "$PXGB" ]]; then
  grep -q "from stocks.calibration.calibrator import load_calibrator, apply_calibration" "$PXGB" || \
  awk '
    BEGIN{done=0}
    /from core.logging_utils import setup_logging/ && !done{
      print $0
      print ""
      print "# Calibration + friendly explanation"
      print "from stocks.calibration.calibrator import load_calibrator, apply_calibration"
      print "from stocks.explain.xgb_explain import friendly_explanation_from_importances"
      done=1; next
    }
    {print $0}
  ' "$PXGB" > "$PXGB.tmp" && mv "$PXGB.tmp" "$PXGB"

  grep -q "## --- STOXY post-processing: calibration & uncertainty ---" "$PXGB" || \
  awk '
    /logger.info\(f"XGBoost prediction for/ {
      print "    ## --- STOXY post-processing: calibration & uncertainty ---"
      print "    try:"
      print "        # Calibrate direction probability if present"
      print "        calibrator = load_calibrator(models_dir, symbol)"
      print "        if \"confidence_score\" in result:"
      print "            raw = result[\"confidence_score\"]"
      print "            result[\"calibrated_confidence\"] = float(apply_calibration(calibrator, raw))"
      print ""
      print "        # Compute uncertainty from profile threshold"
      print "        prof = \"balanced\""
      print "        thr_map = cfg.get(\"interpretation_params\", {}).get(\"profiles\", {}).get(prof, {})"
      print "        conf_thr = float(thr_map.get(\"confidence_threshold\", 0.55))"
      print "        cal_conf = result.get(\"calibrated_confidence\", result.get(\"confidence_score\", 0.5))"
      print "        result[\"uncertainty\"] = bool(cal_conf < conf_thr)"
      print ""
      print "        # Friendly explanation from feature importances (direction model)"
      print "        try:"
      print "            dir_path = os.path.join(models_dir, f\"xgb_direction_classifier_{symbol}.pkl\")"
      print "            if os.path.exists(dir_path):"
      print "                loaded = joblib.load(dir_path)"
      print "                if isinstance(loaded, dict) and \"model\" in loaded and \"features\" in loaded:"
      print "                    model = loaded[\"model\"]; feats = loaded[\"features\"]"
      print "                    imps  = getattr(model, \"feature_importances_\", None)"
      print "                    result[\"explanation\"] = friendly_explanation_from_importances(feats, imps, top_k=3)"
      print "        except Exception as _e:"
      print "            logger.debug(f\"explainability skipped: {_e}\")"
      print "    except Exception as _e:"
      print "        logger.debug(f\"post-processing skipped: {_e}\")"
      print ""
      print $0
      next
    }
    {print $0}
  ' "$PXGB" > "$PXGB.tmp" && mv "$PXGB.tmp" "$PXGB"
else
  echo "[warn] $PXGB not found; skipping XGB predict patch."
fi

# -------- 3) (Optional) Wire metrics router in FastAPI app --------
AMAIN="api/main.py"
if [[ -f "$AMAIN" ]]; then
  grep -q "from api.routers import metrics" "$AMAIN" || \
  awk '
    BEGIN{done=0}
    /^from api\.routers/ && !done{
      print $0
      print "from api.routers import metrics"
      done=1; next
    }
    {print $0}
  ' "$AMAIN" > "$AMAIN.tmp" && mv "$AMAIN.tmp" "$AMAIN"

  grep -q "app.include_router(metrics.router)" "$AMAIN" || \
  awk '
    /app = FastAPI/ {print $0; next}
    END{
      print "try:"
      print "    app.include_router(metrics.router)"
      print "except Exception:"
      print "    pass"
    }
  ' "$AMAIN" > "$AMAIN.tmp" && mv "$AMAIN.tmp" "$AMAIN"
else
  echo "[info] api/main.py not found; add metrics router manually in your API bootstrap."
fi

echo "[stoxy] Patching done."
