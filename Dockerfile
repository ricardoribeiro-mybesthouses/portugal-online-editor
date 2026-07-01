# Imagem para hospedar o Portugal Online Editor no Render (ou qualquer
# provedor que rode containers Docker). Inclui o ffmpeg, que não vem por
# padrão nos ambientes Python "nativos" da maioria das hospedagens.

FROM python:3.11-slim

# ffmpeg é essencial: é ele quem faz todo o corte/edição de vídeo.
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# O Render injeta a variável PORT automaticamente; o app.py já sabe usá-la.
EXPOSE 8088
CMD ["python3", "app.py"]
