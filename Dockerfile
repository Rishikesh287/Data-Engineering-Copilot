FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-enterprise.txt ./
RUN pip install --no-cache-dir -r requirements-enterprise.txt
COPY dec ./dec
COPY web ./web
COPY samples ./samples
RUN groupadd --gid 10001 dec && useradd --uid 10001 --gid dec --create-home dec && mkdir -p /app/data /app/workspaces && chown -R dec:dec /app/data /app/workspaces
USER dec
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health',timeout=3).close()"
CMD ["python","-m","uvicorn","dec.api:app","--host","0.0.0.0","--port","8080"]
