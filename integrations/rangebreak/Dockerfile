FROM python:3.12-slim
WORKDIR /opt/rangebreak
COPY worker.py .
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python", "-I", "worker.py"]
