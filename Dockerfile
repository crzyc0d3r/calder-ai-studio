FROM python:3.13-slim
WORKDIR /workspace
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .
USER 10001:10001
EXPOSE 48850
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-B", "-m", "calder.cluster", "check", "--url", "http://127.0.0.1:48850"]
CMD ["python", "-B", "run.py", "--host", "0.0.0.0"]
