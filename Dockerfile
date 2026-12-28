FROM python:3.13-slim
WORKDIR /workspace
COPY . .
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
ENV DEMO_DB=/data/workspace.sqlite3
EXPOSE 48850
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-B", "-S", "-m", "calder.cluster", "check", "--url", "http://127.0.0.1:48850"]
CMD ["python", "-B", "-S", "run.py", "--host", "0.0.0.0"]
