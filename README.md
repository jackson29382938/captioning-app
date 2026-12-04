# Captioning

A local English caption console for technical talks. The Mac captures audio, runs local Whisper, and serves a read-only caption display to one Chromebook browser over a private LAN. A wired display and a prerecorded smoke test are included.

See the [full operator workflow](docs/operator-workflow.md) for setup, rehearsal, live capture, Chromebook pairing, exports, and pilot verification.

## Start on the Apple Silicon Mac

Install native arm64 Python 3.12, then run:

```sh
./scripts/setup-mac.sh
.venv/bin/python -m captioning.server serve
```

Open **http://127.0.0.1:3000** on the Mac and select **Start replay**. This uses synthetic speech and scripted timing to check transport and exports. **Open wired display** opens the caption display on the Mac. The same smoke test works on Linux with `python3 -m venv .venv` and `.venv/bin/pip install -r requirements-demo.txt`.

### Prepare a local Whisper model

Use the lab’s verified CTranslate2 copy if it is already available. The [model setup guide](docs/models.md) gives exact download revisions and publisher checksums for a fresh installation. Keep the generated manifest local to the host.

```sh
.venv/bin/python -m captioning.server pin-model /path/to/verified/large-v3 \
  --revision YOUR_PINNED_REVISION --device mps --compute-type float16 > local-model.json
.venv/bin/python -m captioning.server serve --manifest local-model.json
```

The app checks model files, faster-whisper 1.2.1, CTranslate2 4.9.1, and the actual device and precision before warming up. It fails at launch if the pinned backend cannot run. Grant microphone access in macOS to the terminal running the host. Windows and Intel Macs can use the viewer after compatibility testing.

Choose **Microphone**, select the input and check the level. Stop checking the input before a new check or start capture directly. **Stop capture** releases the device before you decide whether to finalize the buffered tail. Download TXT and WebVTT after capture. The optional research recording spools a temporary local WAV and makes it available for download after the source is released. Clear the session to delete the temporary copy and clear the captions. Keep recording off unless approved.

### Pair the Chromebook

On an isolated rehearsal LAN with synthetic audio, substitute the Mac’s actual IPv4 address on the selected interface:

```sh
.venv/bin/python -m captioning.server serve --viewer-bind YOUR_MAC_LAN_IP
```

For local Whisper on a LAN, include the verified manifest and a certificate the Chromebook trusts for that IP. Without a trusted setup use the Mac’s wired display.

```sh
.venv/bin/python -m captioning.server serve --manifest local-model.json \
  --viewer-bind YOUR_MAC_LAN_IP --cert /path/to/chain.pem --key /path/to/key.pem
```

Start a session and choose **Create viewer link**. Copy the temporary link to Chrome on the Chromebook or open it using the QR code. The link pairs one browser for up to 45 minutes from issuance. Replace it if the browser changes or the viewing window expires. The connected display retains its final captions when the session ends. **Clear session** clears captions on the connected display. Reloading after the session requires a new active session and credential. Use full screen, text size, contrast, pause and optional announcements from the display toolbar.

### Use a consented replay clip

Convert to 16 kHz mono 16-bit PCM WAV, then run the same verified decoder with a different local source:

```sh
ffmpeg -i approved-input.m4a -ac 1 -ar 16000 -c:a pcm_s16le approved.wav
.venv/bin/python -m captioning.server serve --manifest local-model.json --replay approved.wav
```

## Checks and handoff

```sh
.venv/bin/python -m unittest discover -s tests -v
node --check captioning/web/app.js
```

Use the [venue checklist](docs/venue-checklist.md) and [pilot and release guide](docs/pilot.md) for two-device validation. The [fixture notes](fixtures/README.md) describe the bundled smoke test. Acceptance measurements require the reference Mac, Chromebook, model and approved recordings.
