# Industrial RFQ Intelligence — minimal CLI container.
#
# This image packages the native industrial-rfq-intelligence CLI.
# It does not expose a network service and does not contain production
# credentials or autonomous procurement/control capabilities.

FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e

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
