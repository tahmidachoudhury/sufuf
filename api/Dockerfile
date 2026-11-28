FROM python:3.11-slim

WORKDIR /srv
COPY api/requirements.txt api/requirements.txt
RUN pip install --no-cache-dir -r api/requirements.txt
COPY api api

# Keys come from the host's environment, never from the image.
ENV SUFUF_DB=/data/sufuf.db
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "api.app:app", "--host", "0.0.0.0", "--port", "8000"]
