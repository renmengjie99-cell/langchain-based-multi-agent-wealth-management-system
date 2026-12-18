# Container image for the wealth-agent web app.
# Defaults to the offline StubAgent demo mode (no API key, no external calls),
# which is what the public Hugging Face Spaces demo uses.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WEALTH_FAKE_MODEL=1 \
    WEALTH_AUTH_REQUIRED=0 \
    WEALTH_DB_PATH=/home/user/data/wealth_agent.db \
    WEALTH_CHECKPOINT_PATH=/home/user/data/checkpoints.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Run as a non-root user (UID 1000, as expected by Hugging Face Spaces)
RUN useradd -m -u 1000 user && mkdir -p /home/user/data && chown -R user:user /home/user

COPY --chown=user:user wealth_agent ./wealth_agent
COPY --chown=user:user server ./server
COPY --chown=user:user web ./web
COPY --chown=user:user skills ./skills
COPY --chown=user:user data ./data
COPY --chown=user:user examples ./examples

USER user
ENV HOME=/home/user

EXPOSE 7860

# PORT defaults to 7860 (Hugging Face Spaces); Render and similar PaaS set $PORT.
CMD ["sh", "-c", "exec uvicorn server.app:app --host 0.0.0.0 --port ${PORT:-7860}"]
