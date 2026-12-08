FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Supervisor: roda o bot (reinicia se cair) e serve o dashboard em $PORT.
# Segredos vêm das variáveis de ambiente do eOS ou de um .env montado em /app/.env;
# ele não é copiado para a imagem.
ENV PORT=8080
# Opcional: docker build --build-arg GIT_COMMIT=$(git rev-parse HEAD) .  (senão o dashboard lê o .git)
ARG GIT_COMMIT=""
ENV GIT_COMMIT=$GIT_COMMIT
EXPOSE 8080
CMD ["python", "tools/servidor.py"]
