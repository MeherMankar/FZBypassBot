import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from resolver_cassette import ResolverCassette

from VexoraBypassBot import Config
from VexoraBypassBot.bypass.ddl import (
    _extract_vplink_partner_url,
    _is_manual_partner_ad_gate,
    _is_partner_chain_shortener_url,
    arolinks,
    cyberloom,
    buzzheavier,
    extralink,
    hubcdn,
    gcloud,
    gdshare,  # alias for gcloud – kept so the import itself is exercised
    just2earn,
    mediafire,
    pixeldrain,
    vcloud,
    vplink,
    xdmovies,
    vikingfile,
)
from VexoraBypassBot.bypass.scrape import (
    bollyflix,
    extraflix,
    filmyfly,
    hdwebmovies,
    katlinks,
    linkshub,
    gettolink,
    hindianimeszone,
)
from VexoraBypassBot.bypass.scrapers.movies4u import movies4u
from VexoraBypassBot.bypass.scrapers.m4ulinks import m4ulinks
from VexoraBypassBot.bypass.dlinks import gdflix
from VexoraBypassBot.bypass.ddl_sites.gdflix import gdflix as provider_gdflix
from VexoraBypassBot.bypass.hosters.mediafire import mediafire as provider_mediafire
from VexoraBypassBot.bypass.scrapers.filmyfly import filmyfly as provider_filmyfly
from VexoraBypassBot.bypass.shorteners.vplink import vplink as provider_vplink
from VexoraBypassBot.core.exceptions import DDLException, ResolverStepError
from VexoraBypassBot.core.networking.exceptions import NetworkCloudflareBlock

FIXTURES = Path(__file__).parent / "fixtures"


class TestResolverModuleLayout(unittest.TestCase):
    def test_legacy_modules_reexport_provider_resolvers(self):
        self.assertIs(mediafire, provider_mediafire)
        self.assertIs(gdflix, provider_gdflix)
        self.assertIs(filmyfly, provider_filmyfly)
        self.assertIs(vplink, provider_vplink)


class TestMediaFireCassette(unittest.IsolatedAsyncioTestCase):
    async def test_replays_recorded_flow_offline(self):
        cassette = ResolverCassette.load(FIXTURES / "mediafire" / "basic.json")
        with patch("VexoraBypassBot.bypass.ddl.cf.get", side_effect=cassette.get):
            result = await mediafire(cassette.fixture["input_url"])

        self.assertEqual(result, cassette.fixture["expected_result"])
        cassette.assert_complete()

    async def test_parse_failure_names_the_failed_step(self):
        cassette = ResolverCassette.load(FIXTURES / "mediafire" / "basic.json")
        cassette._exchanges[1]["response"]["body_text"] = "<html>changed form</html>"
        with (
            patch("VexoraBypassBot.bypass.ddl.cf.get", side_effect=cassette.get),
            self.assertRaises(ResolverStepError) as raised,
        ):
            await mediafire(cassette.fixture["input_url"])

        self.assertEqual(raised.exception.resolver, "MediaFire")
        self.assertEqual(raised.exception.step, "extract-download-link")


class TestPixeldrainResolver(unittest.IsolatedAsyncioTestCase):
    async def test_arbitrary_pixeldrain_domains_keep_the_input_host(self):
        response = MagicMock()
        response.json.return_value = {"success": True, "name": "archive.zip"}
        session = MagicMock()
        session.__enter__.return_value = session

        for host in ("pixeldrain.dev", "pixeldrain.in", "pixeldrain.me",
                     "pixeldrain.xyz", "pixeldrain.co.uk", "www.pixeldrain.xyz"):
            with self.subTest(host=host):
                session.get.return_value = response
                with (
                    patch(
                        "VexoraBypassBot.bypass.hosters.pixeldrain.cSession",
                        return_value=session,
                    ) as session_factory,
                    patch(
                        "VexoraBypassBot.bypass.ddl.Config.next_proxy",
                        return_value="http://proxy",
                    ),
                ):
                    result = await pixeldrain(f"https://{host}/u/BaXJWBDL")

                base_url = f"https://{host.removeprefix('www.')}"
                self.assertEqual(
                    result,
                    f"{base_url}/api/file/BaXJWBDL?download",
                )
                session_factory.assert_called_with(
                    impersonate="chrome136",
                    proxies={"http": "http://proxy", "https": "http://proxy"},
                )
                session.get.assert_called_with(
                    f"{base_url}/api/file/BaXJWBDL/info",
                    timeout=30,
                )

    async def test_pixeldrain_list_keeps_com_domain(self):
        response = MagicMock()
        response.json.return_value = {"success": True}
        session = MagicMock()
        session.__enter__.return_value = session
        session.get.return_value = response

        with (
            patch("VexoraBypassBot.bypass.hosters.pixeldrain.cSession", return_value=session),
            patch("VexoraBypassBot.bypass.ddl.Config.next_proxy", return_value=None),
        ):
            result = await pixeldrain("https://pixeldrain.com/l/list-id")

        self.assertEqual(
            result,
            "https://pixeldrain.com/api/list/list-id/zip?download",
        )

    async def test_rejects_invalid_pixeldrain_suffix(self):
        with self.assertRaisesRegex(DDLException, "unsupported hostname"):
            await pixeldrain("https://pixeldrain.-xyz/u/id")


