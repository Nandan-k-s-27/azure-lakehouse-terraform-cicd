# Runs the Spark tests where Spark cannot run natively, which includes Windows without extra binaries.
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install --yes --no-install-recommends openjdk-17-jre-headless && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.13.12
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy PYTHONPATH=/work/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache
# Fetch the Delta jars once, while the image is built.
RUN /opt/venv/bin/python -c "from delta import configure_spark_with_delta_pip as c; from pyspark.sql import SparkSession as S; c(S.builder.master('local[1]')).getOrCreate().stop()"
CMD ["/opt/venv/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
