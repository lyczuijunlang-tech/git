FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py evidence.py cards.json ./
COPY demo ./demo
CMD ["python","app.py"]
