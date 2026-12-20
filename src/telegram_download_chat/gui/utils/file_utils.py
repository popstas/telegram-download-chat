"""File utility functions for the Telegram Download Chat GUI."""

import os
from pathlib import Path
from typing import Iterable, List, Tuple, Union

# What a download writes beside its messages: the JSON/TXT pair and the
# optional HTML/PDF exports.
OUTPUT_SUFFIXES = (".json", ".txt", ".html", ".pdf")


def output_files(directory: Union[str, Path]) -> List[str]:
    """List the export files below ``directory``, newest first.

    Downloaded media lives in ``attachments/`` folders and can have the same
    extensions (PDF documents, .json files), so those are skipped.

    Args:
        directory: Folder to search, usually the downloads folder

    Returns:
        Absolute paths of the files, most recently modified first
    """
    paths = []
    for root, dirs, names in os.walk(directory):
        dirs[:] = [name for name in dirs if name.lower() != "attachments"]
        paths.extend(
            os.path.join(root, name)
            for name in names
            if name.lower().endswith(OUTPUT_SUFFIXES)
        )
    return _newest_first(paths)


def download_files(output: Union[str, Path]) -> List[str]:
    """List the export files a download to ``output`` writes, newest first.

    A folder is searched with :func:`output_files`. Anything else is the
    form's "Output file": the CLI writes ``<stem>.json`` beside it (adding
    ``.json`` to a bare name) plus ``<stem>.txt/.html/.pdf`` and, with
    ``--split``, ``<stem>_<date>.*``. Only those siblings are listed, so an
    output file in the home folder does not make the whole home folder
    searched.

    Args:
        output: The download's output folder or file

    Returns:
        Absolute paths of the files, most recently modified first
    """
    path = Path(output)
    if path.is_dir():
        return output_files(path)
    stem = path.stem.lower()
    try:
        names = os.listdir(path.parent)
    except OSError:
        return []
    return _newest_first(
        str(path.parent / name)
        for name in names
        if name.lower().startswith((stem + ".", stem + "_"))
        and name.lower().endswith(OUTPUT_SUFFIXES)
        and (path.parent / name).is_file()
    )


def _newest_first(paths: Iterable[str]) -> List[str]:
    """Absolute ``paths``, most recently modified first; vanished ones dropped."""
    found: List[Tuple[float, str]] = []
    for path in paths:
        path = os.path.abspath(path)
        try:
            found.append((os.path.getmtime(path), path))
        except OSError:
            continue  # Vanished between listing and stat
    found.sort(key=lambda item: item[0], reverse=True)
    return [path for _, path in found]


def ensure_dir_exists(directory: Union[str, Path]) -> Path:
    """Ensure that a directory exists, creating it if necessary.

    Args:
        directory: Path to the directory

    Returns:
        Path: The path to the directory
    """
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    return path


def format_file_size(size_bytes: int) -> str:
    """Format a size in bytes to a human-readable string.

    Args:
        size_bytes: Size in bytes

    Returns:
        str: Human-readable file size (e.g., "1.2 MB")
    """
    if not isinstance(size_bytes, (int, float)) or size_bytes < 0:
        return "0 B"

    size = float(size_bytes)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


def get_file_size(file_path: Union[str, Path]) -> str:
    """Get a human-readable file size for a file path.

    Args:
        file_path: Path to the file

    Returns:
        str: Human-readable file size (e.g., "1.2 MB")
    """
    path = Path(file_path)
    if not path.is_file():
        return "0 B"

    return format_file_size(path.stat().st_size)


def get_file_preview(file_path: Union[str, Path], max_lines: int = 100) -> str:
    """Get a preview of a text file.

    Args:
        file_path: Path to the file
        max_lines: Maximum number of lines to return

    Returns:
        str: Preview of the file content
    """
    path = Path(file_path)
    if not path.is_file():
        return ""

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            lines = []
            for i, line in enumerate(f):
                if i >= max_lines:
                    lines.append(f"... (showing first {max_lines} lines)")
                    break
                lines.append(line.rstrip())
            return "\n".join(lines)
    except Exception as e:
        return f"Error reading file: {e}"


def open_file_explorer(path: Union[str, Path]) -> bool:
    """Open the system file explorer at the given path.

    Args:
        path: Path to open in file explorer

    Returns:
        bool: True if successful, False otherwise
    """
    try:
        path = Path(path)
        if path.is_file():
            path = path.parent

        if not path.exists():
            return False

        if os.name == "nt":  # Windows
            os.startfile(str(path.absolute()))
        elif os.name == "posix":  # macOS and Linux
            if os.uname().sysname == "Darwin":  # macOS
                import subprocess

                subprocess.Popen(["open", str(path.absolute())])
            else:  # Linux
                import subprocess

                subprocess.Popen(["xdg-open", str(path.absolute())])
        return True
    except Exception as e:
        print(f"Error opening file explorer: {e}")
        return False


def copy_to_clipboard(text: str) -> bool:
    """Copy text to the system clipboard.

    Args:
        text: Text to copy

    Returns:
        bool: True if successful, False otherwise
    """
    try:
        import pyperclip

        pyperclip.copy(text)
        return True
    except Exception as e:
        print(f"Error copying to clipboard: {e}")
        return False
