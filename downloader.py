"""
FuckingFast Downloader - a proper GUI downloader for fuckingfast.co links
Uses cloudscraper to bypass CF, grabs the real CDN links, and downloads them
with progress bars, pause/resume, the whole deal.
"""

import customtkinter as ctk
import threading
import os
import re
import time
import json
from urllib.parse import urlparse, unquote
from pathlib import Path
from tkinter import filedialog, messagebox
import cloudscraper
import requests


# ─── config and theme setup ────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# where we save download state between runs
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloader_config.json")

# download status constants
STATUS_PENDING = "Pending"
STATUS_RESOLVING = "Resolving..."
STATUS_DOWNLOADING = "Downloading"
STATUS_PAUSED = "Paused"
STATUS_COMPLETED = "Completed"
STATUS_FAILED = "Failed"
STATUS_CANCELLED = "Cancelled"

# colors for each status - makes it easy to tell what's going on at a glance
STATUS_COLORS = {
    STATUS_PENDING: "#8B8B8B",
    STATUS_RESOLVING: "#F5A623",
    STATUS_DOWNLOADING: "#4FC3F7",
    STATUS_PAUSED: "#FFB74D",
    STATUS_COMPLETED: "#66BB6A",
    STATUS_FAILED: "#EF5350",
    STATUS_CANCELLED: "#9E9E9E",
}


def parse_links(text):
    """
    Pull all fuckingfast.co links from whatever mess of text the user pastes in.
    Handles markdown links, bare URLs, duplicates, etc. 
    """
    # grab anything that looks like a fuckingfast.co URL
    urls = re.findall(r'https?://fuckingfast\.co/[a-zA-Z0-9]+(?:#[^\s\)\]]*)?', text)
    
    seen = set()
    unique = []
    for url in urls:
        # normalize - strip the markdown noise
        clean = url.strip().rstrip(')')
        base = clean.split('#')[0]
        if base not in seen:
            seen.add(base)
            unique.append(clean)
    return unique


def extract_file_id(url):
    """Get the file ID from a fuckingfast URL (the path part after the domain)"""
    parsed = urlparse(url)
    # path is like /vw1odhm5aiyn
    return parsed.path.strip('/')


def extract_filename(url):
    """
    Try to get a human-readable filename from the URL hash.
    These links usually have the filename after # like:
    https://fuckingfast.co/abc123#My_File_Name.rar
    """
    parsed = urlparse(url)
    if parsed.fragment:
        return unquote(parsed.fragment)
    return extract_file_id(url)


def format_size(bytes_val):
    """Human readable file size - nothing fancy"""
    if bytes_val <= 0:
        return "0 B"
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    i = 0
    size = float(bytes_val)
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.1f} {units[i]}"


def format_speed(bytes_per_sec):
    """Format download speed nicely"""
    if bytes_per_sec <= 0:
        return "0 B/s"
    return format_size(bytes_per_sec) + "/s"


def format_eta(seconds):
    """ETA formatting - shows hours:min:sec or just min:sec"""
    if seconds <= 0 or seconds > 86400:
        return "--:--"
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class DownloadItem:
    """Tracks everything about a single download - progress, state, thread, etc."""
    
    def __init__(self, url, dest_folder):
        self.url = url
        self.file_id = extract_file_id(url)
        self.filename = extract_filename(url)
        self.dest_folder = dest_folder
        self.filepath = os.path.join(dest_folder, self.filename)
        
        self.status = STATUS_PENDING
        self.progress = 0.0
        self.total_size = 0
        self.downloaded = 0
        self.speed = 0
        self.eta = 0
        self.error_msg = ""
        
        # download link we get from the API
        self.direct_url = None
        
        # threading stuff
        self.thread = None
        self.pause_event = threading.Event()
        self.pause_event.set()  # not paused by default
        self.cancel_flag = False
        
        # for calculating download speed
        self._speed_samples = []
        self._last_speed_time = 0
        self._last_speed_bytes = 0


