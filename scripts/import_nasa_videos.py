#!/usr/bin/env python3
"""Fetch and prepare a curated set of NASA SVS animations for Reels."""
import json, os, re, subprocess, sys, urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "videos"
RAW = Path("/tmp/nasa-reels-raw")
OUT.mkdir(exist_ok=True)
RAW.mkdir(exist_ok=True)

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self.hrefs.append(v)

def fetch(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "SupernovaReelsLibrary/1.0 (NASA SVS public-domain media collector)"})
    with urllib.request.urlopen(req, timeout=90) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk: break
            f.write(chunk)

items = json.loads((ROOT / "video-sources.json").read_text())
done, failures = [], []
for i, item in enumerate(items, 1):
    name = item["filename"]
    try:
        source_url = item.get("download_url")
        if not source_url:
            req = urllib.request.Request(item["page"], headers={"User-Agent": "Mozilla/5.0"})
            html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
            parser = Links(); parser.feed(html)
            candidates = [urljoin(item["page"], h) for h in parser.hrefs if unquote(urlparse(h).path).endswith("/" + name)]
            if not candidates:
                # NASA pages sometimes expose media links in embedded JSON rather than anchors.
                candidates = [urljoin(item["page"], m.group(1).replace("\\/", "/")) for m in re.finditer(r"""["']([^"']*""" + re.escape(name) + r""")["']""", html)]
            if not candidates:
                raise RuntimeError("Exact MP4 link not found on source page")
            source_url = candidates[0]
        raw = RAW / name
        fetch(source_url, raw)
        target = OUT / (Path(name).stem + "_reel.mp4")
        vf = "scale='if(gte(iw,ih),720,-2)':'if(gte(iw,ih),-2,1280)'"
        subprocess.run(["ffmpeg","-y","-i",str(raw),"-t","20","-vf",vf,"-c:v","libx264","-preset","veryfast","-crf","27","-an","-movflags","+faststart",str(target)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        probe = subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(target)],text=True).strip()
        duration = float(probe)
        if duration < 5 or target.stat().st_size < 100_000:
            raise RuntimeError(f"Output failed basic media validation (duration={duration:.1f}s, size={target.stat().st_size})")
        done.append({**item,"file":str(target.relative_to(ROOT)),"source_url":source_url,"duration_seconds":round(duration,2),"size_bytes":target.stat().st_size,"audio":"removed"})
        print(f"[{i}/{len(items)}] OK {target.name} ({duration:.1f}s, {target.stat().st_size//1024} KB)")
    except Exception as e:
        failures.append((name,str(e)))
        print(f"[{i}/{len(items)}] FAIL {name}: {e}",file=sys.stderr)

(ROOT / "videos" / "SOURCE-AND-LICENSES.json").write_text(json.dumps(done,indent=2)+"\n")
if failures:
    print("Failures:", json.dumps(failures,indent=2), file=sys.stderr)
if len(done) != 20:
    raise SystemExit(f"Expected 20 verified downloads; only {len(done)} succeeded. Nothing will be committed.")
