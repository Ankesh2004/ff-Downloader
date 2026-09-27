# ⚡ FuckingFast Downloader

A sleek, dark-themed GUI downloader for **fuckingfast.co** links. Paste a bunch of links, hit download, and let it rip. No browser clicking, no ads, no bullshit.

![Python](https://img.shields.io/badge/Python-3.8+-blue?style=flat-square&logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey?style=flat-square)

---

## What it does

You know the drill — you've got 12 parts of a game on fuckingfast.co, each one requires you to click through the site, wait, click again, deal with ads, rinse and repeat. This tool skips all of that.

1. Paste your links (any format — markdown, bare URLs, whatever)
2. Pick a folder
3. Hit Start All
4. Go make coffee

It resolves the actual CDN download URLs behind the scenes and downloads everything in parallel.

## Features

- **Batch downloads** — paste 1 or 100 links, they all get queued up
- **Parallel downloads** — configurable 1-5 concurrent downloads
- **Pause / Resume** — per-file pause and resume buttons
- **Cancel** — kill any download mid-stream
- **Progress tracking** — real-time progress bars, speed, ETA per file
- **Resume interrupted downloads** — uses `.part` files + HTTP Range headers
- **Smart link parsing** — handles markdown format, bare URLs, mixed text blobs
- **Remembers settings** — saves your last download folder between runs
- **Dark UI** — Catppuccin Mocha themed, easy on the eyes at 2am
- **Cloudflare bypass** — uses cloudscraper so requests don't get blocked

## Screenshot

<!-- replace with actual screenshot -->
> *Dark themed GUI with per-file progress bars, speed indicators, and control buttons*

## Installation

### Prerequisites

- Python 3.8 or higher
- pip

### Setup

```bash
# clone the repo
git clone https://github.com/yourusername/fuckingfast-downloader.git
cd fuckingfast-downloader

# install dependencies
pip install -r requirements.txt

# or install manually
pip install customtkinter cloudscraper requests
```

## Usage

```bash
python downloader.py
```

### Step by step

1. **Paste links** into the text box at the top. Supports any format:
   ```
   https://fuckingfast.co/abc123#MyFile.part01.rar
   https://fuckingfast.co/def456#MyFile.part02.rar
   ```
   Or markdown format (just copy-paste from the source page):
   ```
   [https://fuckingfast.co/abc123#MyFile.part01.rar](https://fuckingfast.co/abc123#MyFile.part01.rar)
   ```

2. **Set download folder** — browse or type a path. It remembers your last choice.

3. **Click "Add Links"** — parses and queues the downloads (auto-deduplicates).

4. **Click "Start All"** — begins downloading with your configured concurrency.

5. **Control individual downloads:**
   - ⏸ Pause / ▶ Resume
   - ✕ Cancel
   - 🗑 Clear completed/failed items

### Concurrency

Use the dropdown in the bottom-right to set how many files download simultaneously (1-5). Default is 3. Don't go too crazy or the server might throttle you.

## How it works under the hood

1. Takes a fuckingfast.co link like `https://fuckingfast.co/vw1odhm5aiyn`
2. Extracts the file ID (`vw1odhm5aiyn`)
3. POSTs to `https://fuckingfast.co/f/vw1odhm5aiyn/go` (the same endpoint the website's download button hits)
4. Reads the `HX-Redirect` response header to get the real CDN URL (`https://dl.fuckingfast.co/dl/...`)
5. Downloads from the CDN URL with streaming, progress tracking, and resume support

Uses `cloudscraper` to handle Cloudflare's bot protection on the API endpoint.

## Project Structure

```
fuckingfast-downloader/
├── downloader.py          # the whole app - GUI, download logic, everything
├── downloader_config.json # auto-generated config (last used folder, etc.)
├── requirements.txt       # python dependencies
└── README.md              # you are here
```

## Requirements

| Package | Why |
|---|---|
| `customtkinter` | Modern dark-themed GUI framework (wraps tkinter) |
| `cloudscraper` | Bypasses Cloudflare's anti-bot protection |
| `requests` | HTTP downloads with streaming and Range header support |

## Known Limitations

- Download links from fuckingfast.co are **temporary** — they expire after some time. If a link fails, the tool will retry resolving it, but very old links might just be dead.
- Cloudflare might occasionally require a full browser challenge that cloudscraper can't solve. If that happens, try again in a minute.
- The site might rate-limit if you're hammering it with too many concurrent requests. Keep concurrency at 2-3 to be safe.

## Contributing

PRs welcome. Keep it simple. This is a single-file tool and I'd like to keep it that way unless there's a really good reason to split things up.

1. Fork it
2. Create your branch (`git checkout -b feature/cool-thing`)
3. Commit (`git commit -am 'add cool thing'`)
4. Push (`git push origin feature/cool-thing`)
5. Open a PR

## License

MIT — do whatever you want with it. See [LICENSE](LICENSE) for details.

## Disclaimer

This tool is for personal use. I'm not affiliated with fuckingfast.co. Don't use this to download stuff you don't have the right to download. Be responsible.

---

*Built because clicking through 12 download pages at 2am is not how I want to spend my time.*
