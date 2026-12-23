"""
DDL-site resolver functions.

HTTP architecture
-----------------
  http   (httpx)       — primary async client; used for hubcloud, filepress,
                         gdflix (Cloudflare bypass via curl_cffi), gdtot,
                         appflix, sharerpw, sharer_scraper
  cf     (cfscrape)    — Cloudflare-compatible client; used for gdtot (which
                         requires JS-challenge bypass), sharerpw / sharer_scraper
                         (which use the same challenge path)
  curl_cffi cSession   — retained for gdflix (Chrome TLS fingerprint required)
  requests.Session     — retained synchronously for drivescript (KatDrive /
                         DriveFire only; these sites require session-level
                         cookie management with no async equivalent)

Every network call has a bounded timeout.
aiohttp is no longer used in this module.
"""

from __future__ import annotations

import asyncio

import json as _json

import re as _re

from asyncio import create_task, gather

from re import findall, DOTALL

from urllib.parse import urlparse

from uuid import uuid4

import httpx

from bs4 import BeautifulSoup

from curl_cffi.requests import Session as cSession

from lxml import etree

from requests import Session

from VexoraBypassBot import LOGGER, Config

from VexoraBypassBot.core.bot_utils import get_dl

from VexoraBypassBot.core.exceptions import DDLException

from VexoraBypassBot.core.networking import cf, http

from VexoraBypassBot.core.networking.client import MOBILE_UA as _MOBILE_UA

from VexoraBypassBot.core.networking.exceptions import NetworkError

_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

_SHORT_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=15.0, pool=10.0)

_LONG_TIMEOUT  = httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0)

__all__ = [

    'BeautifulSoup',

    'Config',

    'DDLException',

    'DOTALL',

    'LOGGER',

    'NetworkError',

    'Session',

    '_DESKTOP_UA',

    '_LONG_TIMEOUT',

    '_MOBILE_UA',

    '_SHORT_TIMEOUT',

    '_json',

    '_re',

    'asyncio',

    'cSession',

    'cf',

    'create_task',

    'etree',

    'findall',

    'gather',

    'get_dl',

    'http',

    'httpx',

    'urlparse',

    'uuid4',

]
