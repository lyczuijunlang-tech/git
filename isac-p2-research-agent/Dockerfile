FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py directions.py discovery.py evidence.py p2_evidence.py planning.py expert.py cards.json ./
COPY demo ./demo
CMD ["python","app.py"]
