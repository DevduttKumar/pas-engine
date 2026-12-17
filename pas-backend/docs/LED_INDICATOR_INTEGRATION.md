# LED Indicator Integration

## Overview

The system features 4 physical LED indicators that display the real-time status of the platform.

1. **Heartbeat LED**: Blinks at 100ms interval while the system is booting/services are starting. Blinks at 500ms when stable.
2. **System Readiness**: OFF when the API/Network is healthy. Blinks at 500ms if a critical service goes down.
3. **Ongoing Call**:
   - `IDLE`: OFF
   - `RINGING`: Blinks 250ms (Triggered via dialplan on call connect)
   - `AUTH`: Blinks 500ms (Triggered after successful PIN auth)
   - `ZONE`: Blinks N times corresponding to the selected zone index (Triggered after zone auth)
   - `RECORDING`: Solid ON (Triggered during the audio recording phase of live broadcast)
4. **Audio Broadcasting**: OFF when idle. Blinks 100ms while a GStreamer RTP audio payload is actively being transmitted.

## Architecture

To ensure strict separation of concerns and avoid privilege issues with hardware GPIO pins on the Raspberry Pi:
- **LED Controller Daemon (`services/led_controller.py`)**: Runs natively on the host OS as a `systemd` or `pm2` background service using `gpiozero`.
- **Communication Protocol**: The daemon listens on `localhost:8081` (UDP).
- **FreeSWITCH / Lua Integration**: Lightweight Python one-liners inside the FreeSWITCH Lua scripts send UDP packets to port 8081 instantly triggering state changes (e.g. `CALL:AUTH`).
- **Python Broadcaster**: The GStreamer service sends UDP packets (`BCAST:START` / `BCAST:IDLE`) to accurately display exactly when the hardware is transmitting RTP packets.

## Deployment Requirements

1. **Hardware Dependencies**: The daemon requires `gpiozero`.
   ```bash
   pip3 install gpiozero
   ```
2. **Process Execution**: The `led_controller.py` must run with adequate privileges to access `/dev/gpiomem`.
   Do NOT run it inside the standard unprivileged Docker container. It should run on the bare-metal Raspberry Pi OS layer.

### Important Deployment Takeaways

**1. Process Placement (Host vs Docker)**
The `led_controller.py` script **must** run directly on the Raspberry Pi host OS using a process manager like PM2 or Systemd. 
Do not include this script inside your `docker-compose.yml` or containerized environment. Docker containers restrict access to the `/dev/gpiomem` hardware interfaces by default. Running natively ensures immediate, unblocked access to the LED GPIO pins.

**2. Python Dependencies**
Ensure the host OS has the `gpiozero` Python package installed globally or within a dedicated virtual environment before starting the daemon:
```bash
sudo apt install python3-gpiozero
# OR
pip3 install gpiozero
```

**3. Port Conflicts**
The daemon actively listens on `UDP port 8081`. Ensure no other services (like local development instances or monitoring agents) are binding to `127.0.0.1:8081`, otherwise the LED triggers from FreeSWITCH will fail to be received.
