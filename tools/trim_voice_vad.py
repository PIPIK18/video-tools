import argparse
import subprocess
import tempfile
import wave
from collections import deque
from pathlib import Path


def make_webrtc_vad(mode):
    try:
        import webrtcvad
        return webrtcvad.Vad(mode)
    except ModuleNotFoundError as exc:
        if exc.name != "pkg_resources":
            raise RuntimeError(
                "Missing dependency 'webrtcvad'. Install with: pip install webrtcvad"
            ) from exc

        # Fallback for environments where pkg_resources is unavailable but
        # the compiled _webrtcvad module exists.
        try:
            import _webrtcvad
        except ModuleNotFoundError as inner_exc:
            raise RuntimeError(
                "Missing dependency 'webrtcvad'. Install with: pip install webrtcvad"
            ) from inner_exc

        class FallbackVad:
            def __init__(self, mode_value):
                self._vad = _webrtcvad.create()
                _webrtcvad.init(self._vad)
                _webrtcvad.set_mode(self._vad, mode_value)

            def is_speech(self, buf, sample_rate):
                length = int(len(buf) / 2)
                return _webrtcvad.process(self._vad, sample_rate, buf, length)

        return FallbackVad(mode)
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency 'webrtcvad'. Install with: pip install webrtcvad"
        ) from exc


def ffprobe_duration(path):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {p.stderr}")
    return float(p.stdout.strip())


def extract_mono_wav(input_path, wav_path, sample_rate=16000, audio_filter=""):
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-sample_fmt",
        "s16",
    ]
    if audio_filter.strip():
        cmd.extend(["-af", audio_filter])
    cmd.append(str(wav_path))
    subprocess.run(cmd, check=True)


def merge_intervals(intervals, max_gap=0.0):
    if not intervals:
        return []
    intervals = sorted(intervals)
    merged = [intervals[0]]
    for s, e in intervals[1:]:
        ps, pe = merged[-1]
        if s <= pe + max_gap:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def apply_padding(intervals, pre_roll, post_roll, duration):
    if not intervals:
        return []
    padded = []
    for s, e in intervals:
        ns = max(0.0, s - pre_roll)
        ne = min(duration, e + post_roll)
        if ne > ns:
            padded.append((ns, ne))
    return merge_intervals(padded, max_gap=1e-3)


def filter_short(intervals, min_len):
    if min_len <= 0:
        return intervals
    return [(s, e) for (s, e) in intervals if (e - s) >= min_len]


def detect_voice_segments_with_webrtcvad(
    wav_path,
    frame_ms=30,
    aggressiveness=2,
    min_voice_len=0.8,
    max_gap_merge=0.25,
    window_ms=300,
    start_ratio=0.90,
    end_ratio=0.90,
):
    vad = make_webrtc_vad(aggressiveness)

    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        sample_rate = wf.getframerate()
        if channels != 1 or sample_width != 2:
            raise RuntimeError("Expected mono 16-bit PCM WAV for VAD")
        if sample_rate not in (8000, 16000, 32000, 48000):
            raise RuntimeError(f"Unsupported sample rate for webrtcvad: {sample_rate}")

        audio_bytes = wf.readframes(wf.getnframes())

    frame_size = int(sample_rate * (frame_ms / 1000.0) * 2)
    if frame_size <= 0:
        raise RuntimeError("Invalid frame size")

    frame_sec = frame_ms / 1000.0
    flags = []

    for i in range(0, len(audio_bytes) - frame_size + 1, frame_size):
        frame = audio_bytes[i : i + frame_size]
        voiced = vad.is_speech(frame, sample_rate)
        flags.append(bool(voiced))

    window_frames = max(1, int(window_ms / frame_ms))
    history = deque(maxlen=window_frames)
    segments = []
    triggered = False
    seg_start = 0.0

    for idx, voiced in enumerate(flags):
        history.append(voiced)
        voiced_ratio = (sum(history) / len(history)) if history else 0.0
        unvoiced_ratio = 1.0 - voiced_ratio

        if not triggered:
            if len(history) == window_frames and voiced_ratio >= start_ratio:
                start_idx = max(0, idx - window_frames + 1)
                seg_start = start_idx * frame_sec
                triggered = True
        else:
            if len(history) == window_frames and unvoiced_ratio >= end_ratio:
                end_idx = max(0, idx - window_frames + 1)
                seg_end = max(seg_start, end_idx * frame_sec)
                if seg_end > seg_start:
                    segments.append((seg_start, seg_end))
                triggered = False

    if triggered:
        end_time = len(flags) * frame_sec
        if end_time > seg_start:
            segments.append((seg_start, end_time))

    segments = merge_intervals(segments, max_gap=max_gap_merge)
    segments = filter_short(segments, min_voice_len)
    return segments