class TestPartnerChainUrl(unittest.TestCase):
    def test_detects_manual_partner_ad_gate(self):
        html = """
        <strong>You are currently on step <span>1/3</span>.</strong>
        <p>CLICK ANY IMAGE &amp; Wait 15 Seconds to GET LINK</p>
        <p>Click Image &amp; Wait &amp; Come back this page to Get Link</p>
        """

        self.assertTrue(_is_manual_partner_ad_gate(html))

    def test_does_not_flag_regular_partner_article(self):
        html = "<html><body><h1>Education Loan Guide</h1><p>Read more</p></body></html>"

        self.assertFalse(_is_manual_partner_ad_gate(html))

    def test_detects_partner_ad_gate_without_step_counter(self):
        html = """
        <p>Click on the Ads to continue browsing. (Support the Developer)</p>
        <p>Click Image &amp; Wait &amp; Come back this page to Get Link</p>
        """

        self.assertTrue(_is_manual_partner_ad_gate(html))

    def test_extracts_arolinks_partner_cta(self):
        html = (
            '<a href="https://techmint.in/studyeducations/'
            '?universtityeducations=IENOLw&amp;uiso=186442&amp;st=1">'
            "click here</a>"
        )

        result = _extract_vplink_partner_url(
            html,
            "https://arolinks.com/IENOLw",
        )

        self.assertEqual(
            result,
            "https://techmint.in/studyeducations/"
            "?universtityeducations=IENOLw&uiso=186442&st=1",
        )

    def test_extracts_escaped_javascript_partner_redirect(self):
        html = r'<script>window.location.href = "https:\/\/partner.example\/start?code=1";</script>'

        result = _extract_vplink_partner_url(html, "https://vplink.in/tu8au")

        self.assertEqual(result, "https://partner.example/start?code=1")

    def test_ignores_links_back_to_vplink(self):
        html = '<a href="https://vplink.in/other">click here</a>'

        self.assertIsNone(_extract_vplink_partner_url(html, "https://vplink.in/tu8au"))

    def test_ignores_links_back_to_arolinks(self):
        html = '<a href="https://arolinks.com/other">click here</a>'

        self.assertIsNone(
            _extract_vplink_partner_url(html, "https://arolinks.com/IENOLw")
        )

    def test_recognizes_arolinks_as_a_final_chain_destination(self):
        self.assertTrue(_is_partner_chain_shortener_url("https://arolinks.com/IENOLw"))
        self.assertTrue(_is_partner_chain_shortener_url("https://vplinks.in/tu8au"))
        self.assertFalse(_is_partner_chain_shortener_url("https://techmint.in/article"))


