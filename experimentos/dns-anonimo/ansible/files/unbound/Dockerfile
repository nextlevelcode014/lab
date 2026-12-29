FROM debian:trixie-slim
# dns-root-data traz a âncora do DNSSEC.
RUN apt-get update \
    && apt-get install -y --no-install-recommends unbound dns-root-data \
    && rm -rf /var/lib/apt/lists/*
CMD ["unbound", "-d", "-p"]
