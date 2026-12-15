# FUNKY SHOP bot — no dependencies, just Python.
FROM python:3.12-slim

WORKDIR /app
COPY bot.py /app/bot.py

# Runs the long-polling bot. Config comes from env vars / docker-compose.
CMD ["python", "-u", "bot.py"]
