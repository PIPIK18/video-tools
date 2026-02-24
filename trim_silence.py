import argparse
import subprocess
import re
from pathlib import Path
import tempfile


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


def filter_short_keeps(keeps, min_keep):
    if min_keep <= 0:
        return keeps
    return [(s, e) for (s, e) in keeps if (e - s) >= min_keep]


def merge_intervals(intervals):
    if not intervals:
        return []
    items = sorted(intervals)
    merged = [items[0]]
    for s, e in items[1:]:
        ps, pe = merged[-1]
        if s <= pe + 1e-3:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def add_padding(keeps, pre_roll, post_roll, duration):
    if pre_roll <= 0 and post_roll <= 0:
        return keeps
    expanded = [(max(0.0, s - pre_roll), e + post_roll) for (s, e) in keeps]
    clamped = [(s, min(e, duration)) for (s, e) in expanded if e > s]
    return merge_intervals(clamped)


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


def reencode_with_filtergraph(input_path, keeps, output_path):
    if not keeps:
        raise RuntimeError("No segments to keep")

    filter_parts = []
    concat_inputs = []
    for i, (s, e) in enumerate(keeps):
        filter_parts.append(f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
        filter_parts.append(f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS[a{i}]")
        concat_inputs.append(f"[v{i}][a{i}]")

    filter_parts.append(
        "".join(concat_inputs) + f"concat=n={len(keeps)}:v=1:a=1[vout][aout]"
    )
    filter_complex = ";".join(filter_parts)

    # On Windows, very long filter graphs can exceed command-line limits.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".ffscript", delete=False, encoding="utf-8") as f:
        f.write(filter_complex)
        script_path = Path(f.name)

    try:
        cmd = [
            "ffmpeg", "-hide_banner", "-y",
            "-i", str(input_path),
            "-filter_complex_script", str(script_path),
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-c:a", "aac",
            str(output_path),
        ]
        subprocess.run(cmd, check=True)
    finally:
        script_path.unlink(missing_ok=True)


def concat_segments(seg_paths, output_path, tempdir, reencode=False):
    listfile = Path(tempdir) / "segments.txt"
    with open(listfile, "w", encoding="utf-8") as f:
        for p in seg_paths:
            f.write(f"file '{p.as_posix()}'\n")
    if reencode:
        cmd = [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "concat", "-safe", "0", "-i", str(listfile),
            "-map", "0",
            "-c:v", "libx264", "-c:a", "aac", str(output_path)
        ]
    else:
        cmd = [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "concat", "-safe", "0", "-i", str(listfile),
            "-map", "0",
            "-c", "copy", str(output_path)
        ]
    subprocess.run(cmd, check=True)


def main():
    p = argparse.ArgumentParser(description="Trim silent parts from an MP4 using ffmpeg")
    p.add_argument("input", help="Input MP4 file")
    p.add_argument("output", help="Output MP4 file")
    p.add_argument("--noise", type=float, default=-30.0, help="Noise threshold in dB (default -30)")
    p.add_argument("--min_silence", type=float, default=0.5, help="Minimum silence length in seconds")
    p.add_argument(
        "--min_keep",
        type=float,
        default=2.0,
        help="Minimum non-silent segment length to keep in seconds (default 2.0)",
    )
    p.add_argument(
        "--pre_roll",
        type=float,
        default=0.0,
        help="Seconds to keep before each kept segment (default 0.0)",
    )
    p.add_argument(
        "--post_roll",
        type=float,
        default=0.0,
        help="Seconds to keep after each kept segment (default 0.0)",
    )
    p.add_argument("--reencode", action="store_true", help="Re-encode segments for accurate cutting")
    args = p.parse_args()

    inp = Path(args.input)
    out = Path(args.output)
    if not inp.exists():
        raise SystemExit("Input file not found")

    duration = ffprobe_duration(inp)
    silences = detect_silence(inp, noise_db=args.noise, min_silence_len=args.min_silence)
    raw_keeps = invert_intervals(silences, duration)
    keeps = filter_short_keeps(raw_keeps, args.min_keep)
    dropped = len(raw_keeps) - len(keeps)
    keeps = add_padding(keeps, args.pre_roll, args.post_roll, duration)
    print(
        f"Detected {len(raw_keeps)} non-silent segments, keeping {len(keeps)} "
        f"(dropped {dropped} shorter than {args.min_keep:.2f}s, "
        f"pre-roll {args.pre_roll:.2f}s, post-roll {args.post_roll:.2f}s)"
    )

    if not keeps:
        print("No segments matched after filtering - copying input to output")
        out.write_bytes(inp.read_bytes())
        return

    if args.reencode:
        reencode_with_filtergraph(inp, keeps, out)
    else:
        with tempfile.TemporaryDirectory() as td:
            segs = extract_segments(inp, keeps, td, reencode=False)
            concat_segments(segs, out, td, reencode=False)

    print(f"Wrote trimmed output to: {out}")


if __name__ == "__main__":
    main()
