"""Streamlit based web interface for telegram-download-chat."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Optional

import streamlit as st

from telegram_download_chat.cli.arguments import CLIOptions
from telegram_download_chat.cli.commands import (
    media_retry_output,
    process_chat_download,
)
from telegram_download_chat.core import DownloaderContext, TelegramChatDownloader
from telegram_download_chat.core.presets import (
    add_preset,
    apply_preset,
    is_preset_modified,
    load_presets,
    remove_preset,
)
from telegram_download_chat.gui.utils import ConfigManager
from telegram_download_chat.paths import get_default_config_path, get_downloads_dir


def load_form_state() -> dict:
    """Load persisted form state from config."""
    cfg = ConfigManager()
    cfg.load()
    data = cfg.get("form_settings", {})
    if isinstance(data, dict):
        return data
    return {}


def save_form_state(state: dict) -> None:
    """Persist form state to config."""
    cfg = ConfigManager()
    cfg.load()
    cfg.set("form_settings", state)
    cfg.save()


class ProgressHandler(logging.Handler):
    """Update a Streamlit progress bar from downloader logs."""

    PROGRESS_RE = re.compile(r"Fetched: (\d+)")

    def __init__(self, bar, status, total: int):
        super().__init__()
        self.bar = bar
        self.status = status
        self.total = total

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - UI
        msg = record.getMessage()
        match = self.PROGRESS_RE.search(msg)
        if match:
            current = int(match.group(1))
            if self.total > 0:
                percent = min(current / self.total, 1.0)
                self.bar.progress(percent)
            self.status.text(msg)


async def run_download(options: CLIOptions) -> list[Path]:
    """Download a chat like the CLI does and return the TXT files it wrote."""

    downloader = TelegramChatDownloader(config_path=options.config)
    if options.debug:
        downloader.logger.setLevel(logging.DEBUG)
    progress_placeholder = st.empty()
    status_placeholder = st.empty()
    stop_placeholder = st.empty()
    handler = ProgressHandler(
        progress_placeholder.progress(0), status_placeholder, options.limit
    )
    downloader.logger.addHandler(handler)
    if stop_placeholder.button("Stop"):
        downloader.stop()

    downloads_dir = Path(
        downloader.config.get("settings", {}).get("save_path", get_downloads_dir())
    )
    downloads_dir.mkdir(parents=True, exist_ok=True)

    try:
        async with DownloaderContext(downloader):
            result = await process_chat_download(
                downloader, options.chat, options, downloads_dir
            )
    finally:
        downloader.logger.removeHandler(handler)
    stop_placeholder.empty()

    if result.get("error"):
        st.error(result["error"])
        return []
    progress_placeholder.progress(1.0)
    status_placeholder.text("Download complete")
    if result.get("failed_media"):
        retry = media_retry_output(result)
        st.warning(
            f"{len(result['failed_media'])} media file(s) were not downloaded; the "
            "messages are saved."
            + (
                f" To fetch them again, put {retry} in Output and download again:"
                " files already on disk are kept and the saved export is not changed."
                if retry
                else ""
            )
        )
    # A string, a list when split, or None when --keywords matched nothing.
    txt = result.get("result_txt") or []
    return [Path(p) for p in ([txt] if isinstance(txt, str) else txt)]


def show_config_file(config: Optional[str]) -> None:
    """Display configuration file path and contents."""

    cfg_path = Path(config) if config else get_default_config_path()
    st.info(f"Configuration file: {cfg_path}")
    if cfg_path.exists():
        with open(cfg_path, "r", encoding="utf-8") as f:
            st.code(f.read())
    else:
        st.warning("Config file does not exist yet. It will be created on first run.")


def build_options() -> CLIOptions | None:
    """Render the input form and return CLIOptions if submitted."""

    defaults = {
        "chat": "",
        "output": "",
        "limit": 0,
        "from_date": "",
        "last_days": 0,
        "until": "",
        "split": "",
        "sort": "asc",
        "keywords": "",
        "preset": "",
        "overwrite": False,
        "media": False,
    }
    defaults.update(load_form_state())

    presets = load_presets()
    preset_names = [p.get("name") for p in presets]

    if "form" not in st.session_state:
        st.session_state["form"] = defaults.copy()

    if "new_preset_to_select" in st.session_state:
        st.session_state["form_preset"] = st.session_state.pop("new_preset_to_select")

    if "form_chat" not in st.session_state and st.session_state["form"].get("preset"):
        name = st.session_state["form"]["preset"]
        for p in presets:
            if p.get("name") == name:
                apply_preset(p.get("args", {}), st.session_state["form"])
                break

    for name, val in defaults.items():
        st.session_state.setdefault(
            f"form_{name}", st.session_state["form"].get(name, val)
        )

    def on_preset_change() -> None:
        name = st.session_state.get("form_preset", "")
        for p in presets:
            if p.get("name") == name:
                apply_preset(p.get("args", {}), st.session_state["form"])
                st.session_state["form"]["preset"] = name
                for k, v in st.session_state["form"].items():
                    key = f"form_{k}"
                    if key in st.session_state:
                        st.session_state[key] = v
                break

    st.selectbox(
        "Preset",
        [""] + preset_names,
        key="form_preset",
        on_change=on_preset_change,
    )

    selected_name = st.session_state.get("form_preset") or ""
    selected_preset = next(
        (p for p in presets if p.get("name") == selected_name),
        None,
    )

    if st.session_state.get("show_preset_input"):
        name = st.text_input("Preset name", key="preset_name_input")
        c1, c2 = st.columns(2)
        if c1.button("Save"):
            if name:
                add_preset(name, st.session_state["form"])
                st.session_state["new_preset_to_select"] = name
                st.rerun()
            st.session_state["show_preset_input"] = False
        if c2.button("Cancel"):
            st.session_state["show_preset_input"] = False

    if st.session_state.get("confirm_delete_preset"):
        d1, d2 = st.columns(2)
        if d1.button("Confirm delete"):
            remove_preset(st.session_state["form_preset"])
            st.session_state["new_preset_to_select"] = ""
            st.session_state["confirm_delete_preset"] = False
            st.rerun()
        if d2.button("Cancel"):
            st.session_state["confirm_delete_preset"] = False

    with st.form("download_form", clear_on_submit=False):
        chat = st.text_input("Chat ID or username", key="form_chat")
        output = st.text_input("Output file path", key="form_output")
        limit = int(
            st.number_input(
                "Message limit (0 = no limit)",
                min_value=0,
                key="form_limit",
            )
        )
        until = st.text_input("Min date (YYYY-MM-DD)", key="form_until")
        from_date = st.text_input(
            "Max date (YYYY-MM-DD, base for last-days)", key="form_from_date"
        )
        last_days = st.number_input("Last days", min_value=0, key="form_last_days")
        split = (
            st.selectbox(
                "Split output",
                ["", "month", "year", "topics"],
                key="form_split",
            )
            or None
        )
        sort = st.selectbox("Sort order", ["asc", "desc"], key="form_sort")
        keywords = st.text_input("Keywords (comma separated)", key="form_keywords")
        overwrite = st.checkbox("Overwrite existing files", key="form_overwrite")
        media = st.checkbox("Download media attachments", key="form_media")

        col_update, col_save, col_del = st.columns(3)
        update_clicked = (
            selected_name
            and selected_preset
            and col_update.form_submit_button("Update preset")
        )
        save_clicked = col_save.form_submit_button("Save as preset")
        delete_clicked = st.session_state.get(
            "form_preset"
        ) and col_del.form_submit_button("\U0001f5d1 Delete preset")
        download_clicked = st.form_submit_button("Download")

    # Build current_values from form variables (available after any form submit)
    form_values = {
        "chat": chat,
        "output": output,
        "limit": limit,
        "from_date": from_date,
        "last_days": last_days,
        "until": until,
        "split": split or "",
        "sort": sort,
        "keywords": keywords,
        "preset": st.session_state.get("form_preset", ""),
        "overwrite": overwrite,
        "media": media,
    }

    if update_clicked and is_preset_modified(
        selected_preset.get("args", {}), form_values
    ):
        add_preset(selected_name, form_values)
        st.session_state["new_preset_to_select"] = selected_name
        st.session_state["form"] = form_values
        save_form_state(form_values)
        st.rerun()

    if save_clicked:
        st.session_state["form"] = form_values
        st.session_state["show_preset_input"] = True

    if delete_clicked:
        st.session_state["form"] = form_values
        st.session_state["confirm_delete_preset"] = True

    if not download_clicked:
        return None

    if not chat:
        st.error("Chat ID is required")
        return None

    st.session_state["form"] = form_values
    save_form_state(form_values)

    return CLIOptions(
        chat=chat or None,
        chats=[chat] if chat else [],
        output=output or None,
        limit=limit,
        config=None,
        debug=False,
        show_config=False,
        subchat=None,
        subchat_name=None,
        user=None,
        from_date=from_date or None,
        last_days=int(last_days) if last_days else None,
        until=until or None,
        split=split,
        sort=sort,
        results_json=False,
        keywords=keywords or None,
        preset=st.session_state.get("form_preset") or None,
        overwrite=overwrite,
        media=media,
    )


def main() -> None:  # pragma: no cover - UI
    st.title("Telegram Download Chat")
    st.set_page_config(page_title="Telegram Download Chat", page_icon="assets/icon.png")

    options = build_options()
    if not options:
        return

    if options.show_config:
        show_config_file(options.config)
        return

    txt_paths = asyncio.run(run_download(options))
    for txt_path in txt_paths:
        if not txt_path.exists():
            continue
        st.download_button(
            f"Download {txt_path.name}",
            data=txt_path.read_bytes(),
            file_name=txt_path.name,
            mime="text/plain",
            key=str(txt_path),
        )
        with open(txt_path, "r", encoding="utf-8") as f:
            preview = "".join([f.readline() for _ in range(100)])
        st.text_area(
            f"Preview: {txt_path.name}", preview, height=300, key=f"p{txt_path}"
        )
    if not txt_paths:
        st.info("Nothing to show: no messages were saved")


if __name__ == "__main__":
    main()
