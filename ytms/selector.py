import os
import sys
import shutil
from rich.console import Console
from rich.live import Live
from rich.text import Text


class _KeyReader:
    def __init__(self):
        self._fd = None
        self._old_settings = None

    def __enter__(self):
        if os.name != 'nt':
            try:
                import termios
                import tty
                self._fd = sys.stdin.fileno()
                self._old_settings = termios.tcgetattr(self._fd)
                tty.setcbreak(self._fd)
            except Exception:
                self._fd = None
                self._old_settings = None
        return self

    def __exit__(self, exc_type, exc, tb):
        if os.name != 'nt' and self._fd is not None and self._old_settings is not None:
            try:
                import termios
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old_settings)
            except Exception:
                pass

    def read(self):
        if os.name == 'nt':
            return self._read_windows()
        return self._read_unix()

    def _read_unix(self):
        import select

        fd = self._fd if self._fd is not None else sys.stdin.fileno()
        try:
            ch = os.read(fd, 1)
        except Exception:
            return None
        if not ch:
            return None

        if ch == b'\x03':
            raise KeyboardInterrupt
        if ch == b'\x1b':
            seq = b''
            while select.select([fd], [], [], 0.03)[0] and len(seq) < 8:
                try:
                    b = os.read(fd, 1)
                except OSError:
                    break
                if not b:
                    break
                seq += b
                if seq in (b'[A', b'[B', b'[C', b'[D', b'[H', b'[F', b'OA', b'OB', b'OC', b'OD', b'OH', b'OF', b'[5~', b'[6~', b'[1~', b'[4~'):
                    break
            mapping = {
                b'[A': 'up', b'OA': 'up',
                b'[B': 'down', b'OB': 'down',
                b'[C': 'right', b'OC': 'right',
                b'[D': 'left', b'OD': 'left',
                b'[5~': 'pgup', b'[6~': 'pgdn',
                b'[H': 'home', b'OH': 'home', b'[1~': 'home',
                b'[F': 'end', b'OF': 'end', b'[4~': 'end',
            }
            return mapping.get(seq, 'esc')

        if ch in (b'\r', b'\n'):
            return 'enter'
        if ch == b' ':
            return 'space'
        if ch in (b'\x7f', b'\x08'):
            return 'backspace'
        try:
            return ch.decode('utf-8', errors='ignore').lower()
        except Exception:
            return None

    def _read_windows(self):
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ('\x00', '\xe0'):
            code = msvcrt.getwch()
            return {
                'H': 'up', 'P': 'down',
                'I': 'pgup', 'Q': 'pgdn',
                'G': 'home', 'O': 'end',
                'K': 'left', 'M': 'right',
            }.get(code, None)
        if ch == '\x03':
            raise KeyboardInterrupt
        if ch in ('\r', '\n'):
            return 'enter'
        if ch == ' ':
            return 'space'
        if ch in ('\x08', '\x7f'):
            return 'backspace'
        return ch.lower()


def _build_feeds(results):
    groups = [
        ('Albums', []),
        ('Songs', []),
        ('Other', []),
    ]
    for idx, res in enumerate(results):
        kind = res.get('resultType')
        if kind == 'album':
            groups[0][1].append((idx, res))
        elif kind in ('song', 'video'):
            groups[1][1].append((idx, res))
        else:
            groups[2][1].append((idx, res))
    return [(name, items) for name, items in groups if items]


def _result_line(res):
    title = res.get('title', res.get('artist', 'Unknown'))
    artist = ''
    if res.get('artists'):
        artist = res['artists'][0].get('name', '')
    elif res.get('artist'):
        artist = res['artist']
    line = title
    if artist:
        line += f" - {artist}"
    return line


