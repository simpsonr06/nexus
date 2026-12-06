#!/usr/bin/env bash
# Generate self-signed TLS certificates for local/staging testing (never commit certs/).
set -euo pipefail

CERT_DIR="${1:-infrastructure/certs}"
mkdir -p "${CERT_DIR}"

openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
  -keyout "${CERT_DIR}/tls.key" \
  -out "${CERT_DIR}/tls.crt" \
  -subj "/CN=localhost/O=NEXUS-Staging" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

chmod 600 "${CERT_DIR}/tls.key"
chmod 644 "${CERT_DIR}/tls.crt"
echo "Generated staging TLS certificate in ${CERT_DIR}/"

