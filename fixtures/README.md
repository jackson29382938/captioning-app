# Synthetic rehearsal recording

The six original technical-speech lines in `smoke.txt` are generated with the Flite `kal` voice. No participant speech, study data, or manuscript transcript is included. The WAV is 16 kHz, mono, signed 16-bit PCM. The word times in `smoke.words.json` are approximate scripted timings for transport testing. Use checked references and audio markers for accuracy or latency measurements.

Regenerate with `python3 scripts/make_fixture.py` and an FFmpeg build containing the `flite` filter. Flite and the bundled voice used to synthesize the fixture are distributed by Carnegie Mellon under its permissive license. This project includes only the synthesized audio. [Flite license](https://github.com/festvox/flite/blob/master/COPYING)
