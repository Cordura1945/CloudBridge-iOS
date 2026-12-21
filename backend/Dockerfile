# CloudBridge backend: API + icloudpd + rclone + Proton Drive CLI
FROM python:3.12-slim

ARG TARGETARCH
ARG ICLOUDPD_VERSION=1.36.2
ARG PROTON_CLI_VERSION=0.9.0
# SHA-512 values from https://proton.me/download/drive/cli/index.html (read 2026-12-21)
ARG PROTON_SHA512_AMD64=3533025ba69ae112b64e3e01fbcc1ad0688136a4043f6cf6a72886967d85fdcd9ec235479c2e113171614be5225bfba93427509a05ca5aa6071d924fa7e91ca8
ARG PROTON_SHA512_ARM64=c8d5a6b174e57f06d05cb5483400b9963faf58e743b6b33706bb73ecff718047ffce6b439994255b94b5b226b90d2e91bef7418ec96c1c3f5d8bf39b6cd01321

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl unzip tini \
 && rm -rf /var/lib/apt/lists/*

# icloudpd, pinned
RUN pip install --no-cache-dir "icloudpd==${ICLOUDPD_VERSION}"

# rclone: official install script verifies the download over HTTPS
RUN curl -fsSL https://rclone.org/install.sh | bash && rclone version

# Proton Drive CLI, checksum verified
RUN set -eu; \
    case "${TARGETARCH:-amd64}" in \
      amd64) P=linux-x64;   SUM="$PROTON_SHA512_AMD64" ;; \
      arm64) P=linux-arm64; SUM="$PROTON_SHA512_ARM64" ;; \
      *) echo "unsupported arch"; exit 1 ;; \
    esac; \
    curl -fsSL -o /usr/local/bin/proton-drive "https://proton.me/download/drive/cli/${PROTON_CLI_VERSION}/${P}/proton-drive"; \
    echo "${SUM}  /usr/local/bin/proton-drive" | sha512sum -c -; \
    chmod +x /usr/local/bin/proton-drive

RUN useradd --create-home --uid 10001 cloudbridge \
 && mkdir -p /data && chown cloudbridge /data
COPY --chown=cloudbridge cloudbridge /app/cloudbridge
WORKDIR /app
USER cloudbridge
ENV CB_DATA_DIR=/data CB_HOST=0.0.0.0 CB_PORT=8787 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8787
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fsS http://127.0.0.1:8787/api/v1/health || exit 1
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "cloudbridge"]
CMD ["serve"]
