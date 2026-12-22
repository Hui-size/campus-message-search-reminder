FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /workspace/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY docs/contracts/ /workspace/docs/contracts/
COPY backend/app/ app/
RUN mkdir -p /data/storage && chown 10001:10001 /data/storage
USER 10001
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