class DownloadItemWidget(ctk.CTkFrame):
    """
    The UI widget for a single download - shows filename, progress bar,
    speed/eta info, and control buttons (pause/resume, cancel)
    """
    
    def __init__(self, parent, download_item, on_pause_resume, on_cancel, **kwargs):
        super().__init__(parent, **kwargs)
        self.download_item = download_item
        self.on_pause_resume = on_pause_resume
        self.on_cancel = on_cancel
        
        self.configure(
            fg_color="#1E1E2E",
            corner_radius=10,
            border_width=1,
            border_color="#313244"
        )
        
        # make the grid stretch nicely
        self.grid_columnconfigure(1, weight=1)
        
        # ── left side: status indicator dot ──
        self.status_dot = ctk.CTkLabel(
            self, text="●", font=ctk.CTkFont(size=16),
            text_color=STATUS_COLORS[STATUS_PENDING], width=25
        )
        self.status_dot.grid(row=0, column=0, rowspan=3, padx=(10, 5), pady=10)
        
        # ── center: filename + progress bar + stats ──
        # filename label - truncate if it's stupidly long
        display_name = download_item.filename
        if len(display_name) > 65:
            display_name = display_name[:62] + "..."
        
        self.name_label = ctk.CTkLabel(
            self, text=display_name,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#CDD6F4", anchor="w"
        )
        self.name_label.grid(row=0, column=1, sticky="ew", padx=5, pady=(10, 2))
        
        # progress bar
        self.progress_bar = ctk.CTkProgressBar(
            self, height=8, corner_radius=4,
            fg_color="#313244", progress_color="#89B4FA"
        )
        self.progress_bar.grid(row=1, column=1, sticky="ew", padx=5, pady=2)
        self.progress_bar.set(0)
        
        # stats line (status, size, speed, eta)
        self.stats_label = ctk.CTkLabel(
            self, text="Pending",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#6C7086", anchor="w"
        )
        self.stats_label.grid(row=2, column=1, sticky="ew", padx=5, pady=(2, 10))
        
        # ── right side: control buttons ──
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.grid(row=0, column=2, rowspan=3, padx=10, pady=10)
        
        self.pause_btn = ctk.CTkButton(
            btn_frame, text="⏸", width=36, height=36,
            font=ctk.CTkFont(size=16),
            fg_color="#313244", hover_color="#45475A",
            corner_radius=8, command=self._on_pause_click
        )
        self.pause_btn.pack(side="left", padx=2)
        
        self.cancel_btn = ctk.CTkButton(
            btn_frame, text="✕", width=36, height=36,
            font=ctk.CTkFont(size=14),
            fg_color="#313244", hover_color="#F38BA8",
            text_color="#F38BA8", corner_radius=8,
            command=self._on_cancel_click
        )
        self.cancel_btn.pack(side="left", padx=2)
    
    def _on_pause_click(self):
        self.on_pause_resume(self.download_item)
    
    def _on_cancel_click(self):
        self.on_cancel(self.download_item)
    
    def update_display(self):
        """Refresh all the UI elements to match the current download state"""
        item = self.download_item
        
        # update the status dot color
        color = STATUS_COLORS.get(item.status, "#8B8B8B")
        self.status_dot.configure(text_color=color)
        
        # progress bar
        self.progress_bar.set(item.progress)
        
        # change progress bar color based on status
        if item.status == STATUS_COMPLETED:
            self.progress_bar.configure(progress_color="#66BB6A")
        elif item.status == STATUS_FAILED:
            self.progress_bar.configure(progress_color="#EF5350")
        elif item.status == STATUS_PAUSED:
            self.progress_bar.configure(progress_color="#FFB74D")
        else:
            self.progress_bar.configure(progress_color="#89B4FA")
        
        # build the stats text
        if item.status == STATUS_DOWNLOADING:
            size_info = f"{format_size(item.downloaded)} / {format_size(item.total_size)}" if item.total_size > 0 else format_size(item.downloaded)
            speed_info = format_speed(item.speed)
            eta_info = format_eta(item.eta)
            pct = f"{item.progress * 100:.1f}%"
            stats = f"{pct}  •  {size_info}  •  {speed_info}  •  ETA: {eta_info}"
        elif item.status == STATUS_COMPLETED:
            stats = f"✓ Completed  •  {format_size(item.total_size)}"
        elif item.status == STATUS_FAILED:
            stats = f"✗ Failed: {item.error_msg}"
        elif item.status == STATUS_PAUSED:
            size_info = f"{format_size(item.downloaded)} / {format_size(item.total_size)}" if item.total_size > 0 else format_size(item.downloaded)
            stats = f"⏸ Paused  •  {format_size(item.downloaded)} downloaded"
        elif item.status == STATUS_RESOLVING:
            stats = "🔗 Getting download link..."
        else:
            stats = item.status
        
        self.stats_label.configure(text=stats, text_color=color)
        
        # update pause button icon
        if item.status == STATUS_PAUSED:
            self.pause_btn.configure(text="▶")
        else:
            self.pause_btn.configure(text="⏸")
        
        # disable buttons when download is done or cancelled
        if item.status in (STATUS_COMPLETED, STATUS_CANCELLED, STATUS_FAILED):
            self.pause_btn.configure(state="disabled", fg_color="#1E1E2E")
            self.cancel_btn.configure(state="disabled", fg_color="#1E1E2E")


