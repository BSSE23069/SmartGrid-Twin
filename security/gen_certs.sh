#!/bin/sh
set -e

CERT_DIR="/certs"
if [ -f "$CERT_DIR/ca.crt" ] && [ -f "$CERT_DIR/server.crt" ]; then
  echo "[PKI] Certificates already exist. Skipping generation."
  exit 0
fi

echo "[PKI] Generating SE461T Microgrid X.509 PKI..."
mkdir -p "$CERT_DIR"

# 1. Root CA
openssl genrsa -out "$CERT_DIR/ca.key" 2048
openssl req -x509 -new -nodes -key "$CERT_DIR/ca.key" -sha256 -days 365 \
  -subj "/C=PK/ST=Punjab/L=Lahore/O=ITU-SE461T/CN=MicrogridRootCA" \
  -out "$CERT_DIR/ca.crt"

# 2. Broker Server Certificate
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

# 3. Client Certificates
for CLIENT in edge-gateway nodered webui esp32-node01; do
  openssl genrsa -out "$CERT_DIR/${CLIENT}.key" 2048
  openssl req -new -key "$CERT_DIR/${CLIENT}.key" \
    -subj "/C=PK/ST=Punjab/L=Lahore/O=ITU-SE461T/CN=${CLIENT}" \
    -out "$CERT_DIR/${CLIENT}.csr"
  openssl x509 -req -in "$CERT_DIR/${CLIENT}.csr" -CA "$CERT_DIR/ca.crt" -CAkey "$CERT_DIR/ca.key" \
    -CAcreateserial -out "$CERT_DIR/${CLIENT}.crt" -days 365 -sha256
done

rm -f "$CERT_DIR"/*.csr "$CERT_DIR"/*.ext "$CERT_DIR"/*.srl

chmod 644 "$CERT_DIR"/*.crt
chown 1883:1883 "$CERT_DIR/server.key" && chmod 600 "$CERT_DIR/server.key"
chown 1000:1000 "$CERT_DIR/nodered.key" && chmod 600 "$CERT_DIR/nodered.key"
chmod 644 "$CERT_DIR/edge-gateway.key" "$CERT_DIR/webui.key" "$CERT_DIR/esp32-node01.key"

echo "[PKI] Certificates generated successfully."