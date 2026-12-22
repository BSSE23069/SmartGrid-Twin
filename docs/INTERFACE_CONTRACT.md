# SE461T SP-02 Interface Contract (SmartGrid-Twin)

## CoAP (Node -> Edge Gateway, UDP 5683)
- `POST coap://<gateway>:5683/telemetry` (CBOR or JSON)
- `GET coap://<gateway>:5683/shadow`

## MQTT (Edge Gateway <-> mTLS Mosquitto 8883)
- `microgrid/zone1/telemetry` (QoS 1)
- `microgrid/zone1/status` (QoS 1, Retained, LWT = `"offline_unexpected"`)
- `microgrid/zone1/shadow/reported` (QoS 1, Retained)
- `microgrid/zone1/shadow/desired` (QoS 2, Retained)
- `microgrid/zone1/ota/notify` (QoS 2)