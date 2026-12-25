# Wokwi Simulation — SmartGrid-Twin Edge Node (Role 1)

Interactive ESP32 simulation of the SmartGrid-Twin smart meter and load-shedding
controller. It runs the real PlatformIO firmware (`firmware/`) against the
virtual circuit in `diagram.json`.

## Circuit

| Component | Wokwi part | ESP32 pin | Purpose |
| :--- | :--- | :--- | :--- |
| Solar potentiometer | `wokwi-potentiometer` | `D34` | Solar generation 0–7.5 kW |
| Load potentiometer | `wokwi-potentiometer` | `D35` | Demand 0–10 kW |
| Battery SoC potentiometer | `wokwi-potentiometer` | `D32` | Battery SoC 0–100% |
| Temperature sensor | `wokwi-dht22` | `D4` | Ambient temperature (°C) |
| Critical load LED | `wokwi-led` (green) + 220 Ω | `D25` | Critical breaker state |
| HVAC LED | `wokwi-led` (yellow) + 220 Ω | `D26` | HVAC breaker state |
| EV charger LED | `wokwi-led` (red) + 220 Ω | `D27` | EV charger breaker state |
| OLED display | `wokwi-ssd1306` (I²C) | `D21` SDA, `D22` SCL | State, SoC, solar/load, temp, breakers |
| Override button | `wokwi-pushbutton` | `D14` | Toggle AUTO_SHED / MANUAL mode |

## Run it

1. Build the firmware:
   ```powershell
   cd firmware
   python -m platformio run
   ```
2. Open the `wokwi/` folder in VS Code with the **Wokwi Simulator** extension
   installed, then start the simulation (or run `Wokwi: Start Simulator` from
   the command palette).
3. Watch the serial monitor for `[boot]`, `[tx] CBOR payload ... bytes`, and
   `[tick] seq=... state=...` lines.

## Demo scenarios

- **Normal:** set SoC pot above 45%, load below 7.5 kW, solar high → `NORMAL`,
  all three LEDs on.
- **Warning:** lower SoC below 40% or raise load above 8 kW → `WARNING`, all
  LEDs still on.
- **Shedding:** lower SoC below 25% or raise load above 9 kW → `SHEDDING`,
  EV charger LED turns off (HVAC stays on).
- **Critical isolation:** lower SoC below 10% or raise load above 11 kW →
  `CRITICAL_ISOLATION`, HVAC and EV LEDs off, critical LED stays on.
- **Recovery:** raise SoC above 15% and reduce load → `RECOVERY` (HVAC back on,
  EV still off), then above 30% → `NORMAL`.
- **Override:** press the blue button to toggle `MANUAL` / `AUTO_SHED`; the
  serial monitor logs `[button] override -> ...`.
