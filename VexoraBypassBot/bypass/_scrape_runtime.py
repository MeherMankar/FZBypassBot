"""
HTML scraper resolvers — sites that return structured page content
rather than plain redirect URLs.

HTTP architecture
-----------------
  cf   (cfscrape)  — primary client; all target sites here have Cloudflare
                     or similar bot protection.  All calls are async via the
                     cf adapter (asyncio.to_thread with semaphore).
  http (httpx)     — used for toonworld4all's known-clean intermediate hops
                     where no Cloudflare is expected.

Fixes applied vs previous version
----------------------------------
  sharespark   — returns DDLException instead of None when no links found
  toonworld4all — bounded redirect loop (MAX_REDIRECT_DEPTH=10) with
                  visited-URL set; raises DDLException on loop/depth exceeded
  All resolvers  — explicit error paths instead of silent fall-through
"""

from __future__ import annotations

import asyncio

from asyncio import gather, create_task

from re import search, match, sub, DOTALL

from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from VexoraBypassBot import Config

from ._ddl_runtime import transcript

from VexoraBypassBot.core.exceptions import DDLException

from VexoraBypassBot.core.networking import cf, http

from VexoraBypassBot.core.networking.client import DEFAULT_TIMEOUT as _SHORT_TIMEOUT

from VexoraBypassBot.core.networking.exceptions import (
    NetworkConnectionError,
    NetworkError,
    NetworkTimeout,
)

_MAX_REDIRECT_DEPTH = 10

__all__ = [

    'BeautifulSoup',

    'Config',

    'DDLException',

    'DOTALL',

    'NavigableString',

    'NetworkConnectionError',

    'NetworkError',

    'NetworkTimeout',

    'Tag',

    '_MAX_REDIRECT_DEPTH',

    '_SHORT_TIMEOUT',

    'asyncio',

    'cf',

    'create_task',

    'gather',

    'http',

    'match',

    'search',

    'sub',

    'transcript',

    'urlparse',

]
