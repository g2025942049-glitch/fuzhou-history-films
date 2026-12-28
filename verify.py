"""Check the distribution without loading a rendering engine."""
from pathlib import Path
import hashlib
import json
import subprocess

root = Path(__file__).resolve().parent

def timestamp(seconds):
    ms = round(seconds * 1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"

def subtitles(film, rows):
    offset, last, items = 0, 0, []
    for row in rows:
        start = offset / 24
        if film == "iron":
            assert abs(start - row["a"]) < 1e-5
            offset += round((row["b"] - row["a"]) * 24)
        else:
            offset += row["frames"]
        for a, b, body in row["cues"]:
            assert a >= 0 and a < b and start + b <= offset / 24 + 0.001
            assert start + a >= last - 0.001 and body.strip()
            last = start + b
            items.append(f"{len(items)+1}\n{timestamp(start+a)} --> {timestamp(start+b)}\n{body}")
    assert "\n\n".join(items) == (root / "subtitles" / (film + ".srt")).read_text(encoding="utf8").strip()
    print(film, len(items), "captions", offset, "frames")
    return offset

def video(p, frames, scored=False):
    result = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(p)])
    streams = json.loads(result)["streams"]
    assert len(streams) == (2 if scored else 1), p
    if scored:
        track = streams[1]
        assert track["codec_type"] == "audio" and track["codec_name"] == "aac", p
        assert track["channels"] == 2 and track["sample_rate"] == "48000", p
        assert abs(float(track["start_time"])) <= 1 / 24, p
        assert abs(float(track["duration"]) - frames / 24) <= 1 / 24, p
    s = streams[0]
    assert s["codec_type"] == "video" and s["codec_name"] == "h264"
    assert (s["width"], s["height"], s["r_frame_rate"]) == (1920, 1080, "24/1")
    assert int(s["nb_frames"]) == frames, p

if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to enable checks")
    for film in ("hou", "iron"):
        spec = json.loads((root / film / "timeline.json").read_text(encoding="utf8"))
        rows = spec if film == "hou" else spec[1]
        video(root / "films" / (film + ".mp4"), subtitles(film, rows), scored=True)
    for name, n in [("wood",72), ("bust",64), ("stone",54), ("inside",108)]:
        video(root / "hou" / "assets" / (name + ".mp4"), n)
    for row in (root / "SHA256SUMS").read_text(encoding="utf8").splitlines():
        checksum, name = row.split("  ", 1)
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == checksum, name
    print("Distribution verified.")
