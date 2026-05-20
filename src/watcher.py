"""
Akshay Kosh folder watcher — auto-ingests new files dropped into raw/.

Run with:
    make watch
    python -m src.watcher

Watches RAW_DIR for new or modified .md / .txt files and runs the compiler
ingest workflow automatically. Already-processed files (detected by SHA-256
hash) are skipped, so it is safe to leave the watcher running indefinitely.

Press Ctrl+C to stop.
"""

import sys
from pathlib import Path

from rich.console import Console

from .utils import Settings

console = Console()


def _ingest(filepath: str) -> None:
    """Run ingest on a single file and print a summary."""
    from .compiler import ingest  # local import to avoid circular at module load

    console.print(f"\n[bold cyan]→ Detected:[/] {filepath}")
    try:
        result = ingest(filepath)
        if result.get("skipped"):
            console.print("[dim]  Already ingested — skipped.[/dim]")
        else:
            created = result.get("pages_created", [])
            updated = result.get("pages_updated", [])
            console.print(f"[green]  ✓ {len(created)} page(s) created, {len(updated)} updated.[/green]")
    except Exception as e:
        console.print(f"[red]  ✗ Ingest failed: {e}[/red]")


def watch() -> None:
    settings = Settings()
    raw_dir = Path(settings.raw_dir)

    if not raw_dir.exists():
        console.print(f"[red]raw/ directory not found: {raw_dir}[/red]")
        sys.exit(1)

    try:
        from watchfiles import watch as watchfiles_watch, Change
    except ImportError:
        console.print("[red]watchfiles is not installed. Run: pip install watchfiles[/red]")
        sys.exit(1)

    SUPPORTED = {".md", ".txt"}

    console.print(f"[bold]Watching [cyan]{raw_dir}[/cyan] for new files…[/bold]")
    console.print("[dim]Drop .md or .txt files into raw/ to auto-ingest. Ctrl+C to stop.[/dim]\n")

    try:
        for changes in watchfiles_watch(str(raw_dir)):
            for change_type, path in changes:
                # Only process new/modified files with supported extensions
                if change_type in (Change.added, Change.modified):
                    if Path(path).suffix.lower() in SUPPORTED:
                        _ingest(path)
    except KeyboardInterrupt:
        console.print("\n[dim]Watcher stopped.[/dim]")


if __name__ == "__main__":
    watch()
