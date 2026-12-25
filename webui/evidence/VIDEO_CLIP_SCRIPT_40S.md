# Role 3 Video Clip Script — 40 Seconds

**Placement:** Suggested segment at `01:40–02:20` in the 3-minute SmartGrid-Twin demonstration video.  
**Presenter:** Jamshaid (Role 3 — Cloud, Node-RED, Grafana WebUI & TinyML).  
**Format:** 1080p screen recording with voice-over; open `http://localhost:8000` and
`http://localhost:3000/d/smartgrid-twin-overview/microgrid-overview-smartgrid-twin` in advance, and have
`python webui/mock_publisher.py --ticks 120 --interval 1 --scenario mixed` running so charts move.

| Time | Visual / Action (screen) | Voice-over |
| :--- | :--- | :--- |
| `00:00–00:05` | Start on the WebUI dashboard at `http://localhost:8000` with live telemetry and three zones visible. | "Role 3 covers our cloud analytics, Node-RED rules, Grafana observability, digital twin WebUI, and TinyML." |
| `00:05–00:12` | Point to the FastAPI health pills (`WebSocket live`, `MQTT connected`) and the live telemetry charts updating. | "The FastAPI backend bridges mTLS MQTT into WebSockets, so telemetry, status, shadow state, and alerts stream live to the browser." |
| `00:12–00:19` | Highlight the desired vs. reported breaker states, delta indicator, and event log. Then click one breaker toggle (for example, HVAC OFF) and show the desired state update. | "Operators see desired versus reported shadow state and can toggle breakers safely over QoS 2 retained commands; the delta indicator shows synchronization." |
| `00:19–00:27` | Switch to Grafana at `http://localhost:3000`, showing the provisioned SmartGrid-Twin dashboard and the threshold alert table. | "Grafana is provisioned automatically from code with eighteen panels. The Flux threshold table flags high TinyML risk, low battery SoC, or overload, and the alert log records transitions." |
| `00:27–00:35` | Return to WebUI or keep Grafana visible and point to the TinyML risk gauge while the mock publisher drives a peak-surge scenario. Optionally show Node-RED debug output of `AUTO_SHED` and the desired command. | "Our INT8 TinyML model classifies each reading and produces a surge-risk score. Above 0.8, Node-RED auto-sheds EV charging and HVAC with hysteresis." |
| `00:35–00:40` | Show the confusion matrix/evidence slide or WebUI risk gauge; end on the repo folder `tinyml/`. | "The quantized model is 1.8 kilobytes with 99.67 percent test accuracy and 100 percent float-to-INT8 agreement. All checks are reproducible from the repository." |

## Recording checklist

- [ ] Browser zoom large enough that panel titles and values are readable at 1080p.
- [ ] Dismiss the Grafana welcome popup; use the `SmartGrid-Twin` folder dashboard.
- [ ] Start the mock publisher at least 10 seconds before recording so charts have multiple moving points.
- [ ] Keep each click deliberate; hold the pointer still while narrating values.
- [ ] End the clip cleanly; the next teammate's clip should start at `02:20`.
