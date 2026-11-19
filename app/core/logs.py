"""Logging setup shared by the API and the worker."""

import logging

# httpx logs every request URL at INFO; APNs URLs carry the device token.
_HTTP_CLIENT_LOGGERS = ("httpx", "httpcore")


def quiet_http_logs() -> None:
    for name in _HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
