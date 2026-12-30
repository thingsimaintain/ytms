import sys
import time
import os
import argparse
from concurrent.futures import ThreadPoolExecutor
from rich.console import Console
from rich.live import Live
from .core import MusicDownloader
from .ui import UIManager, RichLogger
from .selector import select_results

console = Console()
downloader = MusicDownloader()


def maybe_self_update():
    if os.environ.get("YTMS_SKIP_UPDATE_CHECK"):
        return
    try:
        from .selfupdate import update_ytdlp
        if update_ytdlp(log=lambda msg: print(msg, flush=True)) and os.environ.get("YTMS_RESTARTED") != "1":
            print("Restarting to load the updated yt-dlp...", flush=True)
            os.environ["YTMS_RESTARTED"] = "1"
            os.execv(sys.executable, [sys.executable] + sys.argv)
    except Exception:
        pass


def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')


current_download_path = None


def get_parallel_workers():
    try:
        workers = int(os.environ.get("YTMS_PARALLEL", "3"))
        return max(1, workers)
    except ValueError:
        return 3


def process_queue(queue, parallel=None):
    """Download all queued items, showing live progress in the Rich UI."""
    clear_screen()

    ui_manager = UIManager()
    max_workers = parallel or get_parallel_workers()
    max_workers = max(1, min(max_workers, len(queue)))

    with Live(ui_manager.layout, refresh_per_second=4, screen=True):
        ui_logger = RichLogger(ui_manager)

        def work(index, data):
            item_id = f"{index}-{id(data)}"
            item_type = data.get('resultType', 'song')
            title = data.get('title', data.get('artist', 'Unknown'))

            main_artist = "Unknown Artist"
            if 'artists' in data and data['artists']:
                main_artist = data['artists'][0]['name']
            elif 'artist' in data:
                main_artist = data['artist']

            ui_manager.start_item(item_id, title, main_artist, item_type)

            def progress_cb(info):
                ui_manager.update_track(
                    item_id,
                    info.get('title'),
                    info.get('index'),
                    info.get('total'),
                )

            try:
                downloader.download_item(
                    data,
                    download_path=current_download_path,
                    logger=ui_logger,
                    progress_callback=progress_cb,
                )
            except Exception:
                pass
            finally:
                ui_manager.finish_item(item_id)

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(work, i, data) for i, data in enumerate(queue)]
            for future in futures:
                future.result()

        ui_manager.add_log("All downloads finished.", style="green")
        time.sleep(1.5)

    logs_text = ui_manager.get_logs_text()
    if logs_text:
        base_dir = current_download_path or os.getcwd()
        try:
            os.makedirs(base_dir, exist_ok=True)
            log_path = os.path.join(
                base_dir,
                f"ytms-download-{time.strftime('%Y%m%d-%H%M%S')}.log",
            )
            saved = ui_manager.save_logs(log_path)
        except Exception:
            saved = False
            log_path = None

        copied = ui_manager.copy_logs()
        if copied:
            print("Logs copied to clipboard.")
        if saved:
            print(f"Logs saved to: {log_path}")
        elif not copied:
            print("Could not copy logs to clipboard.")


def search_flow(downloader, query, source='youtube'):
    """Run a search and return the results selected by the user."""
    if source == 'soundcloud':
        print("Searching SoundCloud...")
        try:
            valid_results = downloader.search_soundcloud(query)
        except Exception as e:
            print(f"Error connecting: {e}")
            time.sleep(2)
            return []
    else:
        print("Searching...")
        try:
            results = downloader.search(query)
        except Exception as e:
            print(f"Error connecting: {e}")
            time.sleep(2)
            return []
        valid_results = [r for r in results if r['resultType'] in ['song', 'album']]

    if not valid_results:
        print("No results found.")
        time.sleep(1)
        return []

    return select_results(valid_results, query, console=console)


