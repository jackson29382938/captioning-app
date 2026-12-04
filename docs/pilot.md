# Pilot verification and handoff

## Reference hardware and configuration

| Record before each run | Value |
| --- | --- |
| Mac model and memory | Apple M1 Pro, 16 GB (reference) |
| macOS build, power and sleep settings | |
| App commit, model revision and SHA-256 manifest | |
| CTranslate2 device and compute type | MPS float16 (planned) |
| Source interface, gain and original capture rate | |
| Decode profile | 5 s window, 1.25 s nominal hop, 3 s first decode, 1.65 s holdback, English, VAD disabled |
| Chromebook model, ChromeOS and Chrome versions | |
| Network path, certificate if used, and clock alignment error | |
| Operator, maintainer and backup | |

## Rehearsal

1. Run the original smoke replay over both the venue network and isolated router, then reproduce it with the Mac's wired display. Pair, refresh, and verify finalized captions persist on a connected display after stop. Quickly swap the paired link and verify the old browser is disconnected.
2. Compare at least one easier consented recording and one with technical words, pauses, and varied volume. Run each in batch and through the streaming pipeline at normal speed. Repeat streaming with identical settings. Capture TXT and WebVTT, label the conditions, and keep raw data in the lab’s restricted location. Record mic and venue mixer tests separately.
3. In a separate run, interrupt Chromebook Wi-Fi for 15 seconds. Verify that the display says **Reconnecting**, retains its last text, and catches up without duplication after reconnect. Refresh and verify the snapshot. Repeat with a new session to check that an old browser credential does not bring back the previous talk.
4. Unplug the input and run an overload check. Look for visible gaps or delayed status and confirm the same lost spans appear in WebVTT. Check that stopping releases input before resolving the tail. Verify the manual export and clear flow.
5. Check keyboard navigation, ChromeVox, zoom, high contrast, full screen and recovery messaging on the Chromebook. Observe traffic for the operator and viewer with the approved lab tools. Verify the live path stays on the LAN and that source audio, control endpoints, and archives are unavailable to a paired viewer.

## Scoring and acceptance

Score exported TXT with the checked reference. The bundled scorer case-folds and normalizes punctuation, uses minimum-edit WER, reports omitted reference word spans, and counts adjacent repeated-word insertions. It reports count-based technical term recall with `--term` repeated. For the paper comparison, use the manuscript's normalization on both conditions and review phrase repeats and missed term occurrences against aligned audio.

```sh
python3 scripts/evaluate.py score reference.txt captions.txt --term "bounded queue"
.venv/bin/python -m captioning.batch --manifest local-model.json approved.wav > batch.txt
```

For latency, capture audio and the Chromebook screen in the same recording. Mark the spoken phrase end, first provisional appearance, and first finalized appearance for each marker in a copy of [markers.csv](markers.csv). Leave a field blank if the caption is absent. If using separate clocks, calibrate them and write down the alignment error. Record host decode time and backlog separately from actual display time. The helper uses nearest-rank p95 and reports missing observations.

```sh
python3 scripts/evaluate.py latency markers.csv
```

After warm-up, the pilot target is a 20-minute talk with p95 finalized display delay at most 5 seconds, stable backlog, and zero unreported dropped spans. Compare repeated rehearsals and publish measured numbers only after checking the representative hardware, device mix, and network. If large-v3 fails the gate, pin a separate turbo or smaller-model manifest and compare identical fixtures, then make an explicit release decision. Resume large-v3 for the batch condition if appropriate.

## Release

- Select the lab’s GitHub repository and confirm repository visibility and license ownership. Commit only app code, CI, documentation, and approved synthetic fixtures. Keep the local manifest with lab machine details, any vendor weights, and research data outside the release.
- Run CI and have a second maintainer follow the setup and score a smoke test using a clean checkout. Attach completed device measurements before declaring the live profile ready.
- Tag the reviewed commit and publish its archive and local setup instructions. A Vercel site and Supabase catalog are optional. Deploy public material only after verifying terms, eligibility and fixture rights. Keep the live session and viewer credentials outside both services.
