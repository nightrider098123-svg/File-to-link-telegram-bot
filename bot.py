#!/usr/bin/env python3
"""
Telegram Direct-File-Link Bot (long-polling, personal use)

Behavior:
- Accepts Documents, Videos, Audio sent directly (private chat only).
- DOES NOT download/upload/store/process file content.
- Uses file_id -> getFile -> builds direct link:
  https://api.telegram.org/file/bot<BOT_TOKEN>/<file_path>
- Replies with filename (if available) and the direct download link.

Configure:
- Set environment variable BOT_TOKEN to your bot token (BotFather).
- Run: python bot.py
"""

import os
import time
import requests
import logging
from typing import Optional, Dict, Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logging.error("BOT_TOKEN environment variable is missing. Set BOT_TOKEN and restart.")
    raise SystemExit("BOT_TOKEN not set")

API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}"
FILE_BASE = f"https://api.telegram.org/file/bot{BOT_TOKEN}"

POLL_TIMEOUT = 60  # seconds for long polling
SLEEP_ON_ERROR = 5


def tg_api(method: str, params: Dict[str, Any] = None, json: Dict[str, Any] = None, timeout: int = 10):
    """Simple wrapper for Telegram Bot API HTTP calls."""
    url = f"{API_BASE}/{method}"
    try:
        if json is not None:
            r = requests.post(url, json=json, timeout=timeout)
        else:
            r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        logging.exception("HTTP error calling Telegram API %s: %s", method, e)
        return None


def build_direct_file_link(file_path: str) -> str:
    return f"{FILE_BASE}/{file_path}"


def extract_file_object(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the file object (document/video/audio/voice) or None."""
    # Primary allowed types: document, video, audio
    # also accept voice (telegram voice messages) optionally
    for key in ("document", "video", "audio", "voice"):
        if key in message:
            # the object for "video" and "audio" is often under message[key]
            return message.get(key)
    return None


def filename_for(file_obj: Dict[str, Any]) -> str:
    """Prefer explicit file_name (exists for Documents). Fall back to file_unique_id or file_id."""
    if not file_obj:
        return "unknown"
    # Document often has 'file_name'
    name = file_obj.get("file_name")
    if name:
        return name
    # Some messages (video/audio) may not have file_name; fallback:
    return file_obj.get("file_unique_id") or file_obj.get("file_id") or "unknown"


def handle_message(message: Dict[str, Any]):
    """Process incoming message: if it contains an allowed file type, reply with direct link."""
    chat = message.get("chat", {})
    chat_type = chat.get("type")
    chat_id = chat.get("id")

    # We only respond to direct/private messages (personal use)
    if chat_type != "private":
        logging.info("Ignoring non-private message (chat_type=%s)", chat_type)
        return

    file_obj = extract_file_object(message)
    if not file_obj:
        # Not a supported file type -> ignore
        logging.debug("Message contains no supported file object.")
        return

    file_id = file_obj.get("file_id")
    if not file_id:
        logging.warning("Found file object but missing file_id.")
        return

    # Get file info (file_path)
    res = tg_api("getFile", params={"file_id": file_id})
    if not res or not res.get("ok"):
        logging.error("getFile failed for file_id=%s response=%s", file_id, res)
        # Inform user of failure
        tg_api("sendMessage", json={
            "chat_id": chat_id,
            "text": "Sorry, I couldn't get the file path from Telegram."
        })
        return

    file_path = res["result"].get("file_path")
    if not file_path:
        logging.error("getFile didn't return file_path for file_id=%s: %s", file_id, res)
        tg_api("sendMessage", json={
            "chat_id": chat_id,
            "text": "Sorry, Telegram returned no file path for this file."
        })
        return

    direct_link = build_direct_file_link(file_path)
    fname = filename_for(file_obj)

    # Build reply text
    text = f"Filename: {fname}\nDirect download link:\n{direct_link}\n\nNote: I only produced a direct link — downloading is handled by Telegram's CDN."

    # Send reply
    send_resp = tg_api("sendMessage", json={
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True
    })
    if send_resp and send_resp.get("ok"):
        logging.info("Sent direct link to chat_id=%s for file %s", chat_id, fname)
    else:
        logging.error("Failed to send message: %s", send_resp)


def main_loop():
    logging.info("Starting long-polling loop...")
    offset = None
    while True:
        try:
            params = {"timeout": POLL_TIMEOUT}
            if offset:
                params["offset"] = offset
            updates = tg_api("getUpdates", params=params, timeout=POLL_TIMEOUT + 10)
            if not updates:
                # error already logged in tg_api
                time.sleep(SLEEP_ON_ERROR)
                continue

            if not updates.get("ok"):
                logging.error("getUpdates returned not ok: %s", updates)
                time.sleep(SLEEP_ON_ERROR)
                continue

            results = updates.get("result", [])
            if not results:
                # no updates within timeout -> continue loop
                continue

            for upd in results:
                offset = upd["update_id"] + 1  # ack this update
                # We only care about 'message' updates
                message = upd.get("message")
                if not message:
                    # Could handle edited_message, channel_post, etc. ignoring
                    continue
                try:
                    handle_message(message)
                except Exception:
                    logging.exception("Error handling message: %s", message)

        except Exception as e:
            logging.exception("Unhandled error in main loop: %s", e)
            time.sleep(SLEEP_ON_ERROR)


if __name__ == "__main__":
    main_loop()
