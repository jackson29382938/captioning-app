# Local Whisper model setup

Run these commands after the Mac setup in the [README](../README.md). The publisher revision fixes the model files and the weight checksum verifies the download. The app hashes every local model file in its manifest and verifies those hashes on each launch. The download can be reused offline.

## English small model for live bench testing

```sh
model_dir="$HOME/.cache/captioning-app/small-en"
revision=d1d751a5f8271d482d14ca55d9e2deeebbae577f
weights=62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a
.venv/bin/hf download Systran/faster-whisper-small.en \
  config.json model.bin tokenizer.json vocabulary.txt \
  --revision "$revision" --local-dir "$model_dir" &&
printf '%s  %s\n' "$weights" "$model_dir/model.bin" | shasum -a 256 -c - &&
.venv/bin/python -m captioning.server pin-model "$model_dir" \
  --name Systran/faster-whisper-small.en --revision "$revision" > local-model-live.json
```

```sh
HF_HUB_OFFLINE=1 .venv/bin/python -m captioning.server serve --manifest local-model-live.json
```

## Study large-v3 model for batch and comparison

```sh
model_dir="$HOME/.cache/captioning-app/large-v3"
revision=edaa852ec7e145841d8ffdb056a99866b5f0a478
weights=69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1
.venv/bin/hf download Systran/faster-whisper-large-v3 \
  config.json model.bin preprocessor_config.json tokenizer.json vocabulary.json \
  --revision "$revision" --local-dir "$model_dir" &&
printf '%s  %s\n' "$weights" "$model_dir/model.bin" | shasum -a 256 -c - &&
.venv/bin/python -m captioning.server pin-model "$model_dir" \
  --name Systran/faster-whisper-large-v3 --revision "$revision" > local-model.json
```

```sh
HF_HUB_OFFLINE=1 .venv/bin/python -m captioning.batch --manifest local-model.json approved.wav > batch.txt
```
