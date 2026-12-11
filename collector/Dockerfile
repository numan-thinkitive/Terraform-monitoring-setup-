FROM python:3.12-slim
RUN pip install --no-cache-dir boto3 requests
COPY collector.py /app/collector.py
CMD ["python", "-u", "/app/collector.py"]
