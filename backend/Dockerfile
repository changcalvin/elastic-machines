FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt pyproject.toml ./
COPY gateway ./gateway
RUN pip install --no-cache-dir -r requirements.txt -e .
COPY . .
CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
