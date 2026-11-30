FROM python:3.12-slim
ARG HTTP_PROXY
ARG HTTPS_PROXY
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HTTP_PROXY=$HTTP_PROXY HTTPS_PROXY=$HTTPS_PROXY http_proxy=$HTTP_PROXY https_proxy=$HTTPS_PROXY
WORKDIR /srv
COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install -i $PIP_INDEX_URL -r requirements.txt && python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-zh-v1.5')"
COPY app ./app
COPY ingest.py .
RUN useradd -m app && mkdir -p /data/chroma && chown -R app /srv /data
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
