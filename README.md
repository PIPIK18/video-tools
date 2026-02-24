# Video Trimmer

This folder now has two trimming modes:

- `trim_silence.py`: threshold-based silence trimming (fast to tune).
- `tools/trim_voice_vad.py`: voice-focused trimming with WebRTC VAD (better at ignoring random non-voice sounds).

## Recommended Structure

- Keep scripts in `video-trimmer/` and `video-trimmer/tools/`.
- Keep source videos in `video-trimmer/` or a separate `input/` folder.
- Keep final exports in an `output/` folder if you want cleaner runs.

## Voice Detector (New)

Install dependency once:

```powershell
pip install webrtcvad
```

Run from project root:

```powershell
python .\video-trimmer\tools\trim_voice_vad.py .\video-trimmer\test1.mp4 .\video-trimmer\out_voice.mp4 --vad_mode 2 --min_voice 0.8 --merge_gap 0.25 --pre_roll 0.35 --post_roll 0.60
```

Stricter anti-noise run:

```powershell
python .\video-trimmer\tools\trim_voice_vad.py .\video-trimmer\test1.mp4 .\video-trimmer\out_voice_strict.mp4 --strict --min_voice 1.2 --merge_gap 0.10 --pre_roll 0.25 --post_roll 0.45
```

Useful tuning:

- `--vad_mode 0..3`:
  - `0` keeps more audio, including noise.
  - `3` is strict, may miss quiet speech.
- `--min_voice`:
  - increase to remove short bursts.
- `--merge_gap`:
  - increase to avoid over-choppy cuts.
- `--pre_roll` and `--post_roll`:
  - keep natural context before/after speech.
- `--strict`:
  - stricter anti-noise preset.
- `--detect_filter`:
  - preprocessing filter used for detection (speech-band + denoise by default).

## Existing UI

Current UI launcher:

```powershell
python .\open_trim_ui.py
```

## Voice VAD UI

Launch dedicated UI for voice detection mode:

```powershell
python .\open_trim_voice_ui.py
```