class App(ctk.CTk):
    """Main application window - where the magic happens"""
    
    def __init__(self):
        super().__init__()
        
        # window setup
        self.title("⚡ FuckingFast Downloader")
        self.geometry("900x750")
        self.minsize(750, 600)
        self.configure(fg_color="#11111B")
        
        # load last used folder from config
        self.dest_folder = self._load_config().get("dest_folder", str(Path.home() / "Downloads"))
        
        # tracks all our downloads
        self.downloads = []
        self.widgets = []
        
        # cloudscraper session - reuse this so we don't have to solve CF challenges every time
        self.scraper = cloudscraper.create_scraper(
            browser={'browser': 'chrome', 'platform': 'windows', 'desktop': True}
        )
        
        # max concurrent downloads
        self.max_concurrent = 3
        self.active_downloads = 0
        self.download_lock = threading.Lock()
        
        self._build_ui()
        self._start_ui_updater()
    
    def _load_config(self):
        try:
            with open(CONFIG_FILE, 'r') as f:
                return json.load(f)
        except:
            return {}
    
    def _save_config(self):
        try:
            with open(CONFIG_FILE, 'w') as f:
                json.dump({"dest_folder": self.dest_folder}, f)
        except:
            pass  # not the end of the world if config doesn't save
    
    def _build_ui(self):
        """Lay out the entire UI"""
        
        # ── header bar ──
        header = ctk.CTkFrame(self, fg_color="#181825", corner_radius=0, height=60)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)
        
        title_label = ctk.CTkLabel(
            header, text="⚡ FuckingFast Downloader",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color="#CDD6F4"
        )
        title_label.pack(side="left", padx=20, pady=15)
        
        # download counter badge
        self.counter_label = ctk.CTkLabel(
            header, text="0 downloads",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#6C7086"
        )
        self.counter_label.pack(side="right", padx=20)
        
        # ── main content area ──
        main_frame = ctk.CTkFrame(self, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=15, pady=10)
        main_frame.grid_columnconfigure(0, weight=1)
        main_frame.grid_rowconfigure(2, weight=1)
        
        # ── links input section ──
        input_frame = ctk.CTkFrame(main_frame, fg_color="#181825", corner_radius=12)
        input_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        input_frame.grid_columnconfigure(0, weight=1)
        
        input_header = ctk.CTkFrame(input_frame, fg_color="transparent")
        input_header.grid(row=0, column=0, sticky="ew", padx=15, pady=(12, 5))
        input_header.grid_columnconfigure(0, weight=1)
        
        ctk.CTkLabel(
            input_header, text="📋 Paste Links",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color="#CDD6F4", anchor="w"
        ).grid(row=0, column=0, sticky="w")
        
        ctk.CTkLabel(
            input_header, text="Paste fuckingfast.co links (one per line, markdown format, whatever)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#6C7086", anchor="w"
        ).grid(row=1, column=0, sticky="w")
        
        self.links_textbox = ctk.CTkTextbox(
            input_frame, height=100, font=ctk.CTkFont(family="Consolas", size=12),
            fg_color="#1E1E2E", text_color="#BAC2DE",
            border_width=1, border_color="#313244", corner_radius=8
        )
        self.links_textbox.grid(row=1, column=0, sticky="ew", padx=15, pady=(0, 12))
        
        # ── destination folder + action buttons ──
        controls_frame = ctk.CTkFrame(main_frame, fg_color="#181825", corner_radius=12)
        controls_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        controls_frame.grid_columnconfigure(1, weight=1)
        
        ctk.CTkLabel(
            controls_frame, text="📂 Save to:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#CDD6F4"
        ).grid(row=0, column=0, padx=(15, 5), pady=12)
        
        self.folder_entry = ctk.CTkEntry(
            controls_frame,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color="#1E1E2E", text_color="#BAC2DE",
            border_color="#313244", corner_radius=8
        )
        self.folder_entry.grid(row=0, column=1, sticky="ew", padx=5, pady=12)
        self.folder_entry.insert(0, self.dest_folder)
        
        browse_btn = ctk.CTkButton(
            controls_frame, text="Browse", width=80,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color="#313244", hover_color="#45475A",
            corner_radius=8, command=self._browse_folder
        )
        browse_btn.grid(row=0, column=2, padx=5, pady=12)
        
        # action buttons
        btn_frame = ctk.CTkFrame(controls_frame, fg_color="transparent")
        btn_frame.grid(row=0, column=3, padx=(5, 15), pady=12)
        
        self.add_btn = ctk.CTkButton(
            btn_frame, text="➕ Add Links", width=110,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#89B4FA", hover_color="#74C7EC",
            text_color="#1E1E2E", corner_radius=8,
            command=self._add_links
        )
        self.add_btn.pack(side="left", padx=3)
        
        self.start_all_btn = ctk.CTkButton(
            btn_frame, text="▶ Start All", width=100,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#A6E3A1", hover_color="#94E2D5",
            text_color="#1E1E2E", corner_radius=8,
            command=self._start_all_downloads
        )
        self.start_all_btn.pack(side="left", padx=3)
        
        self.clear_btn = ctk.CTkButton(
            btn_frame, text="🗑 Clear", width=80,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color="#45475A", hover_color="#585B70",
            corner_radius=8, command=self._clear_completed
        )
        self.clear_btn.pack(side="left", padx=3)
        
        # ── downloads list (scrollable) ──
        list_header = ctk.CTkFrame(main_frame, fg_color="transparent")
        list_header.grid(row=2, column=0, sticky="new", pady=(5, 0))
        list_header.grid_columnconfigure(0, weight=1)
        
        ctk.CTkLabel(
            list_header, text="📥 Downloads",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color="#CDD6F4", anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=5)
        
        # overall progress
        self.overall_label = ctk.CTkLabel(
            list_header, text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#6C7086", anchor="e"
        )
        self.overall_label.grid(row=0, column=1, sticky="e", padx=5)
        
        self.scroll_frame = ctk.CTkScrollableFrame(
            main_frame, fg_color="transparent",
            scrollbar_button_color="#313244",
            scrollbar_button_hover_color="#45475A"
        )
        self.scroll_frame.grid(row=3, column=0, sticky="nsew", pady=(5, 0))
        main_frame.grid_rowconfigure(3, weight=1)
        self.scroll_frame.grid_columnconfigure(0, weight=1)
        
        # placeholder when no downloads
        self.empty_label = ctk.CTkLabel(
            self.scroll_frame,
            text="No downloads yet\nPaste some fuckingfast.co links above and hit 'Add Links'",
            font=ctk.CTkFont(family="Segoe UI", size=14),
            text_color="#45475A"
        )
        self.empty_label.grid(row=0, column=0, pady=50)
        
        # ── bottom status bar ──
        status_bar = ctk.CTkFrame(self, fg_color="#181825", corner_radius=0, height=30)
        status_bar.pack(fill="x", side="bottom")
        status_bar.pack_propagate(False)
        
        self.status_label = ctk.CTkLabel(
            status_bar, text="Ready",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#6C7086"
        )
        self.status_label.pack(side="left", padx=15)
        
        # concurrent downloads selector
        conc_frame = ctk.CTkFrame(status_bar, fg_color="transparent")
        conc_frame.pack(side="right", padx=15)
        
        ctk.CTkLabel(
            conc_frame, text="Concurrent:",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#6C7086"
        ).pack(side="left", padx=(0, 5))
        
        self.conc_var = ctk.StringVar(value="3")
        conc_menu = ctk.CTkOptionMenu(
            conc_frame, values=["1", "2", "3", "4", "5"],
            variable=self.conc_var, width=60, height=24,
            font=ctk.CTkFont(size=11),
            fg_color="#313244", button_color="#45475A",
            button_hover_color="#585B70",
            command=self._on_concurrent_change
        )
        conc_menu.pack(side="left")
    
    def _browse_folder(self):
        folder = filedialog.askdirectory(initialdir=self.dest_folder)
        if folder:
            self.dest_folder = folder
            self.folder_entry.delete(0, "end")
            self.folder_entry.insert(0, folder)
            self._save_config()
    
    def _on_concurrent_change(self, value):
        self.max_concurrent = int(value)
    
    def _add_links(self):
        """Parse the text box and add new download items"""
        text = self.links_textbox.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning("No Links", "Paste some fuckingfast.co links first!")
            return
        
        # get destination folder from the entry
        self.dest_folder = self.folder_entry.get().strip()
        if not self.dest_folder:
            messagebox.showwarning("No Folder", "Pick a destination folder!")
            return
        
        # create folder if it doesn't exist
        os.makedirs(self.dest_folder, exist_ok=True)
        self._save_config()
        
        links = parse_links(text)
        if not links:
            messagebox.showwarning("No Valid Links", "Couldn't find any fuckingfast.co links in there!")
            return
        
        # hide the empty placeholder
        self.empty_label.grid_forget()
        
        # check for duplicates against existing downloads
        existing_ids = {d.file_id for d in self.downloads}
        added = 0
        
        for url in links:
            fid = extract_file_id(url)
            if fid in existing_ids:
                continue  # skip duplicates
            
            item = DownloadItem(url, self.dest_folder)
            self.downloads.append(item)
            existing_ids.add(fid)
            
            widget = DownloadItemWidget(
                self.scroll_frame, item,
                on_pause_resume=self._toggle_pause,
                on_cancel=self._cancel_download
            )
            widget.grid(row=len(self.widgets), column=0, sticky="ew", pady=3, padx=2)
            self.widgets.append(widget)
            added += 1
        
        # clear the text box after adding
        self.links_textbox.delete("1.0", "end")
        
        self.status_label.configure(text=f"Added {added} download(s)")
        self._update_counter()
    
    def _start_all_downloads(self):
        """Kick off downloading for all pending items"""
        pending = [d for d in self.downloads if d.status == STATUS_PENDING]
        if not pending:
            self.status_label.configure(text="No pending downloads to start")
            return
        
        self.status_label.configure(text=f"Starting {len(pending)} download(s)...")
        
        # spin up a manager thread that queues downloads respecting concurrency limits
        manager_thread = threading.Thread(target=self._download_manager, daemon=True)
        manager_thread.start()
    
    def _download_manager(self):
        """
        Manages the download queue - starts new downloads when slots open up.
        Runs in its own thread so it doesn't block the UI.
        """
        while True:
            # find pending downloads that haven't started
            pending = [d for d in self.downloads 
                      if d.status == STATUS_PENDING and d.thread is None]
            
            if not pending:
                break
            
            with self.download_lock:
                current_active = sum(1 for d in self.downloads 
                                    if d.status in (STATUS_DOWNLOADING, STATUS_RESOLVING))
            
            if current_active < self.max_concurrent:
                item = pending[0]
                item.thread = threading.Thread(target=self._download_worker, args=(item,), daemon=True)
                item.thread.start()
            
            time.sleep(0.5)
    
    def _download_worker(self, item):
        """
        The actual download logic for a single file:
        1. POST to get the real download URL
        2. Stream-download the file with progress tracking
        3. Handle pause/resume and cancellation
        """
        try:
            # step 1: resolve the direct download link
            item.status = STATUS_RESOLVING
            
            api_url = f"https://fuckingfast.co/f/{item.file_id}/go"
            
            # retry up to 3 times if the API is being flaky
            direct_url = None
            for attempt in range(3):
                try:
                    resp = self.scraper.post(
                        api_url,
                        headers={
                            "HX-Request": "true",
                            "HX-Current-URL": item.url,
                            "Referer": item.url,
                            "Origin": "https://fuckingfast.co",
                        },
                        allow_redirects=False,
                        timeout=30
                    )
                    
                    # the good stuff is in the HX-Redirect header
                    direct_url = resp.headers.get("HX-Redirect")
                    if direct_url:
                        break
                    
                    # sometimes they return a Location header instead
                    direct_url = resp.headers.get("Location")
                    if direct_url:
                        break
                    
                    # check if there's a URL in the body
                    if resp.text and resp.text.startswith("http"):
                        direct_url = resp.text.strip()
                        break
                    
                except Exception as e:
                    if attempt == 2:
                        raise
                    time.sleep(2)
            
            if not direct_url:
                item.status = STATUS_FAILED
                item.error_msg = "Couldn't get download link from API"
                return
            
            item.direct_url = direct_url
            
            # check if we already partially downloaded this file (for resume)
            downloaded_bytes = 0
            temp_filepath = item.filepath + ".part"
            
            if os.path.exists(temp_filepath):
                downloaded_bytes = os.path.getsize(temp_filepath)
            
            # step 2: start the actual download
            item.status = STATUS_DOWNLOADING
            
            dl_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            
            # resume support
            if downloaded_bytes > 0:
                dl_headers["Range"] = f"bytes={downloaded_bytes}-"
            
            resp = requests.get(direct_url, headers=dl_headers, stream=True, timeout=60)
            
            # get total file size
            if resp.status_code == 206:
                # partial content - we're resuming
                content_range = resp.headers.get("Content-Range", "")
                if "/" in content_range:
                    item.total_size = int(content_range.split("/")[-1])
                item.downloaded = downloaded_bytes
            elif resp.status_code == 200:
                # fresh start
                content_length = resp.headers.get("Content-Length")
                if content_length:
                    item.total_size = int(content_length)
                downloaded_bytes = 0
                item.downloaded = 0
            else:
                item.status = STATUS_FAILED
                item.error_msg = f"HTTP {resp.status_code}"
                return
            
            # write to a .part file so we don't end up with half-broken files
            mode = "ab" if downloaded_bytes > 0 and resp.status_code == 206 else "wb"
            
            chunk_size = 1024 * 64  # 64KB chunks
            speed_window = []  # for calculating rolling average speed
            
            with open(temp_filepath, mode) as f:
                for chunk in resp.iter_content(chunk_size=chunk_size):
                    # check if user cancelled
                    if item.cancel_flag:
                        item.status = STATUS_CANCELLED
                        return
                    
                    # pause support - block here until unpaused
                    item.pause_event.wait()
                    
                    if chunk:
                        f.write(chunk)
                        item.downloaded += len(chunk)
                        
                        # calculate progress
                        if item.total_size > 0:
                            item.progress = item.downloaded / item.total_size
                        
                        # speed calculation (rolling average over last 2 seconds)
                        now = time.time()
                        speed_window.append((now, len(chunk)))
                        
                        # trim old samples
                        cutoff = now - 2.0
                        speed_window = [(t, s) for t, s in speed_window if t > cutoff]
                        
                        if len(speed_window) > 1:
                            time_span = speed_window[-1][0] - speed_window[0][0]
                            if time_span > 0:
                                total_bytes = sum(s for _, s in speed_window)
                                item.speed = total_bytes / time_span
                                
                                # ETA
                                remaining = item.total_size - item.downloaded
                                if item.speed > 0:
                                    item.eta = remaining / item.speed
            
            # download complete! rename .part to final filename
            if item.downloaded > 0:
                # if final file already exists, remove it first
                if os.path.exists(item.filepath):
                    os.remove(item.filepath)
                os.rename(temp_filepath, item.filepath)
                
                item.progress = 1.0
                item.status = STATUS_COMPLETED
                item.speed = 0
                item.eta = 0
            else:
                item.status = STATUS_FAILED
                item.error_msg = "No data received"
        
        except Exception as e:
            item.status = STATUS_FAILED
            item.error_msg = str(e)[:100]
        
        finally:
            # try to start next queued download
            self._try_start_next()
    
    def _try_start_next(self):
        """Start the next pending download if we have capacity"""
        with self.download_lock:
            active = sum(1 for d in self.downloads 
                        if d.status in (STATUS_DOWNLOADING, STATUS_RESOLVING))
        
        if active < self.max_concurrent:
            pending = [d for d in self.downloads 
                      if d.status == STATUS_PENDING and d.thread is None]
            if pending:
                item = pending[0]
                item.thread = threading.Thread(target=self._download_worker, args=(item,), daemon=True)
                item.thread.start()
    
    def _toggle_pause(self, item):
        """Pause or resume a download"""
        if item.status == STATUS_DOWNLOADING:
            item.status = STATUS_PAUSED
            item.pause_event.clear()  # block the download thread
            item.speed = 0
        elif item.status == STATUS_PAUSED:
            item.status = STATUS_DOWNLOADING
            item.pause_event.set()  # unblock the download thread
    
    def _cancel_download(self, item):
        """Cancel a download"""
        if item.status in (STATUS_PENDING, STATUS_RESOLVING, STATUS_DOWNLOADING, STATUS_PAUSED):
            item.cancel_flag = True
            item.pause_event.set()  # unblock if paused so thread can exit
            item.status = STATUS_CANCELLED
            
            # clean up the .part file
            temp_path = item.filepath + ".part"
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except:
                pass
    
    def _clear_completed(self):
        """Remove completed/failed/cancelled items from the list"""
        to_remove = []
        for i, (dl, widget) in enumerate(zip(self.downloads, self.widgets)):
            if dl.status in (STATUS_COMPLETED, STATUS_FAILED, STATUS_CANCELLED):
                to_remove.append(i)
                widget.destroy()
        
        # remove in reverse so indices don't shift
        for i in reversed(to_remove):
            self.downloads.pop(i)
            self.widgets.pop(i)
        
        # re-layout remaining widgets
        for i, widget in enumerate(self.widgets):
            widget.grid(row=i, column=0, sticky="ew", pady=3, padx=2)
        
        # show empty label if nothing left
        if not self.downloads:
            self.empty_label.grid(row=0, column=0, pady=50)
        
        self._update_counter()
    
    def _update_counter(self):
        """Update the download counter in the header"""
        total = len(self.downloads)
        completed = sum(1 for d in self.downloads if d.status == STATUS_COMPLETED)
        active = sum(1 for d in self.downloads if d.status in (STATUS_DOWNLOADING, STATUS_RESOLVING))
        
        parts = []
        if active > 0:
            parts.append(f"{active} active")
        if completed > 0:
            parts.append(f"{completed} done")
        parts.append(f"{total} total")
        
        self.counter_label.configure(text=" • ".join(parts))
        
        # overall progress
        if total > 0:
            overall_pct = (completed / total) * 100
            self.overall_label.configure(text=f"Overall: {overall_pct:.0f}%")
    
    def _start_ui_updater(self):
        """Periodically refresh all download widgets - runs on the main thread"""
        for widget in self.widgets:
            try:
                widget.update_display()
            except:
                pass  # widget might be destroyed
        
        self._update_counter()
        
        # update status bar with active download count
        active = sum(1 for d in self.downloads if d.status in (STATUS_DOWNLOADING, STATUS_RESOLVING))
        if active > 0:
            total_speed = sum(d.speed for d in self.downloads if d.status == STATUS_DOWNLOADING)
            self.status_label.configure(
                text=f"Downloading {active} file(s)  •  {format_speed(total_speed)}"
            )
        
        # schedule next update (200ms for smooth progress bars)
        self.after(200, self._start_ui_updater)


if __name__ == "__main__":
    app = App()
    app.mainloop()
