# --- front-end (SvelteKit estático) ---
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- API + arquivos estáticos ---
FROM python:3.12-slim
WORKDIR /app
COPY api/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY api/main.py ./
COPY --from=web /web/build ./static
ENV OBSERVA_DB=/data/observa.db \
    OBSERVA_STATIC=/app/static
VOLUME /data
EXPOSE 8787
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8787", "--proxy-headers"]
