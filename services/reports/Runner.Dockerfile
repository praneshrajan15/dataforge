FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY dataforge ./dataforge
RUN python -m pip install --no-cache-dir '.[reports]'
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["dataforge","report"]
