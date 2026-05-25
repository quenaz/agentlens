#!/bin/bash
# Start AgentLens
cd "$(dirname "$0")"
source venv/bin/activate

export COACH_PORT="${COACH_PORT:-5050}"
export COACH_DB="${COACH_DB:-coach.db}"
export COACH_SECRET="${COACH_SECRET:-dev-secret-change-in-production}"

echo "AgentLens"
echo "  Dashboard: http://localhost:$COACH_PORT"
echo "  Database:  $COACH_DB"
echo ""

python3 app.py
