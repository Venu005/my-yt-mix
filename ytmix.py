#!/usr/bin/env python3
"""ytmix — paste a YouTube Mix (or any playlist) link, get the songs.

Usage:
    ytmix.py                         # asks you for the link
    ytmix.py "<link>"                # MP3s of the mix (first 50 tracks)
    ytmix.py "<link>" -n 100         # grab up to 100 tracks
    ytmix.py "<link>" --video        # MP4 video instead of MP3
    ytmix.py "<link>" --cookies chrome   # needed for "My Mix" (RDMM...) links

Works with youtube.com and music.youtube.com links. Mixes are endless radio
lists, so we cap them with -n. Re-running skips tracks you already have.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def check_link(url: str) -> str:
    q = parse_qs(urlparse(url).query)
    lst = q.get("list", [""])[0]
    if not lst:
        sys.exit("That link has no playlist in it (no 'list=' part).\n"
                 "Open the Mix on YouTube, click a song in it, and copy that URL.")
    if lst.startswith("RD") and len(lst) == 13 and "v" not in q:
        # A plain "playlist?list=RD<videoid>" mix: rebuild it as a watch URL,
        # which is the form YouTube actually serves mixes through.
        url = f"https://www.youtube.com/watch?v={lst[2:]}&list={lst}"
    return url


def main() -> None:
    p = argparse.ArgumentParser(description="Download a YouTube Mix / playlist.")
    p.add_argument("url", nargs="?", help="YouTube Mix or playlist link")
    p.add_argument("-n", "--limit", type=int, default=50, help="max tracks (default 50)")
    p.add_argument("-o", "--out", default=str(Path.home() / "Music" / "YouTube Mixes"),
                   help="where to save (default ~/Music/YouTube Mixes)")
    p.add_argument("--video", action="store_true", help="save MP4 video instead of MP3")
    p.add_argument("--cookies", metavar="BROWSER",
                   help="use your browser login (chrome, safari, firefox, brave, edge)")
    a = p.parse_args()

    if not shutil.which("yt-dlp"):
        sys.exit("yt-dlp is missing. Install it with:  brew install yt-dlp")

    url = a.url or input("Paste the YouTube Mix link: ").strip()
    url = check_link(url)
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    cmd = [
        "yt-dlp", url,
        "--yes-playlist",
        "--lazy-playlist",              # mixes are huge; stop paging once we have enough
        "--playlist-items", f"1:{a.limit}",
        "--ignore-errors",              # skip deleted / blocked videos
        "--no-overwrites",
        "--download-archive", str(out / ".downloaded.txt"),
        "--embed-metadata", "--embed-thumbnail",
        "-o", str(out / "%(playlist_title|Mix)s" / "%(playlist_index)03d - %(title)s.%(ext)s"),
    ]
    if a.video:
        cmd += ["-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
                "--merge-output-format", "mp4"]
    else:
        cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
    if a.cookies:
        cmd += ["--cookies-from-browser", a.cookies]

    print(f"Saving to: {out}\n")
    code = subprocess.call(cmd)
    print(f"\nDone. Files are in: {out}" if code == 0 else
          f"\nFinished with some errors (code {code}) — usually a few unavailable videos.")
    sys.exit(code)


if __name__ == "__main__":
    main()
