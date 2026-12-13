FROM node:22-slim AS ui
WORKDIR /site/ui
COPY services/reports/ui/ ./
RUN npm ci --no-audit --no-fund --ignore-scripts && npm run build

FROM python:3.12-slim
ARG COMMIT=development
ENV REPORT_COMMIT=$COMMIT
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /srv
COPY services/reports/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY services/reports/api.py services/reports/auth.py ./services/reports/
COPY --from=ui /site/dist ./services/reports/dist
USER 10002:10002
EXPOSE 8000
CMD ["python","-m","uvicorn","services.reports.api:factory","--factory","--host","0.0.0.0","--port","8000","--no-access-log"]
