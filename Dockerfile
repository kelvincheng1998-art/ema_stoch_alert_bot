FROM python:3.11-slim

WORKDIR /app

COPY bot.py data_fetcher.py indicators.py notifier.py config.json ./

CMD ["python3", "-u", "bot.py", "--watch"]
