# Dashboard image: Streamlit + an HTTP client, nothing else. Talks to the API
# over the Compose network (API_URL); never imports backend code or touches
# the database, so it needs none of the backend's heavy dependencies.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
# requirements.txt names what the dashboard imports; requirements.lock pins the
# exact version of every package, and the build fails on anything unpinned
# (decision #43, same arrangement as the backend image).
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock \
    && if pip freeze | grep -vxFf requirements.lock; then \
         echo "^ installed but not pinned in ui/requirements.lock: run make lock"; exit 1; fi
COPY . .

RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin app \
    && chown -R app:app /app
USER app

EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]
