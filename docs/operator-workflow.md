# Captioning app workflow

The Mac runs Whisper and controls the session. The Chromebook displays captions in Chrome. You can also use the Mac’s wired display with an external monitor.

## 1. Start the app on the Mac

On a fresh Apple Silicon Mac, unzip the handoff, install native Python 3.12, and open Terminal in the extracted `captioning-app` folder. Run `./scripts/setup-mac.sh`, then follow the model setup guide to download and verify the pinned weights and create `local-model-live.json`. After setup, the app and model run offline. [Model setup guide](models.md)

From the `captioning-app` folder, run:

```sh
HF_HUB_OFFLINE=1 .venv/bin/python -m captioning.server serve \
  --manifest local-model-live.json
```

Keep Terminal open. The console should show `small.en`, `mps`, and `float16`. Press **Control-C** in Terminal when you’re done. If you’re switching launch modes, end and clear the current session before restarting the server. [Open the operator console](http://127.0.0.1:3000)

## 2. Rehearse on the Mac

1. Open the operator console and select **Prerecorded replay**.
2. Click **Open wired display**. Move that window to the audience monitor if you’re using one.
3. Click **Start replay**. Watch tentative captions turn into finalized captions.
4. When replay finishes, download **TXT** and **WebVTT** and open both files. TXT is the readable transcript. WebVTT includes cue times and any flagged audio gaps.
5. Click **Clear session** and confirm the wired display clears.

To test the display with the exact 57-word scripted fixture, start the server without a model manifest. With the manifest, **Start replay** runs real Whisper on the fixture, so the wording can vary.

## 3. Check the microphone or venue mixer

1. Connect the venue mixer or USB audio interface before starting capture. In the console, select **Microphone** and use **Refresh input devices** if needed.
2. Select the intended input and click **Check input**. Have someone speak into the actual mic or send a known signal through the mixer. Confirm that the meter moves with speech and stays below clipping.
3. If the meter stays flat, check the selected input, mixer mute and gain, and **System Settings → Privacy & Security → Microphone** for the app that launched the captioning server. Recheck the meter before proceeding. On the bench Mac, the built-in mic opened, but speaker playback produced no input signal.
4. Stop the input check, leave **Save a research recording** off unless the recording is approved, and click **Start capture**. Speak a short phrase and confirm it appears on the display.
5. Click **Stop capture**. Once the input releases, select **Finalize tail** to keep the last buffered speech or **Discard tail** to drop it. Export any approved files, then clear the rehearsal.

## 4. Pair the Chromebook

Connect both devices to the isolated lab network. Keep the operator console on the Mac. For live audio, use a certificate the Chromebook trusts that covers the Mac’s IP address. Substitute the actual IP and certificate paths:

```sh
HF_HUB_OFFLINE=1 .venv/bin/python -m captioning.server serve \
  --manifest local-model-live.json \
  --viewer-bind YOUR_MAC_LAN_IP \
  --cert /path/to/chain.pem \
  --key /path/to/key.pem
```

1. Start a rehearsal session on the Mac and click **Create viewer link**.
2. Open the temporary link or scan its QR code on the Chromebook. It pairs one browser for up to 45 minutes from issuance. Use **Replace viewer link** if you change browsers or need a fresh link.
3. On the Chromebook, check full screen, text size, high contrast, keyboard navigation, pause and resume scrolling, and ChromeVox announcements if needed.
4. During a rehearsal, disconnect the Chromebook for 15 seconds. Confirm it retains the last captions, shows **Reconnecting**, and catches up without duplicate lines. Refresh while capture is active and confirm the current captions return.
5. If the Chromebook cannot connect or trust the certificate, use **Open wired display** on the Mac and move it to the external monitor. For a synthetic-only network rehearsal, start the server with `--viewer-bind YOUR_MAC_LAN_IP` and omit the manifest and certificate flags.

## 5. Run the event

- **Before the talk**, put the Mac on power, prevent sleep, confirm the selected input has signal, and clear the rehearsal captions.
- **During the talk**, watch the input meter, queue delay, and flagged audio gaps. If the Chromebook loses its connection, capture can continue on the Mac. Switch to the wired display if the viewer cannot recover.
- **After the talk**, stop capture and resolve the tail. Download only the approved TXT, WebVTT, or opt-in WAV files. Once the audience is done reading, click **Clear session**, confirm the connected display clears, and close the Chromebook tab. Store approved files in the lab’s restricted location. [Venue checklist](venue-checklist.md)

## 6. Verify accuracy and the five-second venue target

Use approved speech recordings and checked reference transcripts. Convert each recording to the app’s WAV format and play it through the same caption pipeline:

```sh
ffmpeg -i approved-input.m4a -ac 1 -ar 16000 -c:a pcm_s16le approved.wav

HF_HUB_OFFLINE=1 .venv/bin/python -m captioning.server serve \
  --manifest local-model-live.json \
  --replay approved.wav
```

Add the same `--viewer-bind`, `--cert`, and `--key` flags from step 4 for the Chromebook run. In the console, select **Prerecorded replay**, click **Start replay**, and export the finished transcript as `captions.txt`. Score it against the reference:

```sh
.venv/bin/python scripts/evaluate.py score reference.txt captions.txt \
  --term "bounded queue"
```

Replace the example term with a phrase from the recording. Repeat `--term` for additional phrases. The scorer reports word error rate, missed spans, and term recall.

For latency, record the replay audio and the actual Chromebook screen together. Copy [the marker template](markers.csv) to `markers.csv` in the app folder and enter the spoken phrase end, first tentative appearance, and first finalized appearance for each marker. Leave missing captions blank. Run:

```sh
.venv/bin/python scripts/evaluate.py latency markers.csv
```

Use a **20-minute rehearsal** to check that finalized p95 is at most **five seconds**, backlog stays stable, and any dropped audio is visibly flagged. Report the missing-marker count alongside p95. The Mac-only synthetic run measured **3.09 seconds** on 156 matched markers, with 116 unmatched. Venue sign-off still needs the live input, actual Chromebook, and approved speech. [Pilot guide](pilot.md)
