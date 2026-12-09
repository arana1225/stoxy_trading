#!/bin/bash
set -e

LOG_DIR="output/logs"
mkdir -p $LOG_DIR
LOG_FILE="$LOG_DIR/daily_features_$(date +%Y%m%d).log"

echo "=== STOXY: Daily Feature Build ===" | tee -a $LOG_FILE

python3 scripts/build_features_all.py >> $LOG_FILE 2>&1

echo "=== DONE: Daily Feature Build ===" | tee -a $LOG_FILE
