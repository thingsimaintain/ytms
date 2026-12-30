import os
import sys
import shutil
import subprocess
import threading
from collections import deque
from rich.console import Console
from rich.layout import Layout
from rich.panel import Panel
from rich.text import Text
from rich import box


class UIManager:
    def __init__(self):
        self.console = Console()
        self._lock = threading.RLock()
        self.log_entries = deque(maxlen=16)
        self.all_logs = []
        self.active = {}
        self.completed_count = 0
        self.layout = Layout()
        self.layout.split_row(
            Layout(name="left", ratio=1),
            Layout(name="right", ratio=1)
        )
        self.refresh_layout()

    def start_item(self, item_id, title, artist, item_type):
        with self._lock:
            self.active[item_id] = {
                "title": title,
                "artist": artist,
                "type": item_type,
                "track": None,
                "index": None,
                "total": None,
            }
            self.refresh_layout()

    def update_track(self, item_id, track, index=None, total=None):
        with self._lock:
            item = self.active.get(item_id)
            if not item:
                return
            item["track"] = track
            item["index"] = index
            item["total"] = total
            self.refresh_layout()

    def finish_item(self, item_id):
        with self._lock:
            self.active.pop(item_id, None)
            self.completed_count += 1
            self.refresh_layout()

    def add_log(self, msg, style=""):
        clean_msg = msg.replace('[download]', '').strip()
        if not clean_msg:
            return
        with self._lock:
            self.log_entries.append((clean_msg, style))
            self.all_logs.append(clean_msg)
            self.refresh_layout()

    def get_logs_text(self):
        with self._lock:
            return "\n".join(self.all_logs)

    def save_logs(self, path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.get_logs_text())
            return True
        except Exception:
            return False

    def copy_logs(self):
        text = self.get_logs_text()
        if not text:
            return False

        commands = []
        if os.name == 'nt':
            commands.append(['clip'])
        elif sys.platform == 'darwin':
            commands.append(['pbcopy'])
        else:
            if shutil.which('wl-copy'):
                commands.append(['wl-copy'])
            if shutil.which('xclip'):
                commands.append(['xclip', '-selection', 'clipboard'])
            if shutil.which('xsel'):
                commands.append(['xsel', '--clipboard', '--input'])

        for cmd in commands:
            try:
                subprocess.run(
                    cmd,
                    input=text,
                    text=True,
                    check=True,
                    timeout=5,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                continue
        return False

    def refresh_layout(self):
        with self._lock:
            left_text = Text()

            if self.active:
                left_text.append(
                    f"Active Downloads ({len(self.active)}):\n",
                    style="bold underline green"
                )
                for i, item in enumerate(self.active.values(), 1):
                    left_text.append(f"\n[{i}] {item['title']}\n", style="bold white")
                    left_text.append("Artist: ", style="bold green")
                    left_text.append(f"{item['artist']}\n", style="white")
                    left_text.append("Type: ", style="bold green")
                    left_text.append(f"{str(item['type']).upper()}\n", style="yellow")

                    track = item.get("track")
                    if track:
                        left_text.append("Track: ", style="bold green")
                        index = item.get("index")
                        total = item.get("total")
                        if index and total:
                            left_text.append(f"{index}/{total} - {track}\n", style="cyan")
                        else:
                            left_text.append(f"{track}\n", style="cyan")
            else:
                left_text.append("\nNo active downloads.\n", style="dim")

            if self.completed_count:
                left_text.append(f"\nCompleted: {self.completed_count}\n", style="green")

            left_panel = Panel(
                left_text,
                title="[bold green]Download Progress[/]",
                border_style="green",
                box=box.ROUNDED
            )

            right_text = Text()
            for i, (msg, style) in enumerate(list(self.log_entries)):
                if i:
                    right_text.append("\n")
                right_text.append(msg, style=style)
            right_panel = Panel(
                right_text,
                title="[bold blue]Process Logs[/]",
                border_style="blue",
                box=box.ROUNDED
            )

            self.layout["left"].update(left_panel)
            self.layout["right"].update(right_panel)

        return self.layout


class RichLogger:
    def __init__(self, ui_manager):
        self.ui_manager = ui_manager

    def debug(self, msg):
        # Filter out verbose debugs, keep relevant download info
        if not msg.startswith('[debug] '):
            self.ui_manager.add_log(msg, style="dim")

    def info(self, msg):
        self.ui_manager.add_log(msg, style="blue")

    def warning(self, msg):
        self.ui_manager.add_log(msg, style="yellow")

    def error(self, msg):
        self.ui_manager.add_log(msg, style="red bold")
