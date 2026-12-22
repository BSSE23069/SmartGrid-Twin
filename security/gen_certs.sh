#!/bin/sh
set -e

CERT_DIR="/certs"
mkdir -p "$CERT_DIR"

# 1. Root CA (generate once)
if [ ! -f "$CERT_DIR/ca.crt" ] || [ ! -f "$CERT_DIR/ca.key" ]; then
  echo "[PKI] Generating SE461T Microgrid Root CA..."
  openssl genrsa -out "$CERT_DIR/ca.key" 2048
  openssl req -x509 -new -nodes -key "$CERT_DIR/ca.key" -sha256 -days 365 \
    -subj "/C=PK/ST=Punjab/L=Lahore/O=ITU-SE461T/CN=MicrogridRootCA" \
    -out "$CERT_DIR/ca.crt"
fi

# 2. Broker Server Certificate (generate once)
if [ ! -f "$CERT_DIR/server.crt" ] || [ ! -f "$CERT_DIR/server.key" ]; then
  echo "[PKI] Generating Mosquitto server certificate..."
  cat > "$CERT_DIR/server.ext" <<EOF
subjectAltName=DNS:mosquitto,DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth
EOF

  openssl genrsa -out "$CERT_DIR/server.key" 2048
  openssl req -new -key "$CERT_DIR/server.key" \
    -subj "/C=PK/ST=Punjab/L=Lahore/O=ITU-SE461T/CN=mosquitto" \
    -out "$CERT_DIR/server.csr"
  openssl x509 -req -in "$CERT_DIR/server.csr" -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" \
    -CAcreateserial -out "$CERT_DIR/server.crt" -days 365 -sha256 -extfile "$CERT_DIR/server.ext"
fi

# 3. Client Certificates (idempotent — adds any missing client cert without rotating CA)
GENERATED=0
for CLIENT in edge-gateway nodered webui esp32-node01 ota-publisher; do
  if [ ! -f "$CERT_DIR/${CLIENT}.crt" ] || [ ! -f "$CERT_DIR/${CLIENT}.key" ]; then
    echo "[PKI] Generating client certificate for ${CLIENT}..."
    openssl genrsa -out "$CERT_DIR/${CLIENT}.key" 2048
    openssl req -new -key "$CERT_DIR/${CLIENT}.key" \
      -subj "/C=PK/ST=Punjab/L=Lahore/O=ITU-SE461T/CN=${CLIENT}" \
      -out "$CERT_DIR/${CLIENT}.csr"
    openssl x509 -req -in "$CERT_DIR/${CLIENT}.csr" -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" \
      -CAcreateserial -out "$CERT_DIR/${CLIENT}.crt" -days 365 -sha256
    GENERATED=1
  fi
done

rm -f "$CERT_DIR"/*.csr "$CERT_DIR"/*.ext "$CERT_DIR"/*.srl

chmod 644 "$CERT_DIR"/*.crt
chown 1883:1883 "$CERT_DIR/server.key" && chmod 600 "$CERT_DIR/server.key"
chown 1000:1000 "$CERT_DIR/nodered.key" && chmod 600 "$CERT_DIR/nodered.key"
chmod 644 "$CERT_DIR/edge-gateway.key" "$CERT_DIR/webui.key" "$CERT_DIR/esp32-node01.key" "$CERT_DIR/ota-publisher.key"

if [ "$GENERATED" -eq 1 ]; then
  echo "[PKI] Certificates generated/updated successfully."
else
  echo "[PKI] All certificates already exist. Skipping generation."
fi