class TestVplinkResolver(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_via_learn_more_chain(self):
        """New flow: vplink → techmint studyeducations → article → learn_more.php x2
        → studyeducations?educationsuniversities → article2 → vplink (form) → /links/go"""

        def response(url, text="", content=None):
            return SimpleNamespace(
                status_code=200,
                text=text,
                content=content if content is not None else text.encode(),
                url=url,
            )

        short_url   = "https://vplink.in/J8pR7O1y"
        partner_url = (
            "https://techmint.in/studyinsurances/studyeducations/"
            "?insurancesstudy=J8pR7O1y&uiso=21720"
        )
        article1    = "https://techmint.in/studyinsurances/best-health-insurance-2026/"
        lm_url      = "https://techmint.in/studyinsurances/learn_more.php"
        tl2_url     = (
            "https://techmint.in/studyinsurances/studyeducations/"
            "?educationsuniversities=J8pR7O1y"
        )
        article2    = "https://techmint.in/studyinsurances/best-online-mba-2026/"
        dest        = "https://t.me/examplebot?start=TOKEN"

        session = MagicMock()
        session.headers = MagicMock()
        session.headers.update = MagicMock()
        # GET side_effect order:
        # 1. vplink initial  → Please Wait + techmint partner URL
        # 2. techmint landing → JS redirect to article1
        # 3. article1
        # 4. learn_more.php (x2)
        # 5. learn_more.php
        # 6. studyeducations?educationsuniversities → JS redirect to article2
        # 7. article2
        # 8. vplink second → go-link form
        session.get.side_effect = [
            response(
                short_url,
                f'<script>window.location.href = "{partner_url}";</script>',
            ),
            response(
                partner_url,
                f'<script>window.location.href = "{article1}";</script>',
            ),
            response(article1, "<p>Article content</p>"),
            response(lm_url, ""),
            response(lm_url, ""),
            response(
                tl2_url,
                f'<script>window.location.href = "{article2}";</script>',
            ),
            response(article2, "<p>Article 2 content</p>"),
            response(
                short_url,
                '<form id="go-link" action="/links/go">'
                '<input name="_csrfToken" value="testtoken">'
                '<input name="ad_form_data" value="testdata"></form>',
            ),
        ]
        session.post.return_value = response(
            "https://vplink.in/links/go",
            content=f'{{"url":"{dest}"}}'.encode(),
        )

        with patch("VexoraBypassBot.bypass.shorteners.vplink.cSession", return_value=session):
            result = await vplink(short_url)

        self.assertEqual(result, dest)
        session.post.assert_called_once()

    async def test_returns_gt_link_directly(self):
        """Fast path: vplink serves gt-link immediately (cached / unprotected)."""

        def response(url, text=""):
            return SimpleNamespace(
                status_code=200, text=text,
                content=text.encode(), url=url,
            )

        short_url = "https://vplink.in/fupS"
        dest      = "https://t.me/somebot?start=XYZ"

        session = MagicMock()
        session.headers = MagicMock()
        session.headers.update = MagicMock()
        session.get.side_effect = [
            response(
                short_url,
                f'<a id="gt-link" href="{dest}">Get Link</a>',
            ),
        ]

        with patch("VexoraBypassBot.bypass.shorteners.vplink.cSession", return_value=session):
            result = await vplink(short_url)

        self.assertEqual(result, dest)
        self.assertEqual(session.get.call_count, 1)


class TestGDFlixCassette(unittest.IsolatedAsyncioTestCase):
    async def test_replays_redirected_file_and_extracts_dynamic_links(self):
        cassette = ResolverCassette.load(FIXTURES / "gdflix" / "file.json")
        test_case = self

        class FakeResponse:
            def __init__(self, response: dict):
                self.status_code = response["status"]
                self.url = response["url"]
                self.text = response["body_text"]

        class FakeSession:
            def get(self, url, **kwargs):
                exchange = cassette.fixture["exchanges"][0]
                test_case.assertEqual(url, exchange["request"]["url"])
                test_case.assertEqual(kwargs["allow_redirects"], True)
                cassette._position += 1
                return FakeResponse(exchange["response"])

        with patch("VexoraBypassBot.bypass.ddl_sites.gdflix.cSession", return_value=FakeSession()):
            result = await gdflix(cassette.fixture["input_url"])

        self.assertIn("Instant DL", result)
        self.assertIn("Cloud Download", result)
        self.assertIn("GoFile", result)
        self.assertIn("Telegram File", result)
        self.assertIn("Download", result)
        cassette.assert_complete()


class TestArolinksResolver(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_final_gt_link_after_partner_chain(self):
        def response(url, text=""):
            return SimpleNamespace(
                status_code=200,
                text=text,
                content=text.encode(),
                url=url,
            )

        short_url = "https://arolinks.com/NqtedK"
        session = MagicMock()
        session.cookies = MagicMock()
        session.cookies.__iter__.return_value = iter(())
        session.cookies.get.return_value = None
        session.get.side_effect = [
            response(short_url, '<a href="https://techmint.in/landing">go</a>'),
            response(
                "https://techmint.in/landing",
                '<script>window.location.href = "https://techmint.in/article-1";</script>',
            ),
            response("https://techmint.in/article-1"),
            response(
                "https://techmint.in/readmore/",
            ),
            response(
                "https://techmint.in/studyeducations/?educationsscholorships=NqtedK&pgtr=10&st=2",
            ),
            response("https://techmint.in/article-2"),
            response(
                "https://onlinewish.in/studyblogs/educationsunivrsties/?univrsityinsurances=NqtedK",
                '<script>window.location.href = "https://onlinewish.in/article-3";</script>',
            ),
            response("https://onlinewish.in/article-3"),
            response(
                "https://onlinewish.in/readmore/",
            ),
            response(
                short_url,
                '<a id="gt-link" href="https://t.me/example?start=token">Get</a>',
            ),
        ]

        with (
            patch("requests.Session", return_value=session),
            patch("cloudscraper.create_scraper", return_value=session),
        ):
            result = await arolinks(short_url)

        self.assertEqual(result, "https://t.me/example?start=token")
        self.assertEqual(session.get.call_count, 10)

    async def test_resolves_partner_chain_to_telegram_start_link(self):
        def response(url, text="", content=None):
            return SimpleNamespace(
                status_code=200,
                text=text,
                content=content if content is not None else text.encode(),
                url=url,
            )

        final_url = "https://t.me/Mr_ssobot?start=BQADAQAD1BoAAgX02URtHTiz-7lRSBYE"
        short_url = "https://arolinks.com/NqtedK"
        session = MagicMock()
        session.cookies = MagicMock()
        session.cookies.__iter__.return_value = iter(())
        session.cookies.get.return_value = None
        session.get.side_effect = [
            response(short_url, '<a href="https://techmint.in/landing">go</a>'),
            response(
                "https://techmint.in/landing",
                r'<script>window.location.href = "https:\/\/techmint.in\/article-1";</script>',
            ),
            response("https://techmint.in/article-1"),
            response(
                "https://techmint.in/readmore/",
                '<script>window.location.href = '
                '"https://techmint.in/studyeducations/?educationsscholorships='
                'NqtedK&pgtr=10&st=2";</script>',
            ),
            response(
                "https://techmint.in/studyeducations/?educationsscholorships="
                "NqtedK&pgtr=10&st=2",
                '<script>window.location.href = '
                '"https://techmint.in/article-2";</script>',
            ),
            response("https://techmint.in/article-2"),
            response(
                "https://onlinewish.in/studyblogs/educationsunivrsties/?univrsityinsurances=NqtedK",
                '<script>window.location.href = "https://onlinewish.in/article-3";</script>',
            ),
            response("https://onlinewish.in/article-3"),
            response(
                "https://onlinewish.in/readmore/",
            ),
            response(
                short_url,
                '<form id="go-link" action="/links/go">'
                '<input name="token" value="test-token"></form>',
            ),
        ]
        session.post.return_value = response(
            "https://arolinks.com/links/go",
            content=f'{{"url":"{final_url}"}}'.encode(),
        )
        with (
            patch("requests.Session", return_value=session),
            patch("cloudscraper.create_scraper", return_value=session),
        ):
            result = await arolinks(short_url)

        self.assertEqual(result, final_url)
        session.post.assert_called_once()


class TestCyberLoomResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_signed_download_link(self):
        response = SimpleNamespace(
            text=(
                '<a id="cta" href="https://www.cyberloom.best/out?t=abc">'
                "Continue</a>"
            ),
            status_code=200,
            url="https://www.messycloud.ink/eCCGuYUm0uFN",
            raise_for_status=lambda: None,
        )
        final_response = SimpleNamespace(
            text=(
                '<a href="https://cdn.juicybits.site/files/movie.mkv?token=abc">'
                "Download</a>"
            ),
            status_code=200,
            url="https://www.messycloud.ink/final",
            raise_for_status=lambda: None,
        )
        session = MagicMock()
        session.get.side_effect = [response, final_response]

        with patch("VexoraBypassBot.bypass.shorteners.cyberloom.Session", return_value=session):
            result = await cyberloom("https://www.cyberloom.best/l/jZh74nCt")

        self.assertEqual(
            result,
            "https://cdn.juicybits.site/files/movie.mkv?token=abc",
        )


class TestGetToResolver(unittest.IsolatedAsyncioTestCase):
    async def test_solves_challenge_form_and_extracts_mirrors(self):
        initial = SimpleNamespace(
            text=(
                '<a href="https://get-to.link/cdn-cgi/content?id=test">hidden</a>'
                '<form id="query_form" action="https://get-to.link/article/">'
                '<input name="id" value="abc"><input name="downid" value="/movie">'
                "</form>"
            ),
            raise_for_status=lambda: None,
        )
        challenge = SimpleNamespace(raise_for_status=lambda: None)
        final = SimpleNamespace(
            text=(
                "<html><title>Movie page</title><article>"
                "<h1>The Movie</h1>"
                '<a href="https://send.now/abc">Send.now</a>'
                '<a href="https://vikingfile.com/f/xyz">VikingFile</a>'
                "</article></html>"
            ),
            raise_for_status=lambda: None,
        )
        session = MagicMock()
        session.get.side_effect = [initial, challenge]
        session.post.return_value = final

        with (
            patch("cloudscraper_turnstile.create_scraper", return_value=session),
            patch.object(Config, "PEAK_API_KEY", "test-key"),
            patch.object(Config, "next_proxy", return_value="http://proxy"),
        ):
            result = await gettolink(
                "https://get-to.link/movie/?id=abc&b=1&x=2"
            )

        self.assertIn("Movie", result)
        self.assertIn("https://send.now/abc", result)
        self.assertIn("https://vikingfile.com/f/xyz", result)
        session.get.assert_any_call(
            "https://get-to.link/cdn-cgi/content?id=test",
            headers={"Referer": "https://get-to.link/movie/?id=abc&b=1&x=2"},
            timeout=90,
        )
        session.post.assert_called_once()


class TestJust2EarnResolver(unittest.IsolatedAsyncioTestCase):
    async def test_submits_go_link_form_and_returns_destination(self):
        url = "https://just2earn.com/UyBG57VN"
        page = SimpleNamespace(
            url=url,
            status_code=200,
            text=(
                '<form id="go-link" action="/links/go">'
                '<input name="_method" value="POST">'
                '<input name="_csrfToken" value="csrf">'
                "</form>"
            ),
        )
        response = SimpleNamespace(
            content=b'{"status":"success","url":"https://example.org/final"}'
        )

        with (
            patch("VexoraBypassBot.bypass.ddl.cf.get", new=AsyncMock(return_value=page)),
            patch(
                "VexoraBypassBot.bypass.ddl.cf.post",
                new=AsyncMock(return_value=response),
            ) as post,
        ):
            result = await just2earn(url)

        self.assertEqual(result, "https://example.org/final")
        post.assert_awaited_once()
        self.assertEqual(
            post.await_args.args[0],
            "https://just2earn.com/links/go",
        )
        self.assertEqual(
            post.await_args.kwargs["data"],
            {"_method": "POST", "_csrfToken": "csrf"},
        )

    async def test_reports_cloudflare_block(self):
        with (
            patch(
                "VexoraBypassBot.bypass.ddl.cf.get",
                new=AsyncMock(side_effect=NetworkCloudflareBlock("blocked")),
            ),
            self.assertRaisesRegex(DDLException, "page request failed"),
        ):
            await just2earn("https://just2earn.com/UyBG57VN")


class TestGDShareResolver(unittest.IsolatedAsyncioTestCase):
    """gcloud() / gdshare() — instant-AJAX download resolver."""

    def _make_page_resp(self, signed_url: str, csrf_cookie: str = "testcsrf") -> SimpleNamespace:
        """Minimal download-page response."""
        cookies: dict = {"csrftoken": csrf_cookie}
        return SimpleNamespace(
            status_code=200,
            url=signed_url,
            text="<html></html>",
            cookies=cookies,
        )

    def _make_gen_resp(self, instant_url: str, csrf: str = "htmxcsrf") -> SimpleNamespace:
        html = (
            f'<a href="{instant_url}" id="instant-download-link">Instant</a>'
            f"<script>var CSRF = '{csrf}';</script>"
        )
        return SimpleNamespace(status_code=200, text=html)

    def _make_ajax_resp(self, download_url: str) -> SimpleNamespace:
        import json

        return SimpleNamespace(
            status_code=200,
            text=json.dumps({"success": True, "download_url": download_url}),
            json=lambda: {"success": True, "download_url": download_url},
        )

    async def test_resolves_direct_download_via_instant_ajax(self):
        source = "https://gdshare.top/download/file-id"
        signed_url = "https://gcloud.cyou/download/signed-token/"
        instant_url = "https://gdshare.top/instant/abc123"
        direct_url = "https://video-downloads.googleusercontent.com/ABCDEF"

        page_resp = self._make_page_resp(signed_url)
        gen_resp = self._make_gen_resp(instant_url)
        ajax_resp = self._make_ajax_resp(direct_url)

        with patch(
            "VexoraBypassBot.bypass.ddl.http.get",
            new=AsyncMock(side_effect=[page_resp, gen_resp, ajax_resp]),
        ):
            result = await gcloud(source)

        self.assertEqual(result, direct_url)

    async def test_falls_back_to_filepress_when_no_instant_link(self):
        """When generate-links has no instant href, FilePress is tried."""
        import json

        source = "https://gcloud.cyou/download/signed-token/"
        signed_url = "https://gcloud.cyou/download/signed-token/"
        fp_url = "https://filebee.xyz/file/abc"

        page_resp = self._make_page_resp(signed_url)
        # generate-links with no instant href
        gen_resp = SimpleNamespace(status_code=200, text="<div>no instant here</div>")
        fp_resp = SimpleNamespace(
            status_code=200,
            json=lambda: {"success": True, "download_url": fp_url},
        )

        with patch(
            "VexoraBypassBot.bypass.ddl.http.get",
            new=AsyncMock(side_effect=[page_resp, gen_resp]),
        ), patch(
            "VexoraBypassBot.bypass.ddl.http.post",
            new=AsyncMock(return_value=fp_resp),
        ):
            result = await gcloud(source)

        self.assertEqual(result, fp_url)

    async def test_raises_on_expired_file(self):
        source = "https://gdshare.top/download/expired-id"
        page_resp = SimpleNamespace(status_code=404, url=source)

        with patch(
            "VexoraBypassBot.bypass.ddl.http.get",
            new=AsyncMock(return_value=page_resp),
        ), self.assertRaisesRegex(DDLException, "not found|expired"):
            await gcloud(source)

    async def test_gdshare_alias_resolves_same_as_gcloud(self):
        """gdshare is an alias for gcloud — both names work."""
        self.assertIs(gdshare, gcloud)


class TestHindiAnimesZoneResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_quality_groups_from_already_verified_page(self):
        url = "https://002.hindianimeszone.com/download1.php?code=abc&q"
        page = SimpleNamespace(
            url=url,
            text=(
                "<title>abc</title>"
                '<article class="quality-card">'
                '<div class="quality-title">480p x264</div>'
                '<a class="server-btn" data-label="GDShare" '
                'href="https://gdshare.top/download/480">Open</a>'
                '<a class="server-btn" data-label="FilePress" '
                'href="https://filebee.xyz/file/480">Open</a>'
                "</article>"
                '<article class="quality-card">'
                '<div class="quality-title">720p x265</div>'
                '<a class="server-btn" data-label="Drivecloud" '
                'href="https://drivecloud.cc/file/720">Open</a>'
                "</article>"
            ),
            raise_for_status=lambda: None,
        )
        session = MagicMock()
        session.get.return_value = page

        with (
            patch("requests.Session", return_value=session),
            patch.object(Config, "PEAK_API_KEY", "test-key"),
            patch.object(Config, "next_proxy", return_value="http://proxy"),
        ):
            result = await hindianimeszone(url)

        self.assertIn("<b>Quality: 480p x264</b>", result)
        self.assertIn("<b>Quality: 720p x265</b>", result)
        self.assertIn(
            '<b><a href="https://gdshare.top/download/480">GDShare</a></b>',
            result,
        )
        self.assertIn(
            '<b><a href="https://drivecloud.cc/file/720">Drivecloud</a></b>',
            result,
        )
        self.assertIn(
            '<b><a href="https://gdshare.top/download/480">GDShare</a></b> | '
            '<b><a href="https://filebee.xyz/file/480">FilePress</a></b>',
            result,
        )
        session.post.assert_not_called()
        session.close.assert_called_once()

    async def test_solves_turnstile_and_extracts_server_mirrors(self):
        page = SimpleNamespace(
            url="https://002.hindianimeszone.com/download1.php?code=abc&q=480p",
            text=(
                '<form id="captchaForm" method="POST">'
                '<input name="code" value="abc">'
                '<input name="q" value="480p">'
                '<div class="cf-turnstile" data-sitekey="site-key"></div>'
                "</form>"
            ),
            raise_for_status=lambda: None,
        )
        solved = SimpleNamespace(
            json=lambda: {"success": True, "data": {"token": "turnstile-token"}},
            raise_for_status=lambda: None,
        )
        result_page = SimpleNamespace(
            url=page.url,
            text=(
                "<title>abc</title><h1>Download Page</h1>"
                '<article class="quality-card"><div class="quality-title">480p</div>'
                '<div class="server-list">'
                '<a class="server-btn" data-label="GDShare" '
                'href="https://gdshare.top/download/file">Open</a>'
                '<a class="server-btn" data-label="FilePress" '
                'href="https://filebee.xyz/file/id">Open</a></div></article>'
                '<article class="quality-card"><div class="quality-title">720p</div>'
                '<div class="server-list">'
                '<a class="server-btn" data-label="Drivecloud" '
                'href="https://drivecloud.cc/file/id">Open</a>'
                "</div></article>"
            ),
            raise_for_status=lambda: None,
        )
        session = MagicMock()
        session.get.return_value = page
        session.post.side_effect = [solved, result_page]

        with (
            patch("requests.Session", return_value=session),
            patch.object(Config, "PEAK_API_KEY", "test-key"),
            patch.object(Config, "next_proxy", return_value="http://proxy"),
        ):
            result = await hindianimeszone(page.url)

        self.assertIn("Download Page", result)
        self.assertIn("<b>Quality: 480p</b>", result)
        self.assertIn("<b>Quality: 720p</b>", result)
        self.assertIn("https://gdshare.top/download/file", result)
        self.assertIn("https://filebee.xyz/file/id", result)
        self.assertIn("https://drivecloud.cc/file/id", result)
        self.assertIn(
            '<b><a href="https://gdshare.top/download/file">GDShare</a></b> | '
            '<b><a href="https://filebee.xyz/file/id">FilePress</a></b>',
            result,
        )
        self.assertEqual(session.proxies.update.call_args.args[0]["https"], "http://proxy")
        self.assertEqual(session.post.call_args_list[0].kwargs["json"]["sitekey"], "site-key")
        self.assertEqual(
            session.post.call_args_list[1].kwargs["data"],
            {
                "code": "abc",
                "q": "480p",
                "cf-turnstile-response": "turnstile-token",
            },
        )

    async def test_requires_turnstile_key_and_proxy(self):
        with (
            patch.object(Config, "PEAK_API_KEY", ""),
            self.assertRaisesRegex(DDLException, "PEAK_API_KEY"),
        ):
            await hindianimeszone(
                "https://002.hindianimeszone.com/download1.php?code=abc"
            )

        with (
            patch.object(Config, "PEAK_API_KEY", "test-key"),
            patch.object(Config, "next_proxy", return_value=None),
            self.assertRaisesRegex(DDLException, "configured proxy"),
        ):
            await hindianimeszone(
                "https://002.hindianimeszone.com/download1.php?code=abc"
            )

    async def test_retries_page_without_turnstile_form_with_another_proxy(self):
        url = "https://002.hindianimeszone.com/download1.php?code=abc&q=480p"
        blocked_page = SimpleNamespace(
            url=url,
            text="<title>Temporary verification error</title><p>Try again</p>",
            raise_for_status=lambda: None,
        )
        captcha_page = SimpleNamespace(
            url=url,
            text=(
                '<form id="captchaForm">'
                '<input name="code" value="abc">'
                '<input name="q" value="480p">'
                '</form><div class="cf-turnstile" data-sitekey="site-key"></div>'
            ),
            raise_for_status=lambda: None,
        )
        solved = SimpleNamespace(
            json=lambda: {"success": True, "data": {"token": "token"}},
            raise_for_status=lambda: None,
        )
        mirrors = SimpleNamespace(
            url=url,
            text=(
                '<a class="server-btn" data-label="GDShare" '
                'href="https://gdshare.top/download/file">Open</a>'
            ),
            raise_for_status=lambda: None,
        )
        first_session = MagicMock()
        first_session.get.return_value = blocked_page
        second_session = MagicMock()
        second_session.get.return_value = captcha_page
        second_session.post.side_effect = [solved, mirrors]

        with (
            patch(
                "requests.Session", side_effect=[first_session, second_session]
            ),
            patch.object(Config, "PEAK_API_KEY", "test-key"),
            patch.object(
                Config, "next_proxy", side_effect=["http://proxy-1", "http://proxy-2"]
            ) as next_proxy,
        ):
            result = await hindianimeszone(url)

        self.assertIn("https://gdshare.top/download/file", result)
        self.assertEqual(next_proxy.call_count, 2)
        first_session.close.assert_called_once()
        second_session.close.assert_called_once()


class TestMovies4uResolver(unittest.IsolatedAsyncioTestCase):
    async def test_preserves_quality_and_language_groups(self):
        response = SimpleNamespace(
            status_code=200,
            text=(
                "<html><head><title>Example Film | Movies4u</title></head><body>"
                "<article><h2>Download Links</h2>"
                "<h4>Hindi + English | 480p</h4>"
                '<a href="https://dummy.example/hindi-480">Download Links</a>'
                "<h4>English | 720p</h4>"
                '<a href="https://dummy.example/english-720">Download Links</a>'
                "</article></body></html>"
            ),
        )
        with patch(
            "VexoraBypassBot.bypass.scrapers.movies4u.cf.get",
            new=AsyncMock(return_value=response),
        ) as get:
            result = await movies4u("https://new12.movies4u.garden/movie/example")

        self.assertIn("<b>Hindi + English | 480p</b>", result)
        self.assertIn("<b>English | 720p</b>", result)
        self.assertIn("https://dummy.example/hindi-480", result)
        self.assertIn("https://dummy.example/english-720", result)
        get.assert_awaited_once()


class TestM4ULinksResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_external_download_links(self):
        response = SimpleNamespace(
            status_code=200,
            text=(
                "<html><head><title>Dummy Movie – Movies4u</title></head><body>"
                '<a href="https://dummy-links.example/one">Server One</a>'
                '<a href="https://dummy-links.example/two">Server Two</a>'
                "</body></html>"
            ),
        )
        with patch(
            "VexoraBypassBot.bypass.scrapers.m4ulinks.cf.get",
            new=AsyncMock(return_value=response),
        ):
            result = await m4ulinks("https://ddl.dudux.lol/")

        self.assertIn("<b>🎬 Dummy Movie</b>", result)
        self.assertIn("https://dummy-links.example/one", result)
        self.assertIn("https://dummy-links.example/two", result)


class TestExtraFlixResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_linkshub_drivehub_mirrors(self):
        def response(html):
            return SimpleNamespace(text=html, status_code=200)

        movie_page = """
        <title>Ten Hours (2025) - Extraflix</title>
        <a href="https://links.linkshub.fun/view/480">Download Link</a>
        <a href="https://links.linkshub.fun/view/720">Download Link</a>
        """
        mirror_page_480 = """
        <title>Ten.Hours.480p.mkv - 353 MB</title>
        <a href="https://new1.drivehub.dad/file/3629460">1</a>
        <a href="https://hubdrive.pics/file/1906381367">2</a>
        """
        mirror_page_720 = """
        <title>Ten.Hours.720p.mkv - 724 MB</title>
        <a href="https://new1.drivehub.dad/file/2387617">1</a>
        """

        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            side_effect=[
                response(movie_page),
                response(mirror_page_480),
                response(mirror_page_720),
            ],
        ):
            result = await extraflix(
                "https://e8.extraflix.mobi/ten-hours-2025-hindi-tamil/"
            )

        self.assertIn("Ten.Hours.480p.mkv", result)
        self.assertIn("https://new1.drivehub.dad/file/3629460", result)
        self.assertIn("https://hubdrive.pics/file/1906381367", result)
        self.assertIn("https://new1.drivehub.dad/file/2387617", result)


class TestBollyflixResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_grouped_ddl_links(self):
        page = """
        <title>Naruto Shippuden - Bollyflix</title>
        <article>
          <h3>480p Quality</h3>
          <a href="https://hubcloud.one/file/480">HubCloud</a>
          <h3>720p Quality</h3>
          <a href="https://new1.drivehub.dad/file/720">DriveHub</a>
          <h3>1080p Quality</h3>
          <a href="https://gdflix.dev/file/1080">GDFlix</a>
          <a href="https://ads.example/skip">Ad</a>
        </article>
        """
        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            return_value=SimpleNamespace(text=page, status_code=200),
        ):
            result = await bollyflix(
                "https://new.bollyflix.gd/naruto-shippuden-multi-audio-hindi-english-japanese-malayalam-tamil-web-series/"
            )

        self.assertIn("480p Quality", result)
        self.assertIn("https://hubcloud.one/file/480", result)
        self.assertIn("https://new1.drivehub.dad/file/720", result)
        self.assertIn("https://gdflix.dev/file/1080", result)
        self.assertNotIn("ads.example", result)


class TestHDWebMoviesResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_quality_and_drive_pack_episode_links(self):
        page = """
        <title>Politricks Series - HDWebMovies</title>
        <article>
          <a href="https://tmbcloud.dev/download/FO6UBD">DOWNLOAD 480p</a>
          <a href="https://tmbcloud.dev/drivepacks.php?code=80628A">DOWNLOAD 480p</a>
        </article>
        """
        pack_page = """
        <a href="https://tmbcloud.lol/download/RFBECQ">Episode 1</a>
        <a href="https://tmbcloud.lol/download/O3NDY5">Episode 2</a>
        """
        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            side_effect=[
                SimpleNamespace(text=page, status_code=200),
                SimpleNamespace(text=pack_page, status_code=200),
            ],
        ):
            result = await hdwebmovies(
                "https://ww4.hdwebmovies.live/movies/politricks-series-all-episodes-download-watch-online-fridaay-web-dl/"
            )

        self.assertIn("https://tmbcloud.dev/download/FO6UBD", result)
        self.assertIn("https://tmbcloud.lol/download/RFBECQ", result)
        self.assertIn("https://tmbcloud.lol/download/O3NDY5", result)


class TestFilmyFlyResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_linkmake_filesdl_links(self):
        filmy_page = """
        <title>Spider-Man - Brand New Day - FilmyFly</title>
        <a href="https://linkmake.in/view/DllvWnY0bA">Download</a>
        """
        linkmake_page = """
        <a href="https://new1.filesdl.in/cloud/YVp3eilODM">Download 510Mb {480p-HEVC}</a>
        <a href="https://new1.filesdl.in/drive/bpBOXHLg26">Download 1.1Gb {720p-HEVC 10bit}</a>
        <a href="https://ads.example/skip">Ad</a>
        """
        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            side_effect=[
                SimpleNamespace(text=filmy_page, status_code=200),
                SimpleNamespace(text=linkmake_page, status_code=200),
            ],
        ):
            result = await filmyfly(
                "https://filmyfly.army/movie/7449/SpiderMan-Brand-New-Day-2026-Hindi-English-Dual-Audio-MCU-Hollywood-Movie-HD-ESub.html"
            )

        self.assertIn("https://new1.filesdl.in/cloud/YVp3eilODM", result)
        self.assertIn("https://new1.filesdl.in/drive/bpBOXHLg26", result)
        self.assertNotIn("ads.example", result)

    async def test_filmyfiy_uses_same_linkmake_flow(self):
        def response(html):
            return SimpleNamespace(text=html, status_code=200)

        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            side_effect=[
                response(
                    '<title>Pechi 2024 - FilmyFiy</title>'
                    '<a href="https://linkmake.in/view/filmyfiy-test">Download</a>'
                ),
                response(
                    '<a href="https://new1.filesdl.in/cloud/pechi480">480p</a>'
                ),
            ],
        ):
            result = await filmyfly(
                "https://www.filmyfiy.mov/page-download/5620/"
                "Pechi-2024-Hindi-Tamil-Dual-Audio-UnCut-South-Movie-HD-ESub.html"
            )

        self.assertIn("https://new1.filesdl.in/cloud/pechi480", result)

    async def test_filmycab_uses_same_linkmake_flow(self):
        with patch(
            "VexoraBypassBot.bypass.scrape.cf.get",
            side_effect=[
                SimpleNamespace(
                    text=(
                        "<title>Dil Dhadak Dhadak - FilmyCab</title>"
                        '<a href="https://linkmake.in/view/filmycab-test">Download</a>'
                    ),
                    status_code=200,
                ),
                SimpleNamespace(
                    text=(
                        '<a href="https://new1.filesdl.in/cloud/dil-dhadak">'
                        "480p</a>"
                    ),
                    status_code=200,
                ),
            ],
        ):
            result = await filmyfly(
                "https://filmycab.fyi/page-download/4755/"
                "Dil-Dhadak-Dhadak-Padi-Padi-Leche-Manasu-2018-Dual-Audio-"
                "Hindi-Telugu-Full-Movie-HD-ESub.html"
            )

        self.assertIn("https://new1.filesdl.in/cloud/dil-dhadak", result)


