# Venue checklist

**Before the event**

- Bring the Apple M1 Pro 16 GB Mac, its power adapter, the Chromebook, USB audio interface, isolated lab router, and USB-C or HDMI display cable. Keep the Mac awake and on power.
- Confirm the app commit, model manifest, local model cache, and warmed MPS float16 backend. Open the smoke replay while disconnected from the internet.
- Test the actual Chromebook on the selected private network. If campus client isolation blocks access, use the isolated router. Bind to the Mac address on that interface. Verify firewall and Chromebook policy. For participant audio, use a trusted certificate with that IP in its subject alternative name or use the wired display.
- Test the venue mixer through the selected interface, set gain using **Check input**, and listen to the source. Record changes to device or gain. Keep research recording off unless the speaker and protocol allow it.
- Pair the Chromebook. Verify full screen, contrast, size, pause, and keyboard navigation. Ask the access reviewer to check opt-in announcements using ChromeVox.
- Confirm the unpaired link cannot receive events and a paired viewer cannot operate the host. Clear rehearsal captions before the talk.

**During the event**

- Start capture, pair the display, and watch queue delay, input level, and visible audio gaps. The paired browser can leave without stopping capture.
- If LAN or browser policy fails, move the Mac’s **Open wired display** window to the external monitor and enter full screen. If an input fails, check the interface and gain or switch to the approved replay after ending capture. Never change model mid-session.

**After the event**

- Stop capture. After the input is released, choose **Finalize tail** or **Discard tail**.
- Download only the approved exports. Clear the session once the operator and accessibility lead have finished with the display, and confirm the connected display clears. Close the display tab on the Chromebook. Store any approved research files in the lab’s restricted location.
