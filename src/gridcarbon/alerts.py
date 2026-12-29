"""Alerting: post a short message to a Slack or Teams incoming webhook.

If no webhook is configured the alert is just logged, so local runs work
without any setup.
"""

from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


def send_alert(message: str, webhook_url: str | None, level: str = "WARNING") -> bool:
    text = f"[gridcarbon {level}] {message}"
    if not webhook_url:
        log.warning("ALERT (no webhook configured): %s", text)
        return False
    try:
        resp = requests.post(webhook_url, json={"text": text}, timeout=10)
        resp.raise_for_status()
        return True
    except requests.RequestException as exc:
        # Never let a failed alert hide the original problem.
        log.error("could not send alert (%s): %s", exc, text)
        return False
