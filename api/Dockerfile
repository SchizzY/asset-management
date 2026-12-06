# Built by docker-compose.yml, which passes the repo root as the `repo` context
# for universe.json and snapshot.json.
FROM python:3.12-slim AS build
RUN pip install --no-cache-dir poetry==2.5.1
WORKDIR /srv/api
COPY pyproject.toml poetry.lock poetry.toml ./
RUN poetry install --only main --no-root --no-interaction

FROM python:3.12-slim
# psql, for the database setup step (docker/migrate.sh). yfinance's cache folder is
# made up front: its threads race to create it otherwise.
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home app \
    && mkdir -p /home/app/.cache/py-yfinance && chown -R app:app /home/app/.cache
WORKDIR /srv/api
COPY --from=build /srv/api/.venv .venv
ENV PATH=/srv/api/.venv/bin:$PATH PYTHONUNBUFFERED=1
# The code looks for these at the repo root, three folders above app/services/.
COPY --from=repo universe.json snapshot.json /srv/
COPY . .
USER app
EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
