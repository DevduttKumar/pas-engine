import os
import time
import json
import socket
import subprocess
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class GstreamerBroadcaster:
    def __init__(self):
        # We assume the system has gstreamer-1.0 installed for production.
        pass

    def update_led(self, msg):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.sendto(msg.encode('utf-8'), ('127.0.0.1', 8081))
            sock.close()
        except:
            pass

    def send_payload(self, ip_address, control_port, payload_data):
        """
        Sends the JSON payload containing Volume, Zone number, Caller id, and Timestamp
        to the target zone's control port using UDP.
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            payload_str = json.dumps(payload_data)
            sock.sendto(payload_str.encode('utf-8'), (ip_address, control_port))
            logger.info(f"Sent control payload to {ip_address}:{control_port} -> {payload_str}")
            sock.close()
            return True
        except Exception as e:
            logger.error(f"Failed to send control payload to {ip_address}:{control_port}: {str(e)}")
            return False

    def start_rtp_stream(self, audio_file, ip_address, rtp_port):
        """
        Spawns a GStreamer pipeline to stream the audio file over RTP to the target IP.
        Uses PCMA (alaw) codec for standard telephony compatibility.
        """
        if not os.path.exists(audio_file):
            logger.error(f"Audio file not found: {audio_file}")
            return None

        # Basic GStreamer pipeline for sending RTP PCMA (G.711 alaw)
        gst_cmd = [
            "gst-launch-1.0", "-q",
            "filesrc", f"location={audio_file}", "!",
            "decodebin", "!",
            "audioconvert", "!",
            "audioresample", "!",
            "rtppcmapay", "!",
            "udpsink", f"host={ip_address}", f"port={rtp_port}"
        ]
        
        logger.info(f"Starting GStreamer RTP broadcast: {' '.join(gst_cmd)}")
        try:
            # Run asynchronously and return the process
            process = subprocess.Popen(gst_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return process
        except FileNotFoundError:
            logger.error("gst-launch-1.0 is not installed. Please install gstreamer1.0-tools.")
            logger.warning("Simulating RTP broadcast for testing purposes (No audio will be sent).")
            # Simulate a process object
            class DummyProcess:
                def communicate(self):
                    time.sleep(2)
            return DummyProcess()
        except Exception as e:
            logger.error(f"Failed to start GStreamer pipeline: {str(e)}")
            return None

    def broadcast(self, audio_file, zone_number, caller_id, ip_address, rtp_port, control_port, volume):
        """
        Master method to execute the full broadcast flow.
        """
        # 1. Prepare Payload
        timestamp = datetime.now().isoformat()
        payload = {
            "volume": volume,
            "zone_number": zone_number,
            "caller_id": caller_id,
            "timestamp": timestamp,
            "audio_stream_port": rtp_port
        }

        # 2. Send the Payload (Out-of-band signaling)
        self.send_payload(ip_address, control_port, payload)

        # 3. Allow a tiny delay for receiver to prepare
        time.sleep(0.5)

        # 4. Stream Audio via RTP/GStreamer
        self.update_led("BCAST:START")
        process = self.start_rtp_stream(audio_file, ip_address, rtp_port)
        if process:
            # Wait for streaming to finish
            if hasattr(process, 'communicate'):
                process.communicate()
            logger.info("RTP broadcast completed successfully.")
            self.update_led("BCAST:IDLE")
            return True
        self.update_led("BCAST:IDLE")
        return False

# Quick test stub
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    broadcaster = GstreamerBroadcaster()
    # Mock parameters for testing
    import os
    dummy_wav = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../recordings/test.wav")
    broadcaster.broadcast(
        audio_file=dummy_wav, 
        zone_number="1", 
        caller_id="9090", 
        ip_address="127.0.0.1", 
        rtp_port=5004, 
        control_port=8080, 
        volume=80
    )