class TestXDMovieResolver(unittest.IsolatedAsyncioTestCase):
    async def test_uses_peak_turnstile_client_for_downstream(self):
        response = SimpleNamespace(
            headers={"location": "https://latestnewsonline.sbs/r/yzQf2hDt"}
        )
        solved = SimpleNamespace(
            url="https://cdn.example/video.mp4",
            status_code=200,
            text="video response",
        )
        with (
            patch("VexoraBypassBot.bypass.ddl.cf.get", return_value=response),
            patch("VexoraBypassBot.bypass.ddl.Config.PEAK_API_KEY", "pk_test"),
            patch(
                "VexoraBypassBot.bypass.ddl.Config.next_proxy",
                return_value="http://proxy.example:8080",
            ),
            patch("VexoraBypassBot.bypass.ddl.ts.get", return_value=solved) as peak_get,
        ):
            result = await xdmovies(
                "https://link.xdmovies.wtf/download/ADPZ7A-ND73oxfKxV9oez6RuXq2K5PxdScbt1jCPS9I"
            )

        self.assertEqual(result, "https://cdn.example/video.mp4")
        peak_get.assert_awaited_once_with(
            "https://latestnewsonline.sbs/r/yzQf2hDt",
            allow_redirects=True,
            proxy="http://proxy.example:8080",
        )

    async def test_reports_downstream_cloudflare_block(self):
        response = SimpleNamespace(
            headers={"location": "https://latestnewsonline.sbs/r/yzQf2hDt"}
        )
        with (
            patch("VexoraBypassBot.bypass.ddl.cf.get", return_value=response),
            patch("VexoraBypassBot.bypass.ddl.Config.PEAK_API_KEY", ""),
            self.assertRaisesRegex(
                DDLException,
                "requires PEAK_API_KEY",
            ),
        ):
            await xdmovies(
                "https://link.xdmovies.wtf/download/ADPZ7A-ND73oxfKxV9oez6RuXq2K5PxdScbt1jCPS9I"
            )


