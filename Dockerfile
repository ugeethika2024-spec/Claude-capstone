# Build locally:  docker build -t healthrag .   Run:  docker run -p 8000:8000 healthrag
# (Not built in the authoring environment — Docker was unavailable. Azure Container Apps deployment is intentionally out of scope for now.)
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 HF_HOME=/models
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY data ./data
COPY scripts ./scripts
COPY tests ./tests
COPY docs ./docs
# bake the embedding model + build the index so the container starts offline
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-base-en-v1.5')" \
 && python scripts/build_index.py
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "healthrag.api.app:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