def search_and_queue():
    global current_download_path
    queue = []

    while True:
        clear_screen()
        console.print(r"""[bold cyan]
       _                  
   _   _| |_ _ __ ___  ___ 
  | | | | __| '_ ` _ \/ __|
  | |_| | |_| | | | | \__ \
   \__, |\__|_| |_| |_|___/
   |___/                   
                                    [/]""")
        if current_download_path:
            console.print(f"Download Path: [bold yellow]{current_download_path}[/]")
        else:
            console.print(f"Download Path: [bold yellow]Current Directory[/]")

        console.print(f"Current Queue: [bold green]{len(queue)} items[/]")
        for i, item in enumerate(queue):
            console.print(f"  {i+1}. {item.get('title')} ({item['resultType']})")

        print("\nOptions:")
        print("1. Search")
        print("2. Paste Link")
        print("3. Start Download")
        print("4. Set Download Path")
        print("5. Quit")

        main_choice = input("\nSelect: ").strip().lower()

        if main_choice in ('5', 'q'):
            sys.exit()

        if main_choice == '4':
            path = input("\nEnter new download path: ").strip()
            if path:
                if os.path.exists(path):
                    current_download_path = path
                    print("Path updated.")
                else:
                    print("Path does not exist. Creating it...")
                    try:
                        os.makedirs(path, exist_ok=True)
                        current_download_path = path
                        print("Path created and updated.")
                    except Exception as e:
                        print(f"Error creating path: {e}")
            time.sleep(1)
            continue

        if main_choice == '3':
            if not queue:
                print("Queue is empty!")
                time.sleep(1)
                continue
            process_queue(queue)
            queue = []
            input("\nBatch finished. Press Enter to continue...")
            continue

        if main_choice == '2':
            url = input("\nPaste album or track URL (YouTube Music / SoundCloud / Bandcamp): ").strip()
            if not url:
                continue

            print("Resolving link...")
            try:
                result = downloader.resolve_url(url)
                if result:
                    queue.append(result)
                    print(f"Added '{result.get('title')}' to queue.")
                else:
                    print("Unrecognized link.")
            except Exception as e:
                print(f"Error: {e}")
            time.sleep(2)
            continue

        if main_choice == '1':
            query = input("\nSearch (prefix 'sc:' for SoundCloud): ").strip()
            if not query:
                continue

            source = 'youtube'
            if query.lower().startswith('sc:'):
                source = 'soundcloud'
                query = query[3:].strip()
                if not query:
                    continue

            selected_results = search_flow(downloader, query, source=source)
            if selected_results:
                queue.extend(selected_results)
                count = len(selected_results)
                if count == 1:
                    print(f"Added '{selected_results[0].get('title')}' to queue.")
                else:
                    print(f"Added {count} items to queue.")
                time.sleep(1)


def main():
    global current_download_path
    maybe_self_update()
    parser = argparse.ArgumentParser(description="Music Downloader")
    parser.add_argument("query", nargs="?", help="Search query")
    parser.add_argument("--interactive", "-i", action="store_true", help="Run in interactive mode")
    parser.add_argument("--output", "-o", help="Output directory")
    parser.add_argument("--parallel", type=int, default=None, help="Number of concurrent downloads")
    args = parser.parse_args()

    if args.output:
        current_download_path = args.output
        if not os.path.exists(current_download_path):
            try:
                os.makedirs(current_download_path, exist_ok=True)
            except Exception as e:
                print(f"Error creating output directory: {e}")
                return

    if args.interactive or not args.query:
        try:
            search_and_queue()
        except KeyboardInterrupt:
            print("\nExiting...")
            sys.exit()
    else:
        print(f"Searching for '{args.query}'...")
        try:
            results = downloader.search(args.query, filter='albums')

            if not results:
                results = downloader.search(args.query)
                results = [r for r in results if r['resultType'] in ['song', 'album']]

            if not results:
                print("No results found.")
                return

            selected = results[0]
            print(f"Found: {selected.get('title')} ({selected['resultType']})")

            process_queue([selected], parallel=args.parallel)

        except Exception as e:
            print(f"Error: {e}")


if __name__ == "__main__":
    main()
