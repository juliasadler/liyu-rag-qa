FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 FASTEMBED_CACHE_PATH=/srv/fastembed_cache
WORKDIR /srv
COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install -i $PIP_INDEX_URL -r requirements.txt
COPY model-cache ./fastembed_cache
RUN python -c "from fastembed import TextEmbedding; m=TextEmbedding('BAAI/bge-small-zh-v1.5', cache_dir='/srv/fastembed_cache'); print(len(list(m.embed(['测试']))[0]))"
COPY app ./app
COPY ingest.py .
RUN useradd -m app && mkdir -p /data/chroma && chown -R app /srv /data
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
