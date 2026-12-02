FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libatomic1 libxml2-dev libxslt1-dev postgresql-15 redis-server util-linux build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY backend/requirements*.txt /tmp/requirements/
RUN python -m pip install --no-cache-dir -r /tmp/requirements/requirements-dev.txt && python -m pip check
COPY . /src
ENV APP_ENV=dev SUPABASE_URL=https://test.supabase.co SUPABASE_ANON_KEY=anon-test SUPABASE_SERVICE_ROLE_KEY=service-role-test SUPABASE_JWT_SECRET=jwt-secret-test OPENAI_API_KEY=sk-test-openai AI_MODERATION_ENABLED=false GRAVITRE_DROP_BACKGROUND_TASKS=1 GRAVITRE_ACCEPTANCE_ISOLATED=1 GRAVITRE_REQUIRE_PG=1 GRAVITRE_PG_BIN=/usr/lib/postgresql/15/bin PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "/opt/acceptance/entrypoint.py"]
