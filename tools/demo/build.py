"""Turn a take into a film. Time runs as it was recorded, except that each wait for the model is played faster.

    python tools/demo/build.py TAKE_DIR docs/demo.mp4
    python tools/demo/build.py TAKE_DIR --sheet           only the stills, on one page, to look at first
"""

from __future__ import annotations

import json
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

KEEP = 3.5  # seconds that are left of each wait


def main() -> None:
    take = Path(sys.argv[1])
    data = json.loads((take / "take.json").read_text(encoding="utf-8"))
    frames, waits = data["frames"], data["waits"]
    if sys.argv[2] == "--sheet":
        return sheet(take, data)

    def played(a: float, b: float) -> float:
        length = b - a
        for wait in waits:
            whole = wait["to"] - wait["from"]
            inside = max(0.0, min(b, wait["to"]) - max(a, wait["from"]))
            if whole > KEEP:
                length -= inside * (1 - KEEP / whole)
        return length

    lines, total = ["ffconcat version 1.0"], 0.0
    for this, following in pairwise(frames):
        span = played(this["t"], following["t"])
        if span > 0:
            lines += [f"file '{(take / 'frames' / this['file']).resolve()}'", f"duration {span:.4f}"]
            total += span
    lines.append(f"file '{(take / 'frames' / frames[-1]['file']).resolve()}'")
    (take / "list.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    import imageio_ffmpeg

    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(take / "list.txt"), "-t", f"{total:.3f}",
        "-vf", "fps=30,crop=1920:1080:0:0,scale=1920:1080:in_color_matrix=bt601:out_color_matrix=bt709:in_range=pc:out_range=tv,format=yuv420p",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-movflags", "+faststart", "-map_metadata", "-1", "-an", str(out),
    ], check=True)
    for moment in data["moments"]:
        print(f"{played(frames[0]['t'], moment['t']):6.1f} s  {moment['name']}")
    print(f"{out}: {total:.1f} s, {out.stat().st_size / 1e6:.1f} MB, recorded in {frames[-1]['t'] - frames[0]['t']:.1f} s")


def sheet(take: Path, data: dict) -> None:
    from PIL import Image

    frames, picks = data["frames"], []
    for moment in data["moments"]:
        shown = max((f for f in frames if f["t"] <= moment["t"] + (0 if moment["name"] == "end" else 1.2)), key=lambda f: f["t"])
        picks.append(take / "frames" / shown["file"])
        print(moment["name"], shown["file"], Image.open(picks[-1]).size)
    page = Image.new("RGB", (3 * 960, -(-len(picks) // 3) * 540), "white")
    for i, path in enumerate(picks):
        page.paste(Image.open(path).resize((960, 540)), ((i % 3) * 960, (i // 3) * 540))
    page.save(take / "sheet.jpg", quality=86)


main()
