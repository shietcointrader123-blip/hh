@echo off
cd /d D:\mznx
title FUNKY SHOP BOT
echo Starting FUNKY SHOP bot... > bot_log.txt
python bot.py >> bot_log.txt 2>&1
if errorlevel 1 py bot.py >> bot_log.txt 2>&1
echo Bot process ended. >> bot_log.txt
pause
