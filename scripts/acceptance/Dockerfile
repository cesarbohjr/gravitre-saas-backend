FROM python:3.12-slim-bookworm@sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libatomic1 libxml2-dev libxslt1-dev postgresql-15 redis-server util-linux build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY runner/requirements-linux-amd64.lock /tmp/requirements.lock
RUN grep '^setuptools @ ' /tmp/requirements.lock > /tmp/build-requirements.lock \
    && python -m pip install --no-index --no-deps --require-hashes --no-cache-dir -r /tmp/build-requirements.lock \
    && python -m pip install --no-index --no-deps --require-hashes --no-cache-dir --no-build-isolation -r /tmp/requirements.lock \
    && python -m pip check
COPY source/ /src/
ENV APP_ENV=dev SUPABASE_URL=https://test.supabase.co SUPABASE_ANON_KEY=anon-test SUPABASE_SERVICE_ROLE_KEY=service-role-test SUPABASE_JWT_SECRET=jwt-secret-test OPENAI_API_KEY=sk-test-openai AI_MODERATION_ENABLED=false GRAVITRE_DROP_BACKGROUND_TASKS=1 GRAVITRE_ACCEPTANCE_ISOLATED=1 GRAVITRE_REQUIRE_PG=1 GRAVITRE_PG_BIN=/usr/lib/postgresql/15/bin PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "/opt/acceptance/entrypoint.py"]
