FROM python:3.11-slim

WORKDIR /app


COPY requirements.txt .

RUN pip install --no-cache-dir --trusted-host pypi.python.org -r requirements.txt

COPY . .

EXPOSE 3000

CMD ["uvicorn", "slack_service:app", "--host", "0.0.0.0", "--port", "3000", "--workers", "4"]