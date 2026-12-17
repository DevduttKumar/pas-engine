IVR Sound Files Required:
========================

Place the following .wav files (8000Hz, 16-bit, mono) in this directory:

1. welcome.wav     - "Welcome to Railway Announcement System. Please enter your 4 digit PIN."
2. retry_pin.wav   - "Invalid PIN. Please try again."
3. max_retries.wav - "Maximum attempts exceeded. Goodbye."
4. ask_zone.wav    - "Authentication successful. Please enter zone number."
5. retry_zone.wav  - "Invalid zone. Please enter a valid zone number."
6. start_record.wav - "Please record your announcement after the beep. Press hash when done."
7. goodbye.wav     - "Thank you. Your announcement has been recorded successfully. Goodbye."

Note: Files should be in 8000Hz, 16-bit, mono PCM format for FreeSWITCH compatibility.
