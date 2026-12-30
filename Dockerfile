FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY monitor.py price_parser.py postgres_backend.py api.py daily_job.py excel_report.py open_prices.py open_prices_daily.py sources.demo.json ./
COPY fixtures/ fixtures/
COPY dashboard/ dashboard/
RUN useradd --create-home appuser && mkdir -p /app/output && chown -R appuser:appuser /app/output
USER appuser
EXPOSE 8000
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
