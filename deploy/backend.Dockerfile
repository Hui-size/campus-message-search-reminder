FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /workspace/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ARG INSTALL_RAG=0
COPY backend/app/rag/requirements.txt /tmp/rag-requirements.txt
RUN if [ "$INSTALL_RAG" = "1" ]; then \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch && \
      pip install --no-cache-dir -r /tmp/rag-requirements.txt; fi
COPY docs/contracts/openapi.json docs/contracts/examples.json /workspace/docs/contracts/
COPY backend/app/ app/
RUN mkdir -p /data/storage /models && chown 10001:10001 /data/storage
USER 10001
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
