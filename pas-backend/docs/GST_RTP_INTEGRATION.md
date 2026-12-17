# GStreamer RTP Audio Broadcasting Integration

## Overview

Based on architectural requirements from the Telephone PABX hardware interface, standard SIP calls and Multicast do not provide the necessary data payload capacity. The Zone Controllers on the hardware network require a custom metadata payload combined with a raw RTP stream.

To fulfill this, the system uses **GStreamer (`gst-launch-1.0`)** via Python subprocesses instead of FreeSWITCH's internal bridging logic.

## System Workflow

1. **Call Station OCC/BCC -> FreeSWITCH (SIP):** Dispatcher calls into the system (`9090`).
2. **FreeSWITCH -> Audio File:** FreeSWITCH records the user's speech using the `pas_live_broadcast.lua` script.
3. **FreeSWITCH -> API Trigger:** The Lua script sends an HTTP POST to `http://localhost:8000/api/ivr/trigger-broadcast`.
4. **API -> Python Broadcaster:** The FastAPI backend invokes `services/gstreamer_broadcaster.py`.
5. **Out-of-band Metadata:** The python script sends a JSON control payload via UDP to the Zone Controller's IP (`control_port`, default 8080).
   ```json
   {
       "volume": 75,
       "zone_number": "1",
       "caller_id": "9090",
       "timestamp": "2026-05-19T...",
       "audio_stream_port": 5004
   }
   ```
6. **RTP Audio Stream:** The script instantly spawns a GStreamer pipeline to broadcast the recorded `.wav` file to the Zone Controller's IP over UDP (`rtp_port`, default 5004) using the PCMA (G.711 alaw) codec.

## Critical Dependencies (MUST BE INSTALLED)

The Docker container (or the host OS if running natively) **MUST** have the GStreamer tools installed. 

**If this dependency is missing, the API will gracefully catch the `FileNotFoundError`, mock the broadcast, and audio will NOT be sent to the physical hardware.**

### Ubuntu/Debian Installation

To install the required plugins on the deployment server:

```bash
sudo apt update
sudo apt install -y \
    gstreamer1.0-tools \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-ugly \
    gstreamer1.0-libav
```

### Dockerfile.api Modification

If the API is running in Docker, ensure the `Dockerfile.api` includes the installation step:

```dockerfile
RUN apt-get update && apt-get install -y \
    gstreamer1.0-tools \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-ugly \
    && rm -rf /var/lib/apt/lists/*
```

## Database Schema Dependencies

The `zones` table MUST contain the configuration fields to support the API lookup. The following columns must be present:

* `ip_address` (VARCHAR)
* `rtp_port` (INTEGER)
* `control_port` (INTEGER)
* `default_volume` (INTEGER)

## Testing the Pipeline

A mock receiver script is provided in `scripts/mock_zone_receiver.py`. Run this script locally to verify the control payload and RTP connectivity without the physical hardware.

```bash
python3 scripts/mock_zone_receiver.py --control-port 8080
```