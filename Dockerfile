FROM python:3.12-slim
RUN useradd -m -u 1000 app
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app:app app app
COPY --chown=app:app web web
COPY --chown=app:app data data
RUN chown -R app:app /srv
USER app
ENV DB_PATH=/srv/state/inbox.db
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
