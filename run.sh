#!/usr/bin/env bash
# Quick local run. Make sure you've created .env first (cp .env.example .env).
cd "$(dirname "$0")" || exit 1
if [ ! -f .env ]; then
  echo "No .env found. Run:  cp .env.example .env   then edit it."
  exit 1
fi
exec python3 bot.py