def reencode_with_filtergraph(input_path, keeps, output_path, output_audio_filter=""):
    if not keeps:
        raise RuntimeError("No segments to keep")

    filter_parts = []
    concat_inputs = []
    for i, (s, e) in enumerate(keeps):
        filter_parts.append(f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
        filter_parts.append(f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{i}]")
        concat_inputs.append(f"[v{i}][a{i}]")

    filter_parts.append("".join(concat_inputs) + f"concat=n={len(keeps)}:v=1:a=1[vout][aout]")
    audio_label = "aout"
    if output_audio_filter.strip():
        filter_parts.append(f"[aout]{output_audio_filter}[afinal]")
        audio_label = "afinal"
    filter_complex = ";".join(filter_parts)

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".ffscript", delete=False, encoding="utf-8"
    ) as f:
        f.write(filter_complex)
        script_path = Path(f.name)

    try:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(input_path),
            "-filter_complex_script",
            str(script_path),
            "-map",
            "[vout]",
            "-map",
            f"[{audio_label}]",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(output_path),
        ]
        subprocess.run(cmd, check=True)
    finally:
        script_path.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(
        description="Trim non-voice parts from a video using WebRTC VAD"
    )
    p.add_argument("input", help="Input video file")
    p.add_argument("output", help="Output video file")
    p.add_argument(
        "--vad_mode",
        type=int,
        default=2,
        choices=[0, 1, 2, 3],
        help="WebRTC VAD aggressiveness, 0 least aggressive and 3 most aggressive",
    )
    p.add_argument(
        "--frame_ms",
        type=int,
        default=30,
        choices=[10, 20, 30],
        help="Frame size in ms for VAD",
    )
    p.add_argument(
        "--min_voice",
        type=float,
        default=0.8,
        help="Minimum voiced segment length to keep in seconds",
    )
    p.add_argument(
        "--merge_gap",
        type=float,
        default=0.25,
        help="Merge voiced segments separated by <= this many seconds",
    )
    p.add_argument(
        "--window_ms",
        type=int,
        default=300,
        help="VAD decision window in milliseconds",
    )
    p.add_argument(
        "--start_ratio",
        type=float,
        default=0.90,
        help="Voiced ratio in decision window required to start a segment (0..1)",
    )
    p.add_argument(
        "--end_ratio",
        type=float,
        default=0.90,
        help="Unvoiced ratio in decision window required to end a segment (0..1)",
    )
    p.add_argument(
        "--detect_filter",
        type=str,
        default="highpass=f=120,lowpass=f=3400,afftdn=nf=-20",
        help="FFmpeg audio filter used only for voice detection",
    )
    p.add_argument(
        "--output_audio_filter",
        type=str,
        default="",
        help="Optional FFmpeg filter applied to output audio after trimming",
    )
    p.add_argument(
        "--strict",
        action="store_true",
        help="Apply stricter anti-noise detection presets",
    )
    p.add_argument(
        "--pre_roll",
        type=float,
        default=0.35,
        help="Seconds to keep before each voiced segment",
    )
    p.add_argument(
        "--post_roll",
        type=float,
        default=0.60,
        help="Seconds to keep after each voiced segment",
    )
    args = p.parse_args()
    if not (0.0 <= args.start_ratio <= 1.0 and 0.0 <= args.end_ratio <= 1.0):
        raise SystemExit("--start_ratio and --end_ratio must be between 0 and 1")
    if args.window_ms < args.frame_ms:
        args.window_ms = args.frame_ms

    if args.strict:
        args.vad_mode = 3
        args.min_voice = max(args.min_voice, 1.2)
        args.merge_gap = min(args.merge_gap, 0.12)
        args.window_ms = max(args.window_ms, 450)
        args.start_ratio = max(args.start_ratio, 0.95)
        args.end_ratio = max(args.end_ratio, 0.95)

    inp = Path(args.input)
    out = Path(args.output)
    if not inp.exists():
        raise SystemExit(f"Input file not found: {inp}")

    duration = ffprobe_duration(inp)

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "audio_for_vad.wav"
        print("Phase 1/3: Extracting audio for VAD...")
        extract_mono_wav(inp, wav_path, sample_rate=16000, audio_filter=args.detect_filter)

        print("Phase 2/3: Detecting voice segments...")
        raw_segments = detect_voice_segments_with_webrtcvad(
            wav_path=wav_path,
            frame_ms=args.frame_ms,
            aggressiveness=args.vad_mode,
            min_voice_len=args.min_voice,
            max_gap_merge=args.merge_gap,
            window_ms=args.window_ms,
            start_ratio=args.start_ratio,
            end_ratio=args.end_ratio,
        )

    keeps = apply_padding(
        intervals=raw_segments,
        pre_roll=args.pre_roll,
        post_roll=args.post_roll,
        duration=duration,
    )

    print(
        f"Detected {len(raw_segments)} voiced segments, keeping {len(keeps)} "
        f"after padding (pre {args.pre_roll:.2f}s, post {args.post_roll:.2f}s)"
    )

    if not keeps:
        print("No voiced segments found. Copying input to output.")
        out.write_bytes(inp.read_bytes())
        return

    print("Phase 3/3: Rendering output...")
    reencode_with_filtergraph(inp, keeps, out, output_audio_filter=args.output_audio_filter)
    print(f"Wrote output to: {out}")


if __name__ == "__main__":
    main()
