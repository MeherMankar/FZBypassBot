"""
AdLinkFly / MightyScripts network — generalized bypass.

All 50+ domains use the same 3-step flow:
  1. GET <domain>/<code>  with the correct Referer
  2. Wait the countdown
  3. POST <domain>/links/go  with form data + X-Requested-With: XMLHttpRequest
"""
from __future__ import annotations

from .._ddl_runtime import DDLException, transcript

_CONFIGS: list[tuple[str, str | None, str, float]] = [
    ("shortner.in",        None,                             "https://shortner.in/",             5.0),
    ("urlshortx.com",      None,                             "https://urlshortx.com/",            5.0),
    ("urlshortx.io",       None,                             "https://urlshortx.io/",             5.0),
    ("earnlink.io",        None,                             "https://earnlink.io/",              4.0),
    ("try2link.com",       "https://try2link.com",           "https://hightrip.net/",             5.0),
    # adrinolinks handled by adrinolinks.py module (carrnissan.com flow)
    ("ronylink.com",       "https://go.ronylink.com/",       "https://livejankari.com/",          3.5),
    ("xpshort.com",        "https://url1.mathastu.com",      "https://www.comptegratuite.com/",   4.5),
    ("onepagelink.in",     "https://go.onepagelink.in/",     "https://gorating.in/",              3.5),
    ("moneykamalo.com",    "https://go.moneykamalo.com/",    "https://bloging.techkeshri.com/",   4.0),
    ("tinyfy.in",          "https://tinyfy.in",              "https://www.yotrickslog.tech/",     2.0),
    ("krownlinks.net",     "https://go.hostadviser.net/",    "https://blog.hostadviser.net/",     5.0),
    ("krownlinks.me",      "https://go.hostadviser.net/",    "https://blog.hostadviser.net/",     5.0),
    ("du-link.in",         "https://du-link.in",             "https://profitshort.com/",          2.0),
    # indianshortner handled by indianshortner.py module (JS redirect flow)
    # adrinolinks handled by adrinolinks.py module (carrnissan.com flow)
    ("short2url.in",       "https://techyuth.xyz/blog",      "https://blog.coin2pay.xyz/",        5.0),
    ("urlsopen.com",       "https://s.humanssurvival.com/",  "https://1topjob.xyz/",              5.0),
    ("linkpays.in",        "https://tech.smallinfo.in/",     "https://finance.filmypoints.in/",   5.0),
    ("short-pay.in",       "https://short-pay.in/",          "https://paymoney.in/",              5.0),
    ("sklinks.in",         "https://sklinks.in",             "https://dailynew.online/",          5.0),
    ("link1s.com",         "https://link1s.com",             "https://anhdep24.com/",             6.0),
    ("viplinks.net",       "https://m.vip-link.net/",        "https://m.leadcricket.com/",        5.0),
    ("rocklinks.net",      "https://land.povathemes.com/",   "https://blog.disheye.com/",         5.0),
    ("v2links.com",        "https://vzu.us/",                "https://newsbawa.com/",             5.0),
    ("v2links.me",         "https://vzu.us/",                "https://newsbawa.com/",             5.0),
    ("ez4short.com",       "https://ez4short.com",           "https://ez4mods.com/",              8.0),
    ("dalink.in",          "https://get.tamilhit.tech/",     "https://www.tamilhit.tech/",        5.0),
    ("bindaaslinks.com",   "https://appsinsta.com/blog",     "https://pracagov.com/",             4.0),
    ("publicearn.com",     "https://publicearn.com/",        "https://careersides.com/",          4.5),
    ("linkshortx.in",      "https://linkshortx.in/",         "https://nanotech.org.in/",          4.5),
    ("shortingly.in",      "https://shortingly.in",          "https://shortingly.in/",            5.0),
    ("tnshort.net",        "https://link.tnshort.net/",      "https://tnseries.com/",             6.0),
    ("tnseries.com",       "https://link.tnshort.net/",      "https://tnseries.com/",             6.0),
    ("tnvalue.in",         "https://link.tnvalue.in/",       "https://jankaripoint.com/",         6.0),
    ("lolshort.tech",      "https://go.lolshort.tech/",      "https://techymojio.com/",           5.0),
    ("linkbnao.com",       "https://linkbnao.com",           "https://smartpriceindia.in/",       5.0),
    ("easysky.in",         "https://m.easysky.in",           "https://sportsandcricket.in/",      5.0),
    ("indiurl.in",         "https://go.indiurl.in.net",      "https://news.indiurl.in/",          5.0),
    ("mdiskshortners.in",  "https://mdiskshortners.in/",     "https://techindiatv.in/",           5.0),
    ("mdisklink.link",     "https://mdisklink.link",         "https://techindiatv.in/",           5.0),
    ("earnl.xyz",          "https://go.earnl.xyz",           "https://techcombination.com/",      5.0),
    ("vnshortener.com",    "https://vnshortener.com/",       "https://nishankhatri.com.np/",      5.0),
    ("shortjambo.ink",     "https://short-jambo.ink",        "https://forex0.aghtas.com/",       10.0),
    ("flashlink.in",       "https://go.flashlink.in",        "https://flashlink.in/",             5.0),
    ("tnlink.in",          "https://page.tnlink.in/",        "https://usanewstoday.club/",        8.0),
]

_LABEL_TO_CONFIG: dict[str, tuple[str, str, float]] = {}
for _pub, _inter, _ref, _wait in _CONFIGS:
    _cfg = (_inter or f"https://{_pub}", _ref, _wait)
    _LABEL_TO_CONFIG[_pub] = _cfg
    _label = _pub.split(".")[0]
    if _label not in _LABEL_TO_CONFIG:
        _LABEL_TO_CONFIG[_label] = _cfg


def get_adlinkfly_config(hostname: str) -> tuple[str, str, float] | None:
    hostname = hostname.lower().lstrip("www.")
    if hostname in _LABEL_TO_CONFIG:
        return _LABEL_TO_CONFIG[hostname]
    label = hostname.split(".")[0]
    return _LABEL_TO_CONFIG.get(label)


async def adlinkfly(url: str, hostname: str) -> str:
    cfg = get_adlinkfly_config(hostname)
    if cfg is None:
        raise DDLException(f"adlinkfly: no config for hostname {hostname!r}")
    domain, ref, wait = cfg
    return await transcript(url, domain, ref, wait)
