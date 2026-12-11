FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN mkdir -p /queue /data && touch /queue/.keep /data/.keep && chown -R 10001:10001 /queue /data

FROM base AS application
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY clinic clinic
COPY demo_service demo_service
COPY scripts scripts
USER 10001:10001
CMD ["python", "-m", "uvicorn", "clinic.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS validator
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY clinic/__init__.py clinic/queue.py clinic/validator.py clinic/
COPY clinic/rules clinic/rules
COPY demo_service/__init__.py demo_service/api.py demo_service/pricing.py demo_service/
USER 10001:10001
CMD ["python", "-m", "clinic.validator", "/queue"]
