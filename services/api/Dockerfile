FROM python:3.12-slim AS api

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY services/api/requirements.txt services/api/requirements.txt
RUN pip install --no-cache-dir -r services/api/requirements.txt

COPY services/__init__.py services/__init__.py
COPY services/api services/api
COPY shared shared
USER 10001:10001

CMD ["uvicorn", "services.api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8443", "--ssl-keyfile", "/run/tls/key.pem", "--ssl-certfile", "/run/tls/cert.pem", "--no-proxy-headers", "--no-access-log"]

FROM api AS test
USER root
COPY services/api/requirements-dev.txt services/api/requirements-dev.txt
RUN pip install --no-cache-dir -r services/api/requirements-dev.txt
COPY contracts contracts
COPY tests tests
USER 10001:10001
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/integration"]
