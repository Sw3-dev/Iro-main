FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Bot puro (sem painel interativo). Segredos vêm das variáveis de ambiente do eOS
# ou de um .env montado em /app/.env; ele não é copiado para a imagem.
CMD ["python", "bot.py"]
