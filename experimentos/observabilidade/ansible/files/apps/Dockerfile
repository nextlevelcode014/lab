# Uma imagem para os três papéis (PAPEL no compose). Tag fixa, como no
# infra (ADR 0005): o ensaio registra a versão que rodou.
FROM python:3.15.2-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY app.py .

# Sem root: a app só escuta numa porta alta e não escreve em disco.
USER nobody
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "app.py"]
