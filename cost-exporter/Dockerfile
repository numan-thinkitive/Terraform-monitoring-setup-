FROM python:3.12-slim
RUN pip install --no-cache-dir boto3 prometheus_client
COPY exporter.py /app/exporter.py
CMD ["python", "-u", "/app/exporter.py"]
