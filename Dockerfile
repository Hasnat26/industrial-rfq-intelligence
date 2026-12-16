# Industrial RFQ Intelligence — minimal CLI container.
#
# This image packages the native industrial-rfq-intelligence CLI.
# It does not expose a network service and does not contain production
# credentials or autonomous procurement/control capabilities.

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

WORKDIR /app
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && python -m pip uninstall --yes pip setuptools wheel \
    && useradd --system --uid 10001 --create-home industrial
USER industrial

ENTRYPOINT ["industrial-rfq-intelligence"]
CMD ["--help"]
