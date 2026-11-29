# LibreOffice Impress for checking a PPTX offline (Debian bookworm ships LibreOffice 7.4).
# Built once with network; every conversion then runs with `docker run --network none`.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-impress libreoffice-core fontconfig && rm -rf /var/lib/apt/lists/*
