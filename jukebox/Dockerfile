# Build from the repository root:  docker build -f jukebox/Dockerfile -t jukebox-brain .
FROM python:3.12-slim
WORKDIR /app
COPY jukebox/requirements.txt /app/jukebox/requirements.txt
RUN pip install --no-cache-dir -r /app/jukebox/requirements.txt
COPY spa /app/spa
COPY jukebox /app/jukebox
ENV JUKEBOX_DATA=/data SPA_DATA=/data/spa PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8097
CMD ["python", "-m", "jukebox"]
