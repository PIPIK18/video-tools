import argparse
import subprocess
import re
from pathlib import Path
import tempfile
import os


def ffprobe_duration(path):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
           "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {p.stderr}")
    return float(p.stdout.strip())


def detect_silence(path, noise_db=-30, min_silence_len=0.5):
    cmd = [
        "ffmpeg", "-hide_banner", "-i", str(path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_len}",
        "-f", "null", "-"
    ]
    p = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
    stderr = p.stderr

    starts = []
    ends = []
    for line in stderr.splitlines():
        m = re.search(r"silence_start: ([0-9.]+)", line)
        if m:
            starts.append(float(m.group(1)))
        m = re.search(r"silence_end: ([0-9.]+)", line)
        if m:
            ends.append(float(m.group(1)))

    # Pair up starts and ends into silence intervals
    silences = []
    si = 0
    ei = 0
    while si < len(starts) or ei < len(ends):
        if si < len(starts) and (ei >= len(ends) or starts[si] < ends[ei]):
            start = starts[si]
            end = ends[ei] if ei < len(ends) else None
            silences.append((start, end))
            si += 1
            if end is not None:
                ei += 1
        else:
            # orphaned end before a start
            end = ends[ei]
            silences.append((None, end))
            ei += 1

    # Normalize: replace None with 0 or duration
    duration = ffprobe_duration(path)
    normalized = []
    for s, e in silences:
        if s is None:
            s = 0.0
        if e is None:
            e = duration
        # Clamp
        s = max(0.0, min(s, duration))
        e = max(0.0, min(e, duration))
        if e > s:
            normalized.append((s, e))

    # Merge overlapping/adjacent
    if not normalized:
        return []
    normalized.sort()
    merged = [normalized[0]]
    for s, e in normalized[1:]:
        last_s, last_e = merged[-1]
        if s <= last_e + 1e-3:
            merged[-1] = (last_s, max(last_e, e))
        else:
            merged.append((s, e))
    return merged


def invert_intervals(silences, duration):
    if not silences:
        return [(0.0, duration)]
    keeps = []
    prev = 0.0
    for s, e in silences:
        if s > prev + 1e-3:
            keeps.append((prev, s))
        prev = e
    if prev < duration - 1e-3:
        keeps.append((prev, duration))
    return keeps


def extract_segments(input_path, keeps, tempdir, reencode=False):
    seg_paths = []
    for i, (s, e) in enumerate(keeps):
        out = Path(tempdir) / f"seg_{i:03d}.mp4"
        if reencode:
            cmd = [
                "ffmpeg", "-hide_banner", "-y",
                "-ss", str(s), "-to", str(e), "-i", str(input_path),
                "-c:v", "libx264", "-c:a", "aac", str(out)
            ]
        else:
            # Fast copy (may be imprecise)
            cmd = [
                "ffmpeg", "-hide_banner", "-y",
                "-ss", str(s), "-to", str(e), "-i", str(input_path),
                "-c", "copy", str(out)
            ]
        subprocess.run(cmd, check=True)
        seg_paths.append(out)
    return seg_paths


def concat_segments(seg_paths, output_path, tempdir):
    listfile = Path(tempdir) / "segments.txt"
    with open(listfile, "w", encoding="utf-8") as f:
        for p in seg_paths:
            f.write(f"file '{p.as_posix()}'\n")
    cmd = [
        "ffmpeg", "-hide_banner", "-y",
        "-f", "concat", "-safe", "0", "-i", str(listfile),
        "-c", "copy", str(output_path)
    ]
    subprocess.run(cmd, check=True)


def main():
    p = argparse.ArgumentParser(description="Trim silent parts from an MP4 using ffmpeg")
    p.add_argument("input", help="Input MP4 file")
    p.add_argument("output", help="Output MP4 file")
    p.add_argument("--noise", type=float, default=-30.0, help="Noise threshold in dB (default -30)")
    p.add_argument("--min_silence", type=float, default=0.5, help="Minimum silence length in seconds")
    p.add_argument("--reencode", action="store_true", help="Re-encode segments for accurate cutting")
    args = p.parse_args()

    inp = Path(args.input)
    out = Path(args.output)
    if not inp.exists():
        raise SystemExit("Input file not found")

    duration = ffprobe_duration(inp)
    silences = detect_silence(inp, noise_db=args.noise, min_silence_len=args.min_silence)
    keeps = invert_intervals(silences, duration)

    if not keeps:
        print("No non-silent segments found — copying input to output")
        out.write_bytes(inp.read_bytes())
        return

    with tempfile.TemporaryDirectory() as td:
        segs = extract_segments(inp, keeps, td, reencode=args.reencode)
        concat_segments(segs, out, td)

    print(f"Wrote trimmed output to: {out}")


if __name__ == "__main__":
    main()