class TestBuzzheavierResolver(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_hx_redirect(self):
        response = SimpleNamespace(
            headers={
                "Hx-Redirect": (
                    "https://cdn.buzzheavier.example/file.zip"
                )
            }
        )
        with patch(
            "VexoraBypassBot.bypass.ddl.http.get",
            return_value=response,
        ) as get:
            result = await buzzheavier("https://buzzheavier.com/9rn6r01g0vbf")

        self.assertEqual(result, "https://cdn.buzzheavier.example/file.zip")
        get.assert_awaited_once()


class TestVikingFileResolver(unittest.IsolatedAsyncioTestCase):
    async def test_solves_turnstile_and_extracts_link(self):
        class FakeResponse:
            url = "https://vik1ngfile.site/f/jYsngeyFfb"
            text = "sitekey: '0x4AAAAAAAgbsMNBuk2d3Qp6'"

            def raise_for_status(self):
                return None

            def json(self):
                return {"link": "https://cdn.example/file.zip"}

        class FakeSession:
            def __init__(self):
                self.proxies = {}
                self.headers = {}
                self.calls = 0

            def get(self, url, timeout):
                return FakeResponse()

            def post(self, url, **kwargs):
                self.calls += 1
                response = FakeResponse()
                if self.calls == 1:
                    response.json = lambda: {
                        "success": True,
                        "data": {"token": "turnstile-token"},
                    }
                return response

        with (
            patch("VexoraBypassBot.bypass.ddl.Config.PEAK_API_KEY", "pk_test"),
            patch(
                "VexoraBypassBot.bypass.ddl.Config.next_proxy",
                return_value="http://proxy.example:8080",
            ),
            patch("VexoraBypassBot.bypass.hosters.vikingfile.Session", FakeSession),
        ):
            result = await vikingfile("https://vikingfile.com/f/jYsngeyFfb")

        self.assertEqual(result, "https://cdn.example/file.zip")


class TestExtraLinkResolver(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_session_bound_wk_redirect(self):
        class FakeResponse:
            def __init__(self, page_url, headers=None):
                self.url = page_url
                self.headers = headers or {}

            def raise_for_status(self):
                return None

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.calls = []

            def get(self, request_url, **kwargs):
                self.calls.append((request_url, kwargs))
                if len(self.calls) == 1:
                    return FakeResponse(
                        "https://extralink.cc/download/?id=server-id"
                    )
                return FakeResponse(
                    "https://extralink.cc/wk/server-id",
                    {"Location": "https://cdn.example/file.zip"},
                )

        with patch("VexoraBypassBot.bypass.hosters.extralink.Session", FakeSession):
            result = await extralink(
                "https://extralink.cc/file/AbuODpxJSw0n37q"
            )

        self.assertEqual(result, "https://cdn.example/file.zip")


class TestLinkshubResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_drivehub_mirrors(self):
        response = SimpleNamespace(
            text="""
            <title>Reacher.S04.zip - 11.82 GB</title>
            <a href="https://new1.drivehub.dad/file/2914761">DriveHub</a>
            <a href="https://hubdrive.pics/file/5389514508">HubDrive</a>
            """
        )
        with patch("VexoraBypassBot.bypass.scrape.cf.get", return_value=response):
            result = await linkshub(
                "https://links.linkshub.fun/view/1N6DOzQEHb"
            )

        self.assertIn("https://new1.drivehub.dad/file/2914761", result)
        self.assertIn("https://hubdrive.pics/file/5389514508", result)


class TestKatLinksResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_download_mirrors(self):
        response = SimpleNamespace(
            text="""
            <article>
              <h1 class="entry-title">Blossom (Season 1) 480p Pack</h1>
              <a href="https://send.now/3ls5sfv49ao">Cloud [Send]</a>
              <a href="https://gdflix.dev/file/kr1LAa7Z2f4bjOr">G-Drive [Gdflix]</a>
              <a href="https://filebee.xyz/file/69e0c679426bf3dc7a3f2bfc">G-Drive [Filepress]</a>
              <a href="https://gkyfilehost.site/file/5856144411">G-Drive [Gkyfilehost]</a>
            </article>
            """
        )
        with patch("VexoraBypassBot.bypass.scrape.cf.get", return_value=response):
            result = await katlinks("https://katlinks.in/archives/80838")

        self.assertIn("https://send.now/3ls5sfv49ao", result)
        self.assertIn("https://gdflix.dev/file/kr1LAa7Z2f4bjOr", result)
        self.assertIn("https://filebee.xyz/file/69e0c679426bf3dc7a3f2bfc", result)
        self.assertIn("https://gkyfilehost.site/file/5856144411", result)


class TestHubCDNResolver(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_encoded_r2_destination(self):
        response = SimpleNamespace(
            text=(
                'var reurl = "https://inventoryidea.com/?r='
                'aHR0cHM6Ly9odWJjZG4uY2x1Yi9kbC8/bGluaz1odHRwczovL3B1Yi1jMGJjN2Q2OGJlMTY0NDA1ODk0NDY4YWFlOTVjZmY4Zi5yMi5kZXYvZjVmOWYxMGIwNjgzNzVhMDYwYTU5ZDkzOTM2ZjQyYmY=";'
            )
        )
        with patch("VexoraBypassBot.bypass.ddl.cf.get", return_value=response):
            result = await hubcdn(
                "https://hubcdn.club/file/8FkCRe2AAUFgEb8VJgntdxW7V"
            )

        self.assertEqual(
            result,
            "https://pub-c0bc7d68be164405894468aae95cff8f.r2.dev/"
            "f5f9f10b068375a060a59d93936f42bf",
        )


class TestVCloudResolver(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_double_encoded_token_to_r2(self):
        import base64

        token_url = "https://vcloud.beer/-cowx63waadr3xw?token=abc"
        encoded = base64.b64encode(
            base64.b64encode(token_url.encode())
        ).decode()
        first = SimpleNamespace(
            text=f"var url = atob(atob('{encoded}'));"
        )
        second = SimpleNamespace(
            text=(
                '<a href="https://pub.example.r2.dev/file?token=abc">'
                "Download</a>"
            )
        )
        with patch(
            "VexoraBypassBot.bypass.ddl.cf.get",
            side_effect=[first, second],
        ):
            result = await vcloud("https://vcloud.fit/-cowx63waadr3xw")

        self.assertEqual(
            result,
            "https://pub.example.r2.dev/file?token=abc",
        )


if __name__ == "__main__":
    unittest.main()
