# my-yt-mix

Download songs from a YouTube **Mix** (the endless "Mix - …" radio playlists) as MP3s, from your phone or your Mac.

Paste a Mix link → see the songs (with thumbnails and ▶ preview links) → tick the ones you want → download them as MP3 (or MP4). Save songs one at a time or all together as a `.zip`.

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) + ffmpeg. No other dependencies.

## Setup (macOS)

```bash
brew install yt-dlp ffmpeg
```

## Phone-friendly web page

```bash
python3 ytmix_web.py
```

It prints the links (a Tailscale one too, if connected):

```
Mac:   http://localhost:8765/?k=<key>
Phone: http://192.168.x.x:8765/?k=<key>   (same Wi-Fi)
```

Open the **Phone** link on your phone (same Wi-Fi as the Mac). Tip: in Safari, use Share → *Add to Home Screen* so it opens like an app. The `?k=` key keeps other people on your Wi-Fi out; it's saved in `~/Music/YouTube Mixes/.web-token`. Delete that file to get a new key.

Files are saved on the Mac in `~/Music/YouTube Mixes/<mix name>/` (change it with `-o`).

### Your personal "My Mix"

Links with `list=RDMM` are your personal *My Mix* and need your YouTube login. Turn on **Use my YouTube account** and pick the browser on the Mac where you're signed in to YouTube. The page then uses that browser's login, so macOS may ask once for permission to read it. With the switch off, the page shows that song's regular Mix instead.

### Why it runs on your Mac rather than a cloud server

YouTube blocks most downloads coming from cloud/datacenter servers ("Sign in to confirm you're not a bot"). Running on your own Mac uses your home connection, which works. To use it away from home, put the Mac and phone on [Tailscale](https://tailscale.com) and open the Mac's Tailscale IP instead.

## Command line

```bash
python3 ytmix.py "<mix link>"            # first 50 songs as MP3
python3 ytmix.py "<mix link>" -n 100     # up to 100 songs
python3 ytmix.py "<mix link>" --video    # MP4 instead
python3 ytmix.py "<mix link>" --cookies brave   # personal My Mix
```

Only download things you have the right to.