def _render_selector(feeds, active_feed, cursors, selected, offsets, query, viewport, width, total_results):
    total = total_results
    text = Text()
    text.append(f"Search results for '{query}'", style="bold cyan")
    text.append(f"  ({total} results)\n", style="dim")
    text.append("←/→ switch feed  •  ↑/↓ move  •  Space toggle  •  A select feed  •  Enter add to queue  •  B back\n", style="dim")

    tab_text = Text()
    for i, (name, items) in enumerate(feeds):
        label = f"[ {name} ({len(items)}) ]"
        if i == active_feed:
            tab_text.append(label + " ", style="bold black on bright_cyan")
        else:
            tab_text.append(label + " ", style="cyan")
    text.append_text(tab_text)
    text.append("\n" + "─" * max(10, min(width, 100)) + "\n", style="dim")

    name, items = feeds[active_feed]
    cursor = cursors[active_feed]
    offset = offsets[active_feed]
    end = min(offset + viewport, len(items))
    if offset > 0:
        text.append("  ↑ more above\n", style="dim")

    for local_idx in range(offset, end):
        orig_idx, res = items[local_idx]
        kind = str(res.get('resultType', '')).upper()
        mark = '[x]' if orig_idx in selected else '[ ]'
        pointer = '>' if local_idx == cursor else ' '
        line = f"{pointer} {mark} [{kind}] {_result_line(res)}"
        if local_idx == cursor:
            text.append(line + "\n", style="bold black on bright_cyan")
        else:
            style = "green" if orig_idx in selected else "white"
            text.append(line + "\n", style=style)

    if end < len(items):
        text.append("  ↓ more below\n", style="dim")

    text.append("─" * max(10, min(width, 100)) + "\n", style="dim")
    feed_selected = sum(1 for orig_idx, _ in items if orig_idx in selected)
    text.append(f"Feed: {name} ({cursor + 1}/{len(items)})  •  Selected: {len(selected)} / {total}", style="bold green")
    if feed_selected:
        text.append(f"  ({feed_selected} in feed)", style="green")
    return text


def _fallback_select(results, query):
    feeds = _build_feeds(results)
    print(f"\nResults for '{query}':")
    for name, items in feeds:
        print(f"\n[{name}]")
        for orig_idx, res in items:
            kind = res.get('resultType', '').upper()
            print(f"{orig_idx + 1}. [{kind}] {_result_line(res)}")

    choice = input("\nEnter number(s) separated by spaces (b to go back): ").strip().lower()
    if choice in ('', 'b'):
        return []
    selected = []
    seen = set()
    for token in choice.replace(',', ' ').split():
        try:
            idx = int(token) - 1
        except ValueError:
            continue
        if 0 <= idx < len(results) and idx not in seen:
            seen.add(idx)
            selected.append(results[idx])
    return selected


def select_results(results, query, console=None):
    """Interactively multi-select search results, with feeds per result type."""
    if not results:
        return []

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _fallback_select(results, query)

    feeds = _build_feeds(results)
    if not feeds:
        return []

    console = console or Console()
    active_feed = 0
    cursors = [0] * len(feeds)
    selected = set()
    offsets = [0] * len(feeds)

    with Live(console=console, screen=True, auto_refresh=False) as live:
        with _KeyReader() as reader:
            while True:
                term_size = shutil.get_terminal_size((100, 24))
                viewport = max(5, term_size.lines - 8)

                name, items = feeds[active_feed]
                cursor = cursors[active_feed]
                if cursor < offsets[active_feed]:
                    offsets[active_feed] = cursor
                elif cursor >= offsets[active_feed] + viewport:
                    offsets[active_feed] = cursor - viewport + 1
                offsets[active_feed] = max(0, min(offsets[active_feed], max(0, len(items) - viewport)))

                renderable = _render_selector(
                    feeds, active_feed, cursors, selected, offsets,
                    query, viewport, console.width or term_size.columns,
                    len(results),
                )
                live.update(renderable, refresh=True)

                key = reader.read()
                if key is None or key == 'esc' or key in ('b', 'q'):
                    return []
                if key == 'left':
                    active_feed = (active_feed - 1) % len(feeds)
                elif key == 'right':
                    active_feed = (active_feed + 1) % len(feeds)
                elif key == 'up':
                    cursors[active_feed] = max(0, cursors[active_feed] - 1)
                elif key == 'down':
                    cursors[active_feed] = min(len(items) - 1, cursors[active_feed] + 1)
                elif key == 'pgup':
                    cursors[active_feed] = max(0, cursors[active_feed] - viewport)
                elif key == 'pgdn':
                    cursors[active_feed] = min(len(items) - 1, cursors[active_feed] + viewport)
                elif key == 'home':
                    cursors[active_feed] = 0
                elif key == 'end':
                    cursors[active_feed] = len(items) - 1
                elif key == 'space':
                    orig_idx = items[cursors[active_feed]][0]
                    if orig_idx in selected:
                        selected.remove(orig_idx)
                    else:
                        selected.add(orig_idx)
                elif key == 'a':
                    feed_indices = {orig_idx for orig_idx, _ in items}
                    if feed_indices and feed_indices.issubset(selected):
                        selected.difference_update(feed_indices)
                    else:
                        selected.update(feed_indices)
                elif key == 'enter':
                    if selected:
                        return [results[i] for i in sorted(selected)]
                    orig_idx = items[cursors[active_feed]][0]
                    return [results[orig_idx]]
