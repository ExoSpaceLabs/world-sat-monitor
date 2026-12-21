"""Browser-based UI smoke tests for the production Compose stack."""
from __future__ import annotations

import os
import json
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import unittest

from io import BytesIO
import re
import uuid
from urllib.parse import urlsplit, parse_qs

from PIL import Image, ImageChops, ImageDraw, ImageStat


def sample_tile(street=False):
    image = Image.new("RGB", (256, 256), (180, 190, 200) if street else (27, 73, 100))
    draw = ImageDraw.Draw(image)
    draw.polygon([(23, 21), (162, 6), (197, 35), (176, 90), (226, 141),
                  (168, 185), (148, 250), (77, 227), (39, 153), (63, 98)],
                 fill=(220, 192, 128) if street else (90, 147, 112))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


DARK_TILE = sample_tile()
STREET_TILE = sample_tile(street=True)


def pixel_difference(first, second):
    a = Image.open(BytesIO(first)).convert("RGB")
    b = Image.open(BytesIO(second)).convert("RGB")
    if a.size != b.size:
        raise AssertionError("Screenshot dimensions differ")
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3

def centre_pixel_difference(first, second):
    """Compare only the Earth-centre ROI, excluding Settings and other chrome."""
    a = Image.open(BytesIO(first)).convert("RGB")
    b = Image.open(BytesIO(second)).convert("RGB")
    if a.size != b.size:
        raise AssertionError("Screenshot dimensions differ")
    width, height = a.size
    roi = (
        width * 2 // 5, height * 2 // 5,
        width * 3 // 5, height * 3 // 5,
    )
    return sum(ImageStat.Stat(ImageChops.difference(
        a.crop(roi), b.crop(roi))).mean) / 3


from playwright.sync_api import sync_playwright, expect
from visual_fixture import DRAW_PROBE, colour_pixels, centre, require_contact_pixels, require_track_pixels

BASE_URL = os.getenv("WORLDSAT_UI_BASE_URL", "http://localhost:3000").rstrip("/")
TARGET = os.getenv("WORLDSAT_UI_TARGET", "compose").lower()
if TARGET not in {"compose", "sites"}:
    raise ValueError("WORLDSAT_UI_TARGET must be 'compose' or 'sites'")
if TARGET == "sites" and not BASE_URL.startswith("https://"):
    raise ValueError("Hosted Sites tests require an explicit HTTPS WORLDSAT_UI_BASE_URL")
TRACE_MODE = os.getenv("WORLDSAT_UI_TRACE", "light")
if TRACE_MODE not in {"light", "full", "off"}:
    raise ValueError("WORLDSAT_UI_TRACE must be light, full or off")
ARTIFACTS = Path("ui-artifacts")
ARTIFACTS.mkdir(exist_ok=True)


class BrowserSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.browser = cls.driver.chromium.launch(
            headless=True,
            args=['--use-gl=angle', '--use-angle=swiftshader',
                  '--enable-unsafe-swiftshader', '--enable-webgl'],
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.driver.stop()

    def setUp(self):
        mobile = self._testMethodName.startswith("test_ui_011_mobile")
        self.context = self.browser.new_context(
            viewport={"width": 390, "height": 844} if mobile else {"width": 1280, "height": 800},
            device_scale_factor=1, timezone_id="UTC", reduced_motion="reduce",
            is_mobile=mobile, has_touch=mobile,
        )
        self.addCleanup(self.context.close)
        self.page_errors = []
        self.console_errors = []
        self.unexpected_api_errors = []
        self.expected_api_errors = set()
        self.tiles_seen = []
        self.context.on("page", self._observe_page)
        self.context.add_init_script("""
          window.addEventListener('webglcontextlost', () => {
            console.error('WORLDSAT_TEST_WEBGL_CONTEXT_LOST');
          }, true);
        """)
        self.page = self.context.new_page()
        # Compose CI owns a disposable database and can reset shared settings.
        # Sites has no settings/reset endpoint: each browser context instead
        # starts with a new isolated guest cookie and default D1 state.
        if TARGET == "compose":
            reset = self.context.request.post(BASE_URL + "/api/v1/settings/reset")
            if not reset.ok:
                raise AssertionError(f"Fixture settings reset failed: HTTP {reset.status}")
        if TRACE_MODE != "off":
            self.context.tracing.start(screenshots=TRACE_MODE == "full", snapshots=True,
                                       sources=TRACE_MODE == "full")
        for pattern in (r"^https://services\.arcgisonline\.com/",
                        r"^https://server\.arcgisonline\.com/",
                        r"^https://tile\.openstreetmap\.org/"):
            self.context.route(re.compile(pattern), self._serve_tile)

    def _observe_page(self, page):
        page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        page.on("console", lambda message: self.console_errors.append(message.text)
                if message.type == "error" else None)
        page.on("response", self._observe_api_response)

    def _observe_api_response(self, response):
        path = urlsplit(response.url).path
        if not response.url.startswith(BASE_URL + "/api/v1/") or response.status < 500:
            return
        key = (response.request.method, path, response.status)
        if key not in self.expected_api_errors:
            self.unexpected_api_errors.append(f"{response.status} {response.request.method} {response.url}")

    def _serve_tile(self, route):
        url = route.request.url
        self.tiles_seen.append(url)
        route.fulfill(status=200, content_type="image/png",
                      body=STREET_TILE if "openstreetmap.org" in url else DARK_TILE)

    def tearDown(self):
        try:
            if not self.page.is_closed():
                self.page.screenshot(path=str(ARTIFACTS / (self._testMethodName + ".png")))
        finally:
            try:
                if TRACE_MODE != "off":
                    self.context.tracing.stop(
                        path=str(ARTIFACTS / (self._testMethodName + "-trace.zip")))
            finally:
                self.context.close()
        (ARTIFACTS / (self._testMethodName + "-console.txt")).write_text(
            "\n".join(self.console_errors + self.page_errors + self.unexpected_api_errors),
            encoding="utf-8",
        )
        self.assertFalse(any("WORLDSAT_TEST_WEBGL_CONTEXT_LOST" in x for x in self.console_errors),
                         "Browser WebGL context lost")
        self.assertEqual(self.page_errors, [], "Uncaught browser JavaScript errors")
        self.assertEqual(self.unexpected_api_errors, [], "Unexpected API HTTP 5xx responses")

    def _open(self):
        self.page.goto(BASE_URL, wait_until="domcontentloaded")
        status = self.page.locator("footer")
        expect(status).to_contain_text("API ONLINE", timeout=45000)
        expect(status).to_contain_text("MAP READY", timeout=45000)
        canvas = self.page.locator("[data-layer='globe-map'] canvas.maplibregl-canvas")
        expect(canvas).to_be_visible()
        self.assertTrue(canvas.evaluate(
            "(canvas) => Boolean(canvas.getContext('webgl2')) && !canvas.getContext('webgl2').isContextLost() && canvas.width > 0"
        ), "MapLibre WebGL2 rendering canvas is missing")
        return canvas

    def _settings(self, tab="MAP"):
        trigger = self.page.get_by_role("button", name="Open settings", exact=True)
        if trigger.get_attribute("aria-expanded") != "true":
            trigger.click()
        expect(trigger).to_have_attribute("aria-expanded", "true")
        shell = self.page.get_by_label("Application settings", exact=True)
        shell.get_by_role("tab", name=tab, exact=True).click()
        panel = self.page.get_by_label({"MAP":"Map settings", "ORBITAL":"Object settings", "GROUND STATIONS":"Ground station settings"}[tab], exact=True)
        expect(panel).to_be_visible()
        return panel

    def _gs_manager(self):
        trigger = self.page.get_by_role("button", name="Open object manager")
        if trigger.get_attribute("aria-expanded") != "true":
            trigger.click()
        manager = self.page.get_by_label("Object management")
        manager.get_by_role("tab", name="GROUND STATIONS", exact=True).click()
        panel = self.page.get_by_label("Ground station management", exact=True)
        expect(panel).to_be_visible()
        return panel

    def _capture_globe(self, name):
        return self.page.locator("[data-layer='globe-map']").screenshot(
            path=str(ARTIFACTS / (self._testMethodName + "-" + name + ".png")),
            animations="disabled",
        )

    def test_ui_001_browser_boot_and_panel_clicks(self):
        canvas = self._open()
        self.assertGreater(canvas.bounding_box()["width"], 400)
        expect(self.page.get_by_role("button", name="Open settings", exact=True)).to_be_visible()
        self._capture_globe("initial")
        panel = self._settings()
        self.page.get_by_label("Application settings").get_by_role("button", name="Close settings").click()
        expect(panel).to_have_count(0)
        expect(self.page.get_by_role("button", name="Open settings", exact=True)).to_have_attribute(
            "aria-expanded", "false"
        )

    def test_ui_003_basemap_button_changes_rendered_pixels(self):
        self._open()
        panel = self._settings()
        expect(panel.get_by_role("button", name="THEMED", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        before = self._capture_globe("themed")
        with self.page.expect_response(
            lambda response: "tile.openstreetmap.org" in response.url
            and response.status == 200, timeout=30000,
        ):
            panel.get_by_role("button", name="STREET", exact=True).click()
        expect(panel.get_by_role("button", name="STREET", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        expect(self.page.locator("footer")).to_contain_text("MAP READY", timeout=30000)
        # Let raster opacity transition settle after actual tile receipt.
        self.page.wait_for_timeout(400)
        after = self._capture_globe("street")
        self.assertGreater(pixel_difference(before, after), 1.0,
                           "Basemap was selected, but rendered pixels were unchanged")

    def test_ui_004_005_shadow_opacity_changes_actual_globe_pixels(self):
        # At 00:00 UTC the initial Africa-facing viewport is on Earth's night side.
        self.page.clock.install(time=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc))
        self._open()
        panel = self._settings()
        environment = panel.get_by_role("switch", name=re.compile("SKY.*NIGHT SHADOW"))
        expect(environment).to_have_attribute("aria-checked", "true")
        panel.get_by_role("switch", name=re.compile("SCENE TELEMETRY")).click()
        telemetry = self.page.get_by_label("Scene debug telemetry")
        expect(
            telemetry.locator("dt", has_text="SHADOW RENDER")
            .locator("xpath=following-sibling::dd")
        ).to_have_text("READY", timeout=20000)
        triangles = telemetry.locator("dt", has_text="SHADOW MESH").locator(
            "xpath=following-sibling::dd"
        ).inner_text()
        self.assertGreater(int(re.search(r"\d+", triangles).group()), 0)
        opacity = panel.get_by_role("slider", name="Night shadow opacity")
        opacity.focus()
        opacity.press("Home")
        self.page.wait_for_timeout(300)
        no_shadow = self._capture_globe("shadow-zero")
        self.page.wait_for_timeout(300)
        no_shadow_repeat = self._capture_globe("shadow-zero-repeat")
        baseline_noise = pixel_difference(no_shadow, no_shadow_repeat)
        opacity.press("End")
        self.page.wait_for_timeout(300)
        full_shadow = self._capture_globe("shadow-full")
        shadow_effect = pixel_difference(no_shadow_repeat, full_shadow)
        print(f"Shadow comparison: baseline noise={baseline_noise:.3f}, effect={shadow_effect:.3f}")
        self.assertGreater(
            shadow_effect,
            max(1.5, baseline_noise * 3 + 0.5),
            "Shadow shader reported READY but opacity change did not exceed image baseline noise",
        )
        environment.click()
        expect(environment).to_have_attribute("aria-checked", "false")
        expect(self.page.locator("footer")).to_contain_text("ENVIRONMENT OFF")

    def test_ui_005b_equinox_night_is_dark_and_noon_is_sunlit(self):
        """Same camera, equinox noon/midnight: the visible hemisphere matters.

        Unlike the generic opacity-pixel test, this explicitly fails an
        inverted night mask or a shader that darkens the entire planet.
        """
        def centre_shadow_effect(instant, label):
            self.page.clock.install(time=datetime.fromisoformat(instant))
            self._open()
            panel = self._settings()
            opacity = panel.get_by_role("slider", name="Night shadow opacity")
            opacity.focus()
            opacity.press("Home")
            expect(panel.locator(".shadow-opacity output")).to_have_text("0%")
            self.page.wait_for_timeout(350)
            unshaded = self._capture_globe(label + "-zero")
            opacity.press("End")
            expect(panel.locator(".shadow-opacity output")).to_have_text("100%")
            self.page.wait_for_timeout(350)
            shaded = self._capture_globe(label + "-full")
            return centre_pixel_difference(unshaded, shaded)

        # Africa-centred INITIAL_VIEW (13E, 18N), same orientation and raster
        # tiles on both fresh loads. Noon and midnight are astronomical reference
        # states at the March equinox; no private map hooks are required.
        midday = centre_shadow_effect("2026-03-20T12:00:00+00:00", "equinox-noon")
        self.page.close()
        self.page = self.context.new_page()
        midnight = centre_shadow_effect("2026-03-20T00:00:00+00:00", "equinox-midnight")
        print(f"Terminator hemisphere ROI: noon={midday:.3f}, midnight={midnight:.3f}")
        self.assertGreater(midnight, 3.0,
                           "Night-side core must visibly darken")
        self.assertLess(midday, max(0.7, midnight * 0.25),
                        "Daylight core must remain mostly undarkened at equinox noon")

    def test_ui_007_manager_create_reload_delete(self):
        self._open()
        name = "UI-E2E-" + uuid.uuid4().hex[:8].upper()
        self.page.get_by_role("button", name="Open object manager").click()
        manager = self.page.get_by_label("Object management")
        expect(manager).to_be_visible()
        manager.get_by_role("textbox", name="Satellite name").fill(name)
        manager.get_by_role("button", name="ADD SATELLITE").click()
        row = manager.locator(".sat-manager-row").filter(has_text=name)
        expect(row).to_be_visible(timeout=20000)
        expect(row).to_contain_text("INACTIVE")
        self.page.reload(wait_until="domcontentloaded")
        expect(self.page.locator("footer")).to_contain_text("API ONLINE", timeout=45000)
        self.page.get_by_role("button", name="Open object manager").click()
        manager = self.page.get_by_label("Object management")
        row = manager.locator(".sat-manager-row").filter(has_text=name)
        expect(row).to_be_visible(timeout=15000)
        self.page.once("dialog", lambda dialog: dialog.accept())
        row.get_by_role("button", name="DEL").click()
        expect(row).to_have_count(0)

    def test_ui_006_reset_view_restores_camera_zoom(self):
        """Exercise actual wheel input and require a camera response and reset."""
        # Camera movement is asynchronous (MapLibre animation frames). Do
        # not install Playwright's virtual clock: that freezes or advances the
        # same timers driving wheel-zoom transitions on some browser versions.
        canvas = self._open()
        coordinates = self.page.locator(".coordinates")
        expect(coordinates).to_contain_text("Z1.4")
        # Close the docked Details overlay so it cannot intercept map input.
        details = self.page.get_by_role("button", name="Toggle display details")
        details.click()
        expect(details).to_have_attribute("aria-expanded", "false")
        canvas.hover(position={"x": 800, "y": 350})
        for _ in range(3):
            self.page.mouse.wheel(0, -600)
        self.page.wait_for_function(
            "() => { const match = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/); return match && Number(match[1]) >= 1.8; }",
            timeout=15000,
        )
        self.page.get_by_role("button", name="Reset globe camera").click()
        # INITIAL_VIEW.zoom = 1.35. The UI reports one decimal place, and
        # floating-point rounding around the 1.35 boundary can show 1.3 or
        # 1.4 after MapLibre's animated easing, depending on browser frames.
        # Both represent the same initial view at the display's precision.
        expect(coordinates).to_contain_text(re.compile(r"Z1[.][34]"), timeout=15000)
        expect(coordinates).to_contain_text("18.000° N", timeout=15000)

    def test_ui_008_group_creation_membership_display_and_cleanup(self):
        """Manager creation, membership, group display and deletion are end-to-end."""
        self._open()
        name = "UI-GROUP-" + uuid.uuid4().hex[:8].upper()
        self.page.get_by_role("button", name="Open object manager").click()
        manager = self.page.get_by_label("Object management")
        manager.get_by_role("tab", name="GROUPED").click()
        manager.get_by_role("textbox", name="New group name").fill(name)
        manager.locator(".manager-group-create").get_by_role("button", name="CREATE").click()
        entry = manager.locator(".manager-group-entry").filter(has_text=name)
        expect(entry).to_be_visible(timeout=20000)

        # Add the deterministic fixture, not a live CelesTrak object.
        candidates = entry.get_by_label("Add satellite to group")
        fixture = candidates.locator(".group-member-candidate").filter(has_text="WORLDSAT-01")
        expect(fixture).to_be_visible(timeout=15000)
        fixture.get_by_role("button", name="ADD").click()
        expect(entry.locator(".manager-group-expand")).to_contain_text("1 MEMBERS", timeout=20000)

        api_groups = self.context.request.get(BASE_URL + "/api/v1/groups")
        self.assertTrue(api_groups.ok)
        group = next((g for g in api_groups.json()["groups"] if g["name"] == name), None)
        self.assertIsNotNone(group, "Created group not found in backend")
        group_id = group["id"]
        try:
            manager.get_by_role("button", name="Close manager").click()
            self.page.get_by_role("group", name="Display mode").get_by_role("button", name="GROUP").click()
            listing = self.page.get_by_label("Group display list")
            display = listing.locator(".group-display-row").filter(has_text=name)
            expect(display).to_be_visible(timeout=15000)
            display.click()
            expect(display).to_have_attribute("aria-pressed", "true")
            expect(self.page.locator("footer")).to_contain_text("GROUP " + name + " DISPLAYED")
            expect(self.page.locator("footer")).to_contain_text("1/1 POSITIONS READY", timeout=30000)
            expect(self.page.get_by_label("Interactive rotating 3D Earth map")).to_be_visible()
            # AN-02: the batched Group query uses the same frozen UTC cursor.
            nav = self.page.get_by_role("navigation", name="Workspace", exact=True)
            nav.get_by_role("link", name="Analysis", exact=True).click()
            self.page.get_by_label("Timeline window", exact=True).select_option("1")
            self.page.get_by_role("button", name="Pause simulation", exact=True).click()
            expect(self.page.get_by_label("Orbital snapshot status", exact=True)).to_have_text("1/1 positions available", timeout=45000)
            slider = self.page.get_by_role("slider", name="Timeline UTC cursor", exact=True)
            with self.page.expect_request(lambda req: f"/api/v1/groups/{group_id}/positions?" in req.url, timeout=15000) as captured:
                slider.press("End")
            selected = self.page.get_by_label("Timeline cursor UTC", exact=True).inner_text()
            self.assertEqual(parse_qs(urlsplit(captured.value.url).query)["at"][0], selected)
            expect(self.page.get_by_label("Orbital snapshot status", exact=True)).to_have_text("1/1 positions available", timeout=45000)
            expect(self.page.locator("[data-simulation-utc]")).to_have_attribute("data-simulation-utc", selected)
            self.page.get_by_role("button", name="Current UTC", exact=True).click()
        finally:
            # API cleanup is acceptable in a test fixture; UI creation/display
            # and the group membership were explicitly validated above.
            deleted = self.context.request.delete(BASE_URL + f"/api/v1/groups/{group_id}")
            self.assertEqual(deleted.status, 204, "Fixture group cleanup failed")

    def test_ui_009_orbit_controls_persist_after_reload(self):
        self._open()
        settings = self._settings("ORBITAL")
        draw_path = settings.get_by_role("switch", name=re.compile("DRAW ORBIT PATH"))
        expect(draw_path).to_have_attribute("aria-checked", "true")
        draw_path.click()
        expect(draw_path).to_have_attribute("aria-checked", "false")
        expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED", timeout=15000)
        response = self.context.request.get(BASE_URL + "/api/v1/settings")
        self.assertTrue(response.ok)
        self.assertFalse(response.json()["orbit"]["path"]["enabled"])

        self.page.reload(wait_until="domcontentloaded")
        expect(self.page.locator("footer")).to_contain_text("API ONLINE", timeout=45000)
        settings = self._settings("ORBITAL")
        draw_path = settings.get_by_role("switch", name=re.compile("DRAW ORBIT PATH"))
        expect(draw_path).to_have_attribute("aria-checked", "false")
        draw_path.click()
        expect(draw_path).to_have_attribute("aria-checked", "true")
        expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED", timeout=15000)

    def test_ui_010_group_create_failure_is_visible_and_non_destructive(self):
        """A controlled API 503 should surface to the user, not fake a group."""
        self._open()
        name = "UI-FAILED-" + uuid.uuid4().hex[:8].upper()
        self.page.get_by_role("button", name="Open object manager").click()
        manager = self.page.get_by_label("Object management")
        manager.get_by_role("tab", name="GROUPED").click()

        def unavailable_group_create(route):
            if route.request.method == "POST":
                route.fulfill(status=503, content_type="application/json",
                              body='{"detail":"Simulated group service unavailable"}')
            else:
                route.continue_()

        self.expected_api_errors.add(("POST", "/api/v1/groups", 503))
        self.page.route(re.compile(r"/api/v1/groups(?:\?.*)?$"),
                        unavailable_group_create)
        manager.get_by_role("textbox", name="New group name").fill(name)
        manager.locator(".manager-group-create").get_by_role("button", name="CREATE").click()
        expect(manager.get_by_role("alert")).to_contain_text(
            "Simulated group service unavailable", timeout=15000)
        expect(manager.locator(".manager-group-entry").filter(has_text=name)).to_have_count(0)
        # The failed mutation must not silently create local/backend state.
        groups = self.context.request.get(BASE_URL + "/api/v1/groups")
        self.assertTrue(groups.ok)
        self.assertNotIn(name, [g["name"] for g in groups.json()["groups"]])
        manager.get_by_role("button", name="Close manager").click()
        expect(self.page.get_by_label("Interactive rotating 3D Earth map")).to_be_visible()

    def test_ui_011_mobile_controls_and_panels_fit_viewport(self):
        """Exercise real mobile CSS, not a scaled desktop screenshot."""
        self._open()
        width = self.page.evaluate("window.innerWidth")
        self.assertEqual(width, 390, "Unexpected mobile CSS viewport")
        scroll_width = self.page.evaluate(
            "Math.max(document.body.scrollWidth, document.documentElement.scrollWidth)")
        self.assertLessEqual(scroll_width, width + 2,
                             "Mobile page has horizontal overflow")
        for accessible_name, panel_label in (
            ("Open settings", "Application settings"),
            ("Open object manager", "Object management"),
        ):
            button = self.page.get_by_role("button", name=accessible_name, exact=True)
            expect(button).to_be_visible()
            box = button.bounding_box()
            self.assertIsNotNone(box)
            self.assertGreaterEqual(box["x"], -1, accessible_name + " off-screen")
            self.assertLessEqual(box["x"] + box["width"], width + 1,
                                 accessible_name + " off-screen")
            button.click()
            panel = self.page.get_by_label(panel_label, exact=True)
            expect(panel).to_be_visible()
            rect = panel.bounding_box()
            self.assertIsNotNone(rect)
            self.assertGreaterEqual(rect["x"], 0, panel_label + " clipped")
            self.assertLessEqual(rect["x"] + rect["width"], width + 1,
                                 panel_label + " clipped")
            for tab in (("MAP","ORBITAL","GROUND STATIONS") if panel_label=="Application settings" else ("SINGLE","GROUPED","GROUND STATIONS")):
                panel.get_by_role("tab",name=tab,exact=True).click()
                expect(panel.get_by_role("tab",name=tab,exact=True)).to_have_attribute("aria-selected","true")
            panel.get_by_role("button",name="Close settings" if panel_label=="Application settings" else "Close manager").click()
            expect(panel).to_have_count(0)

    def test_ui_013_ground_station_management_and_rendering(self):
        self._open()
        name = "QA-GS-" + uuid.uuid4().hex[:8]
        panel = self._gs_manager()
        expect(panel).to_be_visible()
        expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_have_count(0)
        panel.get_by_role("button",name="CATALOGUE",exact=True).click()
        panel.get_by_label("Catalogue provider",exact=True).select_option("custom")
        panel.get_by_role("textbox", name="Station name", exact=True).fill(name)
        panel.get_by_label("Latitude (°)", exact=True).fill("0")
        panel.get_by_label("Longitude (°)", exact=True).fill("0")
        panel.get_by_role("button", name="ADD STATION", exact=True).click()
        expect(panel.get_by_text(name+" added. Manage it in Managed.")).to_be_visible()
        panel.get_by_role("button",name="MANAGED",exact=True).click()
        expect(panel.get_by_role("button", name="Edit " + name)).to_be_visible()
        station = next(s for s in self.context.request.get(BASE_URL + "/api/v1/ground-stations").json()["ground_stations"] if s["name"] == name)
        marker = self.page.locator(f".ground-station-marker[data-station-id='{station['id']}']")
        try:
            expect(marker).to_have_count(0)
            panel = self._settings("GROUND STATIONS")
            panel.get_by_label("Station markers", exact=True).check()
            expect(marker).to_have_count(1)
            expect(marker.locator(".ground-station-name")).to_have_text(name)
            panel.get_by_label("Station names", exact=True).uncheck()
            expect(marker.locator(".ground-station-name")).to_have_count(0)
            station_url = BASE_URL + f"/api/v1/ground-stations/{station['id']}"
            panel = self._gs_manager()
            panel.get_by_role("button", name="Disable " + name, exact=True).click()
            expect(panel.get_by_role("button", name="Enable " + name, exact=True)).to_be_visible()
            expect(marker).to_have_count(0)
            self.assertFalse(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_label("Search managed stations",exact=True).fill(name)
            panel.get_by_role("button",name="ENABLE ALL",exact=True).click()
            confirm=panel.get_by_role("region",name="Confirm managed bulk action")
            expect(confirm).to_contain_text("1 station (matching filters, all pages)")
            confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
            expect(marker).to_have_count(1)
            self.assertTrue(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_role("button",name="DISABLE ALL",exact=True).click()
            confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
            expect(marker).to_have_count(0)
            self.assertFalse(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_label("Search managed stations",exact=True).fill("")
            panel.get_by_role("button", name="Enable " + name, exact=True).click()
            expect(marker).to_have_count(1)
            self.assertTrue(self.context.request.get(station_url).json()["enabled"])
            # Global visibility changes must not deactivate a station.
            panel = self._settings("GROUND STATIONS")
            panel.get_by_label("Station markers", exact=True).uncheck()
            expect(marker).to_have_count(0)
            self.assertTrue(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_label("Station markers", exact=True).check()
            expect(marker).to_have_count(1)
            # Operational toggle must not overwrite an open edit draft.
            panel = self._gs_manager()
            panel.get_by_role("button", name="Edit " + name).click()
            elevation = panel.get_by_role("slider", name="Minimum elevation (°)", exact=True)
            expect(elevation).to_have_value("10")
            elevation.press("ArrowRight")
            expect(elevation).to_have_value("10.1")
            panel.get_by_role("button", name="Disable " + name, exact=True).click()
            expect(marker).to_have_count(0)
            panel.get_by_role("button", name="SAVE STATION").click()
            expect(panel.get_by_role("button", name="SAVE STATION", exact=True)).to_have_count(0)
            self.assertFalse(self.context.request.get(station_url).json()["enabled"])
            self.assertAlmostEqual(self.context.request.get(station_url).json()["min_elevation_deg"], 10.1)
            expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED", timeout=15000)
            self.page.reload(wait_until="domcontentloaded")
            expect(self.page.locator("footer")).to_contain_text("API ONLINE", timeout=45000)
            panel = self._settings("GROUND STATIONS")
            expect(panel.get_by_label("Station markers", exact=True)).to_be_checked()
            expect(panel.get_by_label("Station names", exact=True)).not_to_be_checked()
            panel = self._gs_manager()
            expect(panel.get_by_role("button", name="Enable " + name, exact=True)).to_be_visible()
            expect(marker).to_have_count(0)
            panel.get_by_role("button", name="Enable " + name, exact=True).click()
            expect(marker).to_have_count(1)
            panel.get_by_role("button", name="Delete " + name).click()
            panel.get_by_role("button", name="Confirm delete " + name).click()
            expect(panel.get_by_role("button", name="Edit " + name)).to_have_count(0)
        finally:
            self.context.request.delete(BASE_URL + f"/api/v1/ground-stations/{station['id']}")

    def test_ui_020_catalogue_import_and_source_ownership_ui(self):
        """Deterministic UI contract fixture; real provider/SQL separately qualified."""
        if TARGET == "sites":
            self._open()
            panel=self._gs_manager()
            panel.get_by_role("button",name="CATALOGUE",exact=True).click()
            expect(panel.get_by_role("status")).to_contain_text("not available in the Sites runtime")
            expect(panel.get_by_label("Catalogue provider",exact=True)).to_have_value("custom")
            expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_be_visible()
            panel.get_by_role("button",name="MANAGED",exact=True).click()
            expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_have_count(0)
            return
        from urllib.parse import parse_qs
        from copy import deepcopy
        name="QA Catalogue Station"
        source={"network":"SatNOGS","operational_status":"Online","altitude_policy":"reported_height_approximation",
                "altitude_datum":"UNKNOWN","reported_min_elevation_deg":None,"reported_max_range_km":None,
                "source_url":"https://network.satnogs.org/api/stations/39/",
                "provider_metadata":{"attribution":"SatNOGS Network / contributing station operators",
                    "data_licence":"CC BY-SA","licence_url":"https://creativecommons.org/licenses/by-sa/4.0/",
                    "transformations":"reported altitude approximation","antenna":[{"band":"UHF"}]}}
        fixture={"provider":"satnogs","provider_station_id":"39","name":name,"latitude_deg":12,
                 "longitude_deg":20,"altitude_m":42,"altitude_policy":"reported_height_approximation",
                 "min_elevation_deg":None,"max_range_km":None,"source_metadata":source,
                 "fetched_at":"2026-01-01T00:00:00Z","importable":True}
        other={**fixture,"provider_station_id":"40","name":"QA Missing Height","altitude_m":None,"importable":False}
        esa=[{**fixture,"provider":"esa_estrack","provider_station_id":str(39+n),
              "name":f"QA ESTRACK {n:02d}","altitude_policy":"normalized_wgs84"} for n in range(26)]
        bulk_requests=[]
        bulk_registry={}
        state={"station":None,"failed":False}
        imports=[]
        refreshes=[]
        station_id=900000001
        catalogue="/api/v1/ground-station-catalogue"
        registry="/api/v1/ground-stations"
        def catalogue_route(route):
            parsed=urlsplit(route.request.url)
            if parsed.path.endswith("/providers"):
                route.fulfill(json={"providers":[{"name":"satnogs","label":"SatNOGS Network",
                    "licence":"CC BY-SA","licence_source":"https://docs.satnogs.org/","bulk_import":True},
                    {"name":"esa_estrack","label":"ESA ESTRACK","licence":"ESA","licence_source":"https://esa.int/","bulk_import":True}]})
            elif parsed.path.endswith("/status"):
                route.fulfill(json={"providers":[{"provider":"satnogs","generation":"fixture","status":"ready","station_count":2,"rejected_count":1,"refreshed_at":"2026-01-01T00:00:00Z","stale":False,"last_error":None},
                    {"provider":"esa_estrack","generation":"esa-fixture","status":"ready","station_count":26,"rejected_count":0,"refreshed_at":"2026-01-01T00:00:00Z","stale":False,"last_error":None}]})
            elif parsed.path.endswith("/refresh"):
                refreshes.append(parsed.path)
                route.fulfill(status=202,json={"requested":["satnogs"]})
            elif parsed.path.endswith("/search"):
                q=parse_qs(parsed.query,keep_blank_values=True)
                if "/esa_estrack/" in parsed.path:
                    route.fulfill(json={"stations":[esa[0]],"next_cursor":None,"rejected_count":0})
                elif q.get("q")==["outage"] and not state["failed"]:
                    state["failed"]=True
                    route.fulfill(status=503,json={"detail":"SatNOGS temporarily unavailable"})
                elif q.get("q")==["outage"]:
                    route.fulfill(json={"stations":[],"next_cursor":None,"rejected_count":0})
                elif q.get("cursor")==["1:1"]:
                    route.fulfill(json={"stations":[fixture,other],"next_cursor":None,"rejected_count":1})
                else:
                    route.fulfill(json={"stations":[fixture],"next_cursor":"1:1","rejected_count":0})
            elif parsed.path.endswith(("/import-selected","/import-all")):
                value=route.request.post_data_json
                assert parse_qs(parsed.query)=={"stream":["true"]}
                bulk_requests.append((parsed.path,value))
                records=[fixture,esa[0]] if parsed.path.endswith("/import-selected") else esa
                outcomes=[]
                for record in records:
                    key=(record["provider"],record["provider_station_id"])
                    existing=key in bulk_registry
                    if not existing:
                        bulk_registry[key]={**record,"id":station_id+1+len(bulk_registry),"origin":"provider",
                           "enabled":False,"min_elevation_deg":0,"created_at":record["fetched_at"],
                           "updated_at":record["fetched_at"],"source_fetched_at":record["fetched_at"]}
                    outcomes.append({"provider":key[0],"provider_station_id":key[1],
                        "status":"skipped" if existing else "imported","reason":"already_imported" if existing else None})
                count=sum(o["status"]=="imported" for o in outcomes)
                summary={"total":len(records),"imported":count,"skipped":len(records)-count,"failed":0}
                events=[{"type":"progress","total":len(records),"processed":0,"imported":0,"skipped":0,"failed":0},
                        {"type":"progress","processed":len(records),**summary},
                        {"type":"result","result":{**summary,"outcomes":outcomes}}]
                route.fulfill(content_type="application/x-ndjson",body="\n".join(map(json.dumps,events))+"\n")
            elif parsed.path.endswith("/import"):
                value=route.request.post_data_json
                imports.append(value)
                assert value=={"provider_station_id":"39","accept_approximate_height":True}
                state["station"]={**fixture,"id":station_id,"origin":"provider","enabled":False,
                    "min_elevation_deg":0,"created_at":fixture["fetched_at"],"updated_at":fixture["fetched_at"],
                    "source_fetched_at":fixture["fetched_at"]}
                route.fulfill(json=state["station"])
            else:
                raise AssertionError("Unexpected catalogue request "+parsed.path)
        def registry_route(route):
            path=urlsplit(route.request.url).path
            if path==registry and route.request.method=="GET":
                # Keep the actual Compose registry for unrelated records.
                response=route.fetch()
                data=response.json()
                if state["station"] is not None:
                    data["ground_stations"].append(deepcopy(state["station"]))
                data["ground_stations"].extend(deepcopy(list(bulk_registry.values())))
                route.fulfill(response=response,json=data)
            elif path==registry+"/bulk-enabled" and route.request.method=="PATCH":
                value=route.request.post_data_json
                targets=set(value["station_ids"])
                changed=[]
                for record in bulk_registry.values():
                    if record["id"] in targets and record["enabled"]!=value["enabled"]:
                        record["enabled"]=value["enabled"]
                        changed.append(record["id"])
                route.fulfill(json={"updated_ids":changed})
            elif path==f"{registry}/{station_id}/enabled" and route.request.method=="PATCH":
                value=route.request.post_data_json
                assert set(value)=={"enabled"}
                state["station"]["enabled"]=value["enabled"]
                route.fulfill(json=state["station"])
            elif path==f"{registry}/{station_id}" and route.request.method=="DELETE":
                state["station"]=None
                route.fulfill(status=204,body="")
            else:
                route.continue_()
        self.expected_api_errors.add(("GET",catalogue+"/satnogs/search",503))
        self.context.route(re.compile(re.escape(BASE_URL+catalogue)+r"/.*"),catalogue_route)
        self.context.route(re.compile(re.escape(BASE_URL+registry)+r"(?:/.*)?$"),registry_route)
        self._open()
        panel=self._gs_manager()
        panel.get_by_role("button",name="CATALOGUE",exact=True).click()
        search=panel.get_by_label("Station name or ID",exact=True)
        expect(search).to_be_visible()
        panel.get_by_role("button",name="BROWSE CATALOGUE",exact=True).click()
        expect(panel.get_by_role("checkbox",name="Select "+name,exact=True)).to_be_visible()
        panel.get_by_role("checkbox",name="Select "+name,exact=True).check()
        expect(panel.get_by_text("1 selected",exact=True)).to_be_visible()
        search.fill("outage")
        panel.get_by_role("button",name="SEARCH",exact=True).click()
        expect(panel.get_by_role("alert")).to_contain_text("temporarily unavailable")
        panel.get_by_role("button",name="SEARCH",exact=True).click()
        expect(panel.get_by_text("No matching stations.",exact=True)).to_be_visible()
        search.fill("QA")
        panel.get_by_role("button",name="SEARCH",exact=True).click()
        expect(panel.get_by_role("button",name="Preview "+name)).to_be_visible()
        panel.get_by_role("button",name="MORE RESULTS").click()
        expect(panel.get_by_role("button",name="Preview "+name)).to_have_count(1)
        expect(panel.get_by_role("checkbox",name="Select "+name,exact=True)).to_be_checked()
        panel.get_by_role("checkbox",name="Select QA Missing Height",exact=True).check()
        expect(panel.get_by_text("2 selected",exact=True)).to_be_visible()
        panel.get_by_role("button",name="Remove selected QA Missing Height",exact=True).click()
        expect(panel.get_by_text("1 selected",exact=True)).to_be_visible()
        expect(panel.get_by_text("1 source records could not be used.")).to_be_visible()
        panel.get_by_role("button",name="Preview QA Missing Height").click()
        expect(panel.get_by_role("button",name="IMPORT STATION",exact=True)).to_be_disabled()
        panel.get_by_role("button",name="Preview "+name).click()
        preview=panel.get_by_role("region",name="Station preview")
        expect(preview).to_contain_text("Not specified (0° geometric fallback)")
        expect(preview).to_contain_text("Not specified (no geometric range constraint)")
        expect(preview.get_by_role("link",name="CC BY-SA")).to_have_attribute("href",source["provider_metadata"]["licence_url"])
        expect(preview.get_by_role("button",name="IMPORT STATION",exact=True)).to_be_disabled()
        preview.get_by_label("Accept approximate geometric height (source datum unknown)").check()
        self.page.screenshot(path=str(ARTIFACTS/"catalogue-preview.png"))
        preview.get_by_role("button",name="IMPORT STATION",exact=True).click()
        expect(panel.get_by_text(name+" imported. Disabled until explicitly enabled in Managed.")).to_be_visible()
        self.assertEqual(len(imports),1)
        panel.get_by_role("button",name="Preview "+name).click()
        expect(panel.get_by_role("button",name="ALREADY IMPORTED")).to_be_disabled()
        panel.get_by_role("button",name="MANAGED",exact=True).click()
        expect(panel.get_by_role("button",name="Edit "+name)).to_have_count(0)
        expect(panel.get_by_role("button",name="Enable "+name,exact=True)).to_be_visible()
        entry=panel.locator(".gs-entry").filter(has_text=name)
        entry.get_by_text("Source details",exact=True).click()
        expect(entry.get_by_role("link",name="CC BY-SA")).to_be_visible()
        panel.get_by_role("button",name="Enable "+name,exact=True).click()
        expect(panel.get_by_role("button",name="Disable "+name,exact=True)).to_be_visible()
        self.assertTrue(state["station"]["enabled"])
        panel.get_by_role("button",name="Disable "+name,exact=True).click()
        expect(panel.get_by_role("button",name="Enable "+name,exact=True)).to_be_visible()
        panel.get_by_role("button",name="Delete "+name,exact=True).click()
        panel.get_by_role("button",name="Confirm delete "+name,exact=True).click()
        expect(panel.get_by_role("button",name="Enable "+name,exact=True)).to_have_count(0)
        self.assertIsNone(state["station"])
        expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_have_count(0)
        # Select only loaded rows, even when the provider has additional pages.
        panel.get_by_role("button",name="CATALOGUE",exact=True).click()
        panel.get_by_role("button",name="BROWSE CATALOGUE",exact=True).click()
        panel.get_by_role("button",name="SELECT ALL LISTED (1)",exact=True).click()
        expect(panel.get_by_text("1 selected",exact=True)).to_be_visible()
        panel.get_by_label("Catalogue provider",exact=True).select_option("custom")
        expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_be_visible()
        expect(panel.get_by_text("1 selected",exact=True)).to_be_visible()
        panel.get_by_label("Catalogue provider",exact=True).select_option("esa_estrack")
        panel.get_by_role("button",name="BROWSE CATALOGUE",exact=True).click()
        panel.get_by_role("button",name="SELECT ALL LISTED (1)",exact=True).click()
        expect(panel.get_by_text("2 selected",exact=True)).to_be_visible()
        panel.get_by_role("button",name="PREVIEW SELECTED",exact=True).click()
        previews=panel.get_by_label("Selected station previews",exact=True)
        expect(previews).to_contain_text(name)
        expect(previews).to_contain_text(esa[0]["name"])
        panel.get_by_role("button",name="IMPORT SELECTED (2)",exact=True).click()
        confirm=panel.get_by_role("region",name="Confirm bulk import")
        expect(confirm).to_contain_text("2 definitions will be processed.")
        confirm.get_by_role("button",name="CANCEL",exact=True).click()
        self.assertEqual(bulk_requests,[])
        panel.get_by_role("button",name="IMPORT SELECTED (2)",exact=True).click()
        confirm.get_by_role("checkbox").check()
        confirm.get_by_role("button",name="CONFIRM IMPORT",exact=True).click()
        result=panel.get_by_role("region",name="Bulk import result")
        expect(result).to_contain_text("2 imported · 0 skipped · 0 failed · 2 total")
        self.assertEqual(bulk_requests[0],(catalogue+"/import-selected",{"stations":[
            {"provider":"satnogs","provider_station_id":"39"},
            {"provider":"esa_estrack","provider_station_id":"39"}],"accept_approximate_height":True}))
        expect(panel.get_by_text("0 selected",exact=True)).to_be_visible()
        # The complete provider snapshot is independent of the current search.
        panel.get_by_label("Station name or ID",exact=True).fill(esa[0]["name"])
        panel.get_by_role("button",name="SEARCH",exact=True).click()
        expect(panel.get_by_role("checkbox",name="Select "+esa[0]["name"],exact=True)).to_be_visible()
        panel.get_by_role("button",name="IMPORT ALL",exact=True).click()
        expect(confirm).to_contain_text("26 definitions will be processed.")
        confirm.get_by_role("button",name="CONFIRM IMPORT",exact=True).click()
        expect(result).to_contain_text("25 imported · 1 skipped · 0 failed · 26 total")
        self.assertEqual(bulk_requests[1],(catalogue+"/esa_estrack/import-all",
            {"generation":"esa-fixture","confirm":True,"accept_approximate_height":False}))
        panel.get_by_role("button",name="MANAGED",exact=True).click()
        panel.get_by_label("Managed provider",exact=True).select_option("esa_estrack")
        panel.get_by_label("Activation",exact=True).select_option("disabled")
        listing=panel.get_by_role("region",name="Registered ground stations")
        expect(listing.locator(".gs-entry")).to_have_count(25)
        expect(panel.get_by_text("1–25 / 26 · Page 1/2",exact=True)).to_be_visible()
        panel.get_by_role("button",name="NEXT",exact=True).click()
        expect(listing.locator(".gs-entry")).to_have_count(1)
        expect(listing.get_by_role("button",name="Enable "+esa[-1]["name"],exact=True)).to_be_visible()
        panel.get_by_label("Search managed stations",exact=True).fill("QA ESTRACK 00")
        expect(listing.locator(".gs-entry")).to_have_count(1)
        expect(listing.get_by_role("button",name="Enable "+esa[0]["name"],exact=True)).to_be_visible()
        panel.get_by_label("Activation",exact=True).select_option("enabled")
        expect(listing.locator(".gs-entry")).to_have_count(0)
        # Filtered bulk scope spans all pages, independent of the current page.
        panel.get_by_label("Search managed stations",exact=True).fill("")
        panel.get_by_label("Activation",exact=True).select_option("all")
        panel.get_by_role("button",name="ENABLE ALL",exact=True).click()
        managed_confirm=panel.get_by_role("region",name="Confirm managed bulk action")
        expect(managed_confirm).to_contain_text("26 stations (matching filters, all pages)")
        managed_confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
        expect(panel.get_by_text("26 station activations changed.",exact=True)).to_be_visible()
        expect(listing.get_by_role("button",name="Disable "+esa[0]["name"],exact=True)).to_be_visible()
        assert all(record["enabled"]==(record["provider"]=="esa_estrack") for record in bulk_registry.values())
        panel.get_by_role("button",name="HIDE ALL VOLUMES",exact=True).click()
        managed_confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
        expect(listing.get_by_label("Show volume for "+esa[0]["name"],exact=True)).not_to_be_checked()
        panel.get_by_role("button",name="NEXT",exact=True).click()
        expect(listing.get_by_label("Show volume for "+esa[-1]["name"],exact=True)).not_to_be_checked()
        panel.get_by_role("button",name="SHOW ALL VOLUMES",exact=True).click()
        managed_confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
        expect(listing.get_by_label("Show volume for "+esa[-1]["name"],exact=True)).to_be_checked()
        panel.get_by_role("button",name="DISABLE ALL",exact=True).click()
        managed_confirm.get_by_role("button",name="CONFIRM BULK ACTION",exact=True).click()
        expect(listing.get_by_role("button",name="Enable "+esa[-1]["name"],exact=True)).to_be_visible()
        assert all(not record["enabled"] for record in bulk_registry.values())
        panel.get_by_label("Bulk scope",exact=True).select_option("all")
        panel.get_by_role("button",name="ENABLE ALL",exact=True).click()
        expect(managed_confirm).to_contain_text("all registered, all pages")
        managed_confirm.get_by_role("button",name="CANCEL",exact=True).click()
        settings=self._settings("GROUND STATIONS")
        maintenance=settings.get_by_role("region",name="Ground station catalogue maintenance")
        expect(maintenance.get_by_text("Stations: 2 · Rejected: 1",exact=True)).to_be_visible()
        maintenance.get_by_role("button",name="Refresh SatNOGS Network",exact=True).click()
        expect(maintenance.get_by_text("Refresh requested for 1 catalogue(s).")).to_be_visible()
        maintenance.get_by_role("button",name="REFRESH ALL CATALOGUES",exact=True).click()
        expect(maintenance.get_by_role("button",name="REFRESH ALL CATALOGUES",exact=True)).to_be_enabled()
        self.assertEqual(refreshes,[catalogue+"/satnogs/refresh",catalogue+"/refresh"])

    def test_ui_014_ground_station_cones_render_and_persist(self):
        # Observe real volume draw calls: opaque destination alpha must stay
        # opaque under translucent meshes, including overlapping triangles.
        self.page.add_init_script("""
          window.__coneBlendProbe = {draws: 0, invalid: 0};
          const proto = WebGL2RenderingContext.prototype;
          const original = proto.drawArrays;
          const conePrograms = new WeakMap();
          proto.drawArrays = function(...args) {
            const program = this.getParameter(this.CURRENT_PROGRAM);
            if (program) {
              if (!conePrograms.has(program)) {
                conePrograms.set(program,
                  this.getUniformLocation(program, "u_outline") !== null &&
                  this.getUniformLocation(program, "u_opacity") !== null);
              }
              if (conePrograms.get(program) && args[2] > 0) {
                window.__coneBlendProbe.draws++;
                if (!this.isEnabled(this.BLEND) ||
                    this.getParameter(this.BLEND_SRC_ALPHA) !== this.ONE ||
                    this.getParameter(this.BLEND_DST_ALPHA) !== this.ONE_MINUS_SRC_ALPHA ||
                    this.getParameter(this.BLEND_EQUATION_ALPHA) !== this.FUNC_ADD) {
                  window.__coneBlendProbe.invalid++;
                }
              }
            }
            return original.apply(this, args);
          };
        """)
        self._open()
        self._settings("ORBITAL").get_by_role("button",name="ORBIT",exact=True).click()
        name = "QA-CONE-" + uuid.uuid4().hex[:8]
        station = self.context.request.post(BASE_URL + "/api/v1/ground-stations", data={
            "name": name, "latitude_deg": 18, "longitude_deg": 13,
            "altitude_m": 0, "min_elevation_deg": 30, "enabled": True,
        })
        self.assertEqual(station.status, 201)
        station = station.json()
        status = self.page.locator("[data-layer='ground-station-cones']")
        try:
            panel = self._gs_manager()
            expect(panel.get_by_role("button", name="Disable " + name, exact=True)).to_be_visible()
            panel.get_by_role("button", name="Edit " + name).click()
            mode=panel.get_by_label("Nominal range mode",exact=True)
            expect(mode).to_have_value("unlimited")
            mode.select_option("custom")
            slider = panel.get_by_role("slider", name="Maximum slant range (km)", exact=True)
            slider.press("End")
            panel.get_by_role("button", name="SAVE STATION").click()
            expect(panel.get_by_role("button", name="SAVE STATION", exact=True)).to_have_count(0)
            panel = self._settings("GROUND STATIONS")
            self.page.wait_for_timeout(350)
            panel.get_by_label("Station markers",exact=True).check()
            before = self._capture_globe("cone-off")
            expect(panel.get_by_text("Only enabled stations can display names, visibility cones or contact lines. Cones and contact lines are independent; disabling a station suspends both without clearing its volume preference. Manage individual volumes in Manager.", exact=True)).to_be_visible()
            panel.get_by_label("Visibility cones", exact=True).check()
            expect(status).to_have_attribute("data-ready", "true", timeout=20000)
            expect(status).not_to_have_attribute("data-vertices", "0")
            self.page.wait_for_timeout(350)
            self.page.wait_for_function("() => window.__coneBlendProbe.draws > 2")
            self.assertEqual(self.page.evaluate("() => window.__coneBlendProbe.invalid"), 0,
                             "Volume draws must preserve opaque Earth framebuffer alpha")
            after = self._capture_globe("cone-on")
            self.assertGreater(pixel_difference(before, after), 0.015,
                               "Enabled cone did not change actual globe pixels")
            station_url = BASE_URL + "/api/v1/ground-stations/" + str(station["id"])
            self.assertTrue(self.context.request.get(station_url).json()["enabled"])
            closed_vertices=int(status.get_attribute("data-vertices"))
            marker=self.page.locator(f".ground-station-marker[data-station-id='{station['id']}']")
            expect(panel.get_by_text("INDIVIDUAL STATION DISPLAY",exact=True)).to_have_count(0)
            panel=self._gs_manager()
            panel.get_by_role("button",name="Disable "+name,exact=True).click()
            expect(marker).to_have_count(0)
            expect(status).to_have_attribute("data-vertices","0")
            expect(panel.get_by_label("Show volume for "+name,exact=True)).to_be_checked()
            self.assertFalse(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_role("button",name="Enable "+name,exact=True).click()
            expect(marker).to_have_count(1)
            expect(status).to_have_attribute("data-vertices",str(closed_vertices))
            panel=self._settings("GROUND STATIONS")
            panel.get_by_label("Station markers",exact=True).uncheck()
            expect(marker).to_have_count(0)
            expect(status).to_have_attribute("data-vertices","0")
            expect(panel.get_by_label("Visibility cones",exact=True)).to_be_checked()
            panel.get_by_label("Station markers",exact=True).check()
            expect(status).to_have_attribute("data-vertices",str(closed_vertices))
            panel=self._gs_manager()
            panel.get_by_role("button",name="Edit "+name).click()
            panel.get_by_label("Nominal range mode",exact=True).select_option("unlimited")
            expect(status).not_to_have_attribute("data-vertices",str(closed_vertices))
            self.assertEqual(self.context.request.get(station_url).json()["max_range_km"],5000)
            panel.get_by_role("button",name="CANCEL EDIT").click()
            expect(status).to_have_attribute("data-vertices",str(closed_vertices))
            panel=self._gs_manager()
            panel.get_by_role("button",name="Edit "+name).click()
            panel.get_by_label("Custom range (km)",exact=True).fill("35786")
            panel.get_by_role("button",name="SAVE STATION").click()
            expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_have_count(0)
            self.assertEqual(self.context.request.get(station_url).json()["max_range_km"],35786)
            panel=self._settings("GROUND STATIONS")
            extent=panel.get_by_role("slider",name="Visibility rendering distance",exact=True)
            expect(extent).to_have_value("5000")
            extent.press("End")
            expect(extent).to_have_value("10000")
            self.assertEqual(self.context.request.get(station_url).json()["max_range_km"],35786)
            # A hidden volume must not alter operational activation.
            panel=self._gs_manager()
            panel.get_by_label("Show volume for " + name, exact=True).uncheck()
            expect(status).to_have_attribute("data-vertices", "0")
            self.assertTrue(self.context.request.get(station_url).json()["enabled"])
            panel.get_by_label("Show volume for " + name, exact=True).check()
            expect(status).not_to_have_attribute("data-vertices", "0")
            panel=self._settings("GROUND STATIONS")
            opacity=panel.get_by_role("slider",name="Volume opacity",exact=True)
            opacity.press("Home")
            opacity.press("ArrowRight")
            expect(opacity).to_have_value("0.05")
            expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED", timeout=15000)
            panel=self._settings("MAP")
            panel.get_by_role("button",name="RESET MAP SETTINGS",exact=True).click()
            panel=self._settings("GROUND STATIONS")
            expect(panel.get_by_label("Visibility cones",exact=True)).to_be_checked()
            expect(panel.get_by_role("slider",name="Volume opacity",exact=True)).to_have_value("0.05")
            expect(panel.get_by_role("slider",name="Visibility rendering distance",exact=True)).to_have_value("10000")
            panel.get_by_role("slider",name="Volume opacity",exact=True).press("End")
            # Preview 90° degenerates to a zenith ray; cancel restores full geometry.
            panel = self._gs_manager()
            panel.get_by_role("button", name="Edit " + name).click()
            elevation = panel.get_by_role("slider", name="Minimum elevation (°)", exact=True)
            expect(elevation).to_have_value("30")
            elevation.press("End")
            expect(elevation).to_have_value("90")
            expect(status).to_have_attribute("data-vertices", "16")
            self.assertEqual(self.context.request.get(station_url).json()["min_elevation_deg"], 30)
            panel.get_by_role("button", name="CANCEL EDIT").click()
            expect(status).not_to_have_attribute("data-vertices", "16")
            expect(status).not_to_have_attribute("data-vertices", "0")
            panel.get_by_role("button", name="Edit " + name).click()
            elevation = panel.get_by_role("slider", name="Minimum elevation (°)", exact=True)
            elevation.press("End")
            panel.get_by_role("button", name="SAVE STATION").click()
            expect(panel.get_by_role("button", name="SAVE STATION", exact=True)).to_have_count(0)
            self.assertEqual(self.context.request.get(station_url).json()["min_elevation_deg"], 90)
            self.assertEqual(self.context.request.get(station_url).json()["max_range_km"], 35786)
            expect(status).to_have_attribute("data-vertices", "16")
            panel.get_by_role("button", name="Disable " + name, exact=True).click()
            expect(status).to_have_attribute("data-vertices", "0")
            panel.get_by_role("button", name="Enable " + name, exact=True).click()
            expect(status).not_to_have_attribute("data-vertices", "0")
            panel = self._gs_manager()
            panel.get_by_label("Show volume for " + name, exact=True).uncheck()
            panel.get_by_role("button",name="Disable "+name,exact=True).click()
            expect(marker).to_have_count(0)
            expect(status).to_have_attribute("data-vertices", "0")
            expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED", timeout=15000)
            self.page.reload(wait_until="domcontentloaded")
            expect(self.page.locator("footer")).to_contain_text("API ONLINE", timeout=45000)
            panel = self._settings("GROUND STATIONS")
            expect(panel.get_by_label("Visibility cones", exact=True)).to_be_checked()
            panel=self._gs_manager()
            expect(panel.get_by_label("Show volume for " + name, exact=True)).not_to_be_checked()
            expect(panel.get_by_role("button",name="Enable "+name,exact=True)).to_be_visible()
            expect(marker).to_have_count(0)
            panel.get_by_role("button",name="Enable "+name,exact=True).click()
            expect(marker).to_have_count(1)
            expect(status).to_have_attribute("data-vertices", "0")
            panel.get_by_label("Show volume for " + name, exact=True).check()
            expect(status).not_to_have_attribute("data-vertices", "0")
            panel = self._gs_manager()
            panel.get_by_role("button", name="Edit " + name).click()
            expect(panel.get_by_label("Custom range (km)",exact=True)).to_have_value("35786")
            panel.get_by_label("Nominal range mode",exact=True).select_option("unlimited")
            panel.get_by_role("button",name="SAVE STATION").click()
            expect(panel.get_by_role("button",name="ADD STATION",exact=True)).to_have_count(0)
            self.assertIsNone(self.context.request.get(station_url).json()["max_range_km"])
            expect(status).to_have_attribute("data-ready", "true", timeout=20000)
            panel = self._settings("GROUND STATIONS")
            panel.get_by_label("Visibility cones", exact=True).uncheck()
            expect(status).to_have_attribute("data-vertices", "0")
        finally:
            self.context.request.delete(BASE_URL + "/api/v1/ground-stations/" + str(station["id"]))

    def test_ui_015_street_with_mixed_visibility_volumes_and_restart(self):
        self._open()
        self._settings("ORBITAL").get_by_role("button",name="ORBIT",exact=True).click()
        stations=[]
        try:
            for index, (lat, lon, nominal) in enumerate([(18,13,1000),(38,30,35786),(65,-10,None)]):
                response=self.context.request.post(BASE_URL+"/api/v1/ground-stations",data={
                    "name":"QA-STREET-"+str(index)+"-"+uuid.uuid4().hex[:8],
                    "latitude_deg":lat,"longitude_deg":lon,"altitude_m":0,
                    "min_elevation_deg":5,"max_range_km":nominal,"enabled":True})
                self.assertEqual(response.status,201)
                stations.append(response.json())
            panel=self._settings("GROUND STATIONS")
            panel.get_by_role("slider",name="Visibility rendering distance",exact=True).press("End")
            panel.get_by_label("Station markers",exact=True).check()
            panel.get_by_label("Visibility cones",exact=True).check()
            status=self.page.locator("[data-layer='ground-station-cones']")
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            expect(status).not_to_have_attribute("data-vertices","0")
            panel=self._settings("MAP")
            with self.page.expect_response(lambda r:"tile.openstreetmap.org" in r.url and r.status==200,timeout=30000):
                panel.get_by_role("button",name="STREET",exact=True).click()
            expect(self.page.locator("footer")).to_contain_text("MAP READY",timeout=30000)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            expect(status).not_to_have_attribute("data-vertices","0")
            host=self.page.locator(".globe-map-host")
            expect(host).to_have_attribute("data-active-basemap","street")
            self._capture_globe("street-mixed-volumes")
            expect(self.page.locator("footer")).to_contain_text("SETTINGS SAVED",timeout=15000)
            saved=self.context.request.get(BASE_URL+"/api/v1/settings").json()
            self.assertEqual(saved["map"]["basemap"],"street")
            self.assertTrue(saved["map"]["ground_station_cones_visible"])
            # Hold settings briefly to expose startup ordering races. Assert that
            # the real Street tile source is used after navigation, not just UI state.
            def delayed_settings(route):
                import time
                response=route.fetch()
                time.sleep(0.5)
                route.fulfill(response=response)
            settings_url=BASE_URL+"/api/v1/settings"
            self.page.route(settings_url,delayed_settings)
            try:
                with self.page.expect_response(lambda r:"tile.openstreetmap.org" in r.url and r.status==200,timeout=45000):
                    self.page.reload(wait_until="domcontentloaded")
                expect(host).to_have_attribute("data-active-basemap","street",timeout=45000)
                expect(self.page.locator("footer")).to_contain_text("MAP READY",timeout=45000)
            finally:
                self.page.unroute(settings_url,delayed_settings)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            expect(status).not_to_have_attribute("data-vertices","0")
            panel=self._settings("MAP")
            expect(panel.get_by_role("button",name="STREET",exact=True)).to_have_attribute("aria-pressed","true")
            self._capture_globe("street-restored-mixed-volumes")
            panel.get_by_role("button",name="THEMED",exact=True).click()
            expect(host).to_have_attribute("data-active-basemap","dark",timeout=30000)
            expect(self.page.locator("footer")).to_contain_text("MAP READY",timeout=30000)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            panel=self._settings("GROUND STATIONS")
            panel.get_by_role("button",name="RESET GROUND STATION SETTINGS",exact=True).click()
            expect(status).to_have_attribute("data-vertices","0")
            expect(panel.get_by_role("slider",name="Visibility rendering distance",exact=True)).to_have_value("5000")
            for station in stations:
                current=self.context.request.get(BASE_URL+"/api/v1/ground-stations/"+str(station["id"])).json()
                self.assertEqual(current["max_range_km"],station["max_range_km"])
        finally:
            for station in stations:
                self.context.request.delete(BASE_URL+"/api/v1/ground-stations/"+str(station["id"]))

    def test_ui_016_contact_api_persisted_ecef_snapshot(self):
        capabilities=self.context.request.get(BASE_URL+"/api/v1/contacts/capabilities").json()
        if TARGET=="sites":
            self.assertFalse(capabilities["available"])
            return
        self.assertTrue(capabilities["available"])
        self._open()
        # The existing synthetic fixture is propagated and persisted by Compose.
        response=self.context.request.get(BASE_URL+"/api/v1/satellites/999999999/position")
        self.assertEqual(response.status,200,response.text())
        state=response.json()
        position=state["position"]
        stations=[]
        try:
            for lat,lon,enabled in [(position["lat_deg"],position["lon_deg"],True),
                                     (position["lat_deg"],position["lon_deg"],False)]:
                created=self.context.request.post(BASE_URL+"/api/v1/ground-stations",data={
                    "name":"QA-CONTACT-"+uuid.uuid4().hex[:8],"latitude_deg":lat,"longitude_deg":lon,
                    "altitude_m":0,"min_elevation_deg":0,"max_range_km":None,"enabled":enabled})
                self.assertEqual(created.status,201,created.text())
                stations.append(created.json())
            request={"station_ids":[s["id"] for s in stations],
                     "satellite_ids":[state["satellite"]["id"]],"at":state["at"]}
            contacts=self.context.request.post(BASE_URL+"/api/v1/contacts/current",data=request)
            self.assertEqual(contacts.status,200,contacts.text())
            snapshot=contacts.json()
            self.assertEqual(snapshot["disabled_station_ids"],[stations[1]["id"]])
            self.assertEqual(len(snapshot["contacts"]),1)
            self.assertTrue(snapshot["contacts"][0]["visible"])
            self.assertGreater(snapshot["contacts"][0]["elevation_deg"],85)
            self.assertEqual(snapshot["satellites"][0]["source"]["run_id"],state["source"]["run_id"])
            for axis in ("x_ecef_km","y_ecef_km","z_ecef_km"):
                self.assertAlmostEqual(snapshot["satellites"][0]["position_ecef_km"][axis],position[axis],places=5)
            self.assertFalse(snapshot["rf_verified"])
            request["station_ids"]=[stations[1]["id"]]
            empty=self.context.request.post(BASE_URL+"/api/v1/contacts/current",data=request).json()
            self.assertEqual(empty["contacts"],[])
            self.assertEqual(empty["satellites"],[])
        finally:
            for station in stations:
                self.context.request.delete(BASE_URL+"/api/v1/ground-stations/"+str(station["id"]))

    def test_ui_017_live_contact_lines_independent_of_cones_and_station_scope(self):
        if TARGET=="sites":
            self.skipTest("Sites explicitly does not support live contacts yet")
        response=self.context.request.get(BASE_URL+"/api/v1/satellites/999999999/position")
        self.assertEqual(response.status,200,response.text())
        state=response.json()
        position=state["position"]
        stations=[]
        group_id=None
        requests=[]
        snapshot_requests=[]
        position_requests=[]
        def observe(request):
            if request.method=="POST" and request.url.endswith("/api/v1/contacts/products"):
                requests.append(request.post_data_json)
            if request.method=="POST" and request.url.endswith("/api/v1/contacts/current"):
                snapshot_requests.append(request.url)
            if request.method=="GET" and "/api/v1/satellites/999999999/position?" in request.url:
                position_requests.append(request.url)
        self.page.on("request",observe)
        try:
            for index,enabled in enumerate([True,False,False]):
                created=self.context.request.post(BASE_URL+"/api/v1/ground-stations",data={
                    "name":"QA-LIVE-"+str(index)+"-"+uuid.uuid4().hex[:8],
                    "latitude_deg":position["lat_deg"],"longitude_deg":position["lon_deg"],
                    "altitude_m":0,"min_elevation_deg":0,"max_range_km":None,"enabled":enabled})
                self.assertEqual(created.status,201,created.text())
                stations.append(created.json())
            group_name="QA-CONTACT-GROUP-"+uuid.uuid4().hex[:8]
            group_response=self.context.request.post(BASE_URL+"/api/v1/groups",data={"name":group_name,"group_type":"custom"})
            self.assertEqual(group_response.status,201,group_response.text())
            group_id=group_response.json()["id"]
            member=self.context.request.post(BASE_URL+f"/api/v1/groups/{group_id}/members",data={"satellite_id":state["satellite"]["id"]})
            self.assertEqual(member.status,201,member.text())
            settings=self.context.request.get(BASE_URL+"/api/v1/settings").json()
            settings["map"]["time_scale"]=1
            settings["orbit"]["path"]["mode"]="orbit"
            settings["map"]["ground_station_hidden_marker_ids"]=[stations[0]["id"]]  # legacy preference must not hide an enabled station
            self.assertEqual(self.context.request.put(BASE_URL+"/api/v1/settings",data=settings).status,200)
            self._open()
            panel=self._settings("GROUND STATIONS")
            expect(panel.get_by_label("Visibility cones",exact=True)).not_to_be_checked()
            panel.get_by_label("Station markers",exact=True).check()
            panel.get_by_label("Contact lines",exact=True).check()
            status=self.page.locator("[data-layer='ground-station-contacts']")
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            expect(status).not_to_have_attribute("data-vertices","0")
            self.assertTrue(requests)
            self.assertEqual(requests[-1]["station_ids"],[stations[0]["id"]])
            self._capture_globe("contact-line-without-cone")
            # Ready product remains applicable across changing position frames.
            self.page.evaluate("""() => {
                window.contactDrops=0;
                const target=document.querySelector("[data-layer=ground-station-contacts]");
                const observer=new MutationObserver(records=>{
                    for(const change of records)if(change.oldValue==="0"||target.getAttribute("data-links")==="0")window.contactDrops++;
                });
                observer.observe(target,{attributes:true,attributeFilter:["data-links"],attributeOldValue:true});
                window.contactObserver=observer;
            }""")
            ready_requests=len(requests)
            first_positions=len(position_requests)
            self.page.wait_for_timeout(3500)
            self.assertGreater(len(position_requests),first_positions)
            self.assertGreater(len(set(position_requests)),1)
            self.assertEqual(len(requests),ready_requests,"Ready contact product reloaded per frame")
            self.assertEqual(self.page.evaluate("window.contactDrops"),0,"Contact line disappeared during ordinary frame updates")
            self.page.evaluate("window.contactObserver.disconnect()")
            self.assertEqual(snapshot_requests,[],"Renderer must never call diagnostic snapshot API")
            panel.get_by_label("Visibility cones",exact=True).check()
            expect(self.page.locator("[data-layer='ground-station-cones']")).not_to_have_attribute("data-vertices","0")
            panel.get_by_label("Visibility cones",exact=True).uncheck()
            expect(status).to_have_attribute("data-links","1")
            panel=self._gs_manager()
            panel.get_by_role("button",name="Disable "+stations[0]["name"],exact=True).click()
            expect(status).to_have_attribute("data-links","0")
            count=len(requests)
            self.page.wait_for_timeout(1200)
            self.assertEqual(len(requests),count,"Hidden stations still requested for contacts")
            panel.get_by_role("button",name="Enable "+stations[0]["name"],exact=True).click()
            panel=self._settings("GROUND STATIONS")
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            panel.get_by_label("Station markers",exact=True).uncheck()
            expect(status).to_have_attribute("data-links","0")
            expect(panel.get_by_label("Contact lines",exact=True)).to_be_checked()
            count=len(requests)
            self.page.wait_for_timeout(1200)
            self.assertEqual(len(requests),count,"Global station gate did not stop contact processing")
            panel.get_by_label("Station markers",exact=True).check()
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            panel.get_by_label("Contact lines",exact=True).uncheck()
            expect(status).to_have_attribute("data-links","0")
            count=len(requests)
            self.page.wait_for_timeout(1200)
            self.assertEqual(len(requests),count,"Disabled contact toggle did not stop processing")
            panel.get_by_label("Contact lines",exact=True).check()
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            panel.get_by_label("Visibility cones",exact=True).check()
            cone_status=self.page.locator("[data-layer='ground-station-cones']")
            expect(cone_status).not_to_have_attribute("data-vertices","0")
            orbital=self._settings("ORBITAL")
            orbital.get_by_role("button",name="NADIR",exact=True).click()
            expect(status).to_have_attribute("data-placement","nadir")
            expect(status).to_have_attribute("data-max-altitude-m","0")
            expect(status).to_have_attribute("data-links","1")
            expect(cone_status).to_have_attribute("data-vertices","0")
            expect(self._settings("GROUND STATIONS").get_by_label("Visibility cones",exact=True)).to_be_checked()
            self._settings("ORBITAL").get_by_role("button",name="ORBIT",exact=True).click()
            expect(status).to_have_attribute("data-placement","orbit")
            expect(status).not_to_have_attribute("data-max-altitude-m","0")
            expect(cone_status).not_to_have_attribute("data-vertices","0")
            self.page.get_by_role("group",name="Display mode").get_by_role("button",name="GROUP",exact=True).click()
            listing=self.page.get_by_label("Group display list")
            group=listing.locator(".group-display-row").filter(has_text=group_name)
            expect(group).to_be_visible(timeout=15000)
            group.click()
            expect(self.page.locator("footer")).to_contain_text("1/1 POSITIONS READY",timeout=30000)
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            self.assertGreater(int(status.get_attribute("data-max-altitude-m")),100000)
            trigger=self.page.get_by_role("button",name="Open settings",exact=True)
            if trigger.get_attribute("aria-expanded")!="true":
                trigger.click()
            self.page.get_by_label("Application settings",exact=True).get_by_role("tab",name="ORBITAL",exact=True).click()
            orbit=self.page.get_by_label("Group settings",exact=True)
            orbit.get_by_role("button",name="NADIR",exact=True).click()
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            expect(status).to_have_attribute("data-placement","nadir")
            expect(status).to_have_attribute("data-max-altitude-m","0")
            expect(cone_status).to_have_attribute("data-vertices","0")
            self._capture_globe("contact-group-nadir")
            orbit.get_by_role("button",name="ORBIT",exact=True).click()
            expect(status).to_have_attribute("data-placement","orbit")
            expect(status).not_to_have_attribute("data-max-altitude-m","0")
            expect(cone_status).not_to_have_attribute("data-vertices","0")
            self.assertEqual(snapshot_requests,[],"Group renderer must use cached products only")
        finally:
            if group_id is not None:
                self.context.request.delete(BASE_URL+f"/api/v1/groups/{group_id}")
            for station in stations:
                self.context.request.delete(BASE_URL+"/api/v1/ground-stations/"+str(station["id"]))


    def test_ui_018_contact_geo_far_endpoint_and_earth_occlusion_pixels(self):
        """Real production shader, synthetic perspective and an orbital far plane.

        A zenith GEO contact is physically valid while its station is behind
        the camera-visible limb. The visible portion must reach the satellite
        even when its depth exceeds the terrain camera far plane. This test
        isolates the shader; the existing live-app test covers integration.
        """
        source=(Path(__file__).resolve().parents[1]/
            "frontend/app/components/ground-stations/contact-shaders.ts").read_text()
        vertex=re.search(r"CONTACT_VERTEX_BODY=`([\s\S]*?)`;",source).group(1)
        fragment=re.search(r"CONTACT_FRAGMENT_SOURCE=`([\s\S]*?)`;",source).group(1)
        self.page.set_content('<canvas id="geo-test" width="512" height="256"></canvas>')
        result=self.page.evaluate("""({vertex,fragment})=>{
          const canvas=document.getElementById("geo-test");
          const gl=canvas.getContext("webgl2",{antialias:false,preserveDrawingBuffer:true});
          if(!gl)throw Error("Missing WebGL2 for GEO shader regression");
          const prefix=`#version 300 es
precision highp float;
#define GLOBE
vec3 projectToSphere(vec2 p){
  float lon=(p.x*2.0-1.0)*3.141592653589793;
  float lat=atan(sinh((1.0-p.y*2.0)*3.141592653589793));
  return vec3(sin(lon)*cos(lat),sin(lat),cos(lon)*cos(lat));
}
vec4 projectTileFor3D(vec2 p,float h){return vec4(p,h,1.0);}
`;
          const compile=(type,source)=>{
            const shader=gl.createShader(type);
            gl.shaderSource(shader,source);gl.compileShader(shader);
            if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
            return shader;
          };
          const width=canvas.width,height=canvas.height;
          const radius=6371000,altitude=35786000,orbitalRadius=1+altitude/radius;
          const cameraDistance=10,near=.1,far=11,scale=1.5;
          const zScale=(far+near)/(far-near),zOffset=2*far*near/(far-near);
          // Camera at (0,0,10), looking toward the origin. The far plane is
          // behind the Earth but in front of the distant satellite.
          const matrix=new Float32Array([
            scale,0,0,0, 0,scale,0,0, 0,0,-zScale,-1,
            0,0,zScale*cameraDistance-zOffset,cameraDistance
          ]);
          const point=(lon,r)=>{
            const angle=lon*Math.PI/180;
            return [r*Math.sin(angle),0,r*Math.cos(angle)];
          };
          const screenX=p=>(.5+.5*scale*p[0]/(cameraDistance-p[2]))*width;
          const limbX=(.5+.5*scale/Math.sqrt(cameraDistance**2-1))*width;
          const vao=gl.createVertexArray();gl.bindVertexArray(vao);
          const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
          function draw(lon,vs,fs){
            const v=compile(gl.VERTEX_SHADER,prefix+vs),f=compile(gl.FRAGMENT_SHADER,fs);
            const program=gl.createProgram();gl.attachShader(program,v);gl.attachShader(program,f);gl.linkProgram(program);
            if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
            gl.useProgram(program);
            const u=n=>gl.getUniformLocation(program,n);
            gl.uniformMatrix4fv(u("u_contact_globe_matrix"),false,matrix);
            gl.uniform1f(u("u_earth_radius_m"),radius);
            gl.uniform1f(u("u_globe"),1);gl.uniform1f(u("u_street"),0);
            gl.uniform3f(u("u_camera"),0,0,cameraDistance);
            const x=(lon/180+1)/2;
            gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([x,.5,0,0,x,.5,altitude,0]),gl.STATIC_DRAW);
            const pos=gl.getAttribLocation(program,"a_vertex"),mock=gl.getAttribLocation(program,"a_mock");
            gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,3,gl.FLOAT,false,16,0);
            gl.enableVertexAttribArray(mock);gl.vertexAttribPointer(mock,1,gl.FLOAT,false,16,12);
            gl.viewport(0,0,width,height);gl.disable(gl.DEPTH_TEST);
            gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
            gl.drawArrays(gl.LINES,0,2);
            const pixels=new Uint8Array(width*height*4);
            gl.readPixels(0,0,width,height,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
            if(gl.getError()!==gl.NO_ERROR)throw Error("GEO shader GPU error");
            const lit=[];
            for(let x=0;x<width;x++){
              for(let y=height/2-2;y<=height/2+2;y++){
                const i=4*(y*width+x);
                if(pixels[i+1]>100&&pixels[i+3]>100){lit.push(x);break;}
              }
            }
            gl.disableVertexAttribArray(pos);gl.disableVertexAttribArray(mock);
            gl.deleteProgram(program);gl.deleteShader(v);gl.deleteShader(f);
            const start=screenX(point(lon,1)),end=screenX(point(lon,orbitalRadius));
            return {start,end,limbX,lit,endpointDepth:cameraDistance-point(lon,orbitalRadius)[2]};
          }
          const hidden=draw(150,vertex,fragment);
          // Negative controls prove the assertions are sensitive to both faults.
          const oldDepth=draw(150,vertex.replace("gl_Position.z = 0.0;",""),fragment);
          const noOcclusion=draw(150,vertex,fragment.replace("if(t>0.0&&t<1.0&&radiusSquared<1.0-1e-6) discard;","/* intentional orbit occlusion fault */"));
          const front=draw(10,vertex,fragment);
          draw(150,vertex,fragment);
          return {hidden,oldDepth,noOcclusion,front,far};
        }""",{"vertex":vertex,"fragment":fragment})
        hidden=result["hidden"]
        self.assertGreater(hidden["endpointDepth"],result["far"])
        self.assertTrue(hidden["lit"],"Visible GEO portion vanished")
        self.assertGreaterEqual(max(hidden["lit"]),hidden["end"]-3,
                                "GEO line must reach its visible satellite endpoint")
        self.assertGreaterEqual(min(hidden["lit"]),hidden["limbX"]-2,
                                "Line leaked through Earth instead of clipping at the limb")
        self.assertLessEqual(min(hidden["lit"]),hidden["limbX"]+3,
                             "Visible line started too far outside the limb")
        old=result["oldDepth"]
        self.assertFalse(any(x>=old["end"]-3 for x in old["lit"]),
                         "Far-depth negative control did not reproduce endpoint loss")
        leak=result["noOcclusion"]
        self.assertTrue(any(x<leak["limbX"]-3 for x in leak["lit"]),
                        "Occlusion negative control did not expose hidden pixels")
        front=result["front"]
        self.assertTrue(front["lit"])
        self.assertLessEqual(min(front["lit"]),front["start"]+3,
                             "Near-facing station anchor disappeared")
        self.assertGreaterEqual(max(front["lit"]),front["end"]-3)


    def test_ui_019_rendered_orbit_nadir_contact_pixels(self):
        """Actual application scene; deterministic synthetic visual inputs.

        Other cases exercise real propagation and product APIs. Here only the
        selected position, track and product response are fixed at a known
        visible geometry, so a hidden/backside orbit cannot pass by accident.
        """
        if TARGET == "sites":
            self.skipTest("Deterministic contact visual fixture requires Compose")
        response = self.context.request.get(BASE_URL + "/api/v1/satellites/999999999/position")
        self.assertTrue(response.ok, response.text())
        state = response.json()
        fixed = datetime.fromisoformat(state["at"].replace("Z", "+00:00"))
        iso = lambda t: t.astimezone(timezone.utc).isoformat()
        lat, lon, alt = 18.0, 35.0, 1500.0
        p, l, radius = math.radians(lat), math.radians(lon), 6371 + alt
        state["position"].update(lat_deg=lat, lon_deg=lon, altitude_km=alt, heading_deg=60,
            x_ecef_km=radius*math.cos(p)*math.cos(l),
            y_ecef_km=radius*math.cos(p)*math.sin(l), z_ecef_km=radius*math.sin(p))
        state["source"]["is_mock"] = True
        sat_id, run_id = state["satellite"]["id"], state["source"]["run_id"]
        self.assertTrue(run_id)
        track = {"resolution_seconds":60, "source":{"is_mock":True}, "points":[
            {"time":iso(fixed+timedelta(minutes=m)), "lat_deg":y, "lon_deg":x,
             "altitude_km":alt, "segment":"history" if m<=0 else "prediction"}
            for m,y,x in [(-20,-8,-18),(-10,5,9),(-5,12,23),(0,lat,lon),(5,26,45),(10,32,55)]
        ]}
        station_response = self.context.request.post(BASE_URL + "/api/v1/ground-stations", data={
            "name":"QA-PIXELS-"+uuid.uuid4().hex[:8], "latitude_deg":18, "longitude_deg":0,
            "altitude_m":0, "min_elevation_deg":0, "max_range_km":None, "enabled":True})
        self.assertEqual(station_response.status, 201, station_response.text())
        station = station_response.json()
        station_url = BASE_URL + "/api/v1/ground-stations/" + str(station["id"])
        try:
            settings = self.context.request.get(BASE_URL+"/api/v1/settings").json()
            settings["map"].update(basemap="dark", space_environment=False, debug=False,
                time_scale=1, ground_stations_visible=True, ground_station_names_visible=False,
                ground_station_cones_visible=False, ground_station_contacts_visible=True)
            settings["orbit"]["direction_vector_enabled"] = False
            settings["orbit"]["path"].update(enabled=True, mode="orbit")
            self.assertEqual(self.context.request.put(BASE_URL+"/api/v1/settings", data=settings).status,200)
            window = {"start":iso(fixed-timedelta(hours=1)), "end":iso(fixed+timedelta(hours=1))}
            source_station = {**station, "geometry_key":"qa-visual-only"}
            run = {"satellite_id":sat_id,"run_id":run_id,"is_mock":True,"freshness":"fresh",
                "valid_until":window["end"],"generated_at":iso(fixed),
                "start_time":window["start"],"end_time":window["end"],"source_element_set_id":None}
            product = {"satellite_id":sat_id,"station_id":station["id"],"run_id":run_id,
                "geometry_key":"qa-visual-only","status":"ready","coverage":[window],
                "windows":[window],"completed_at":iso(fixed),"retry_at":None}
            products = {"generated_at":iso(fixed),"algorithm_version":"qa-visual-only",
                "model":"synthetic visual fixture","rf_verified":False,"stations":[source_station],
                "runs":[run],"products":[product],"missing_station_ids":[],"disabled_station_ids":[],
                "unavailable_run_ids":[],"excluded_satellite_ids":[]}
            requests = []
            def product_route(route):
                requests.append(route.request.post_data_json)
                route.fulfill(json=products)
            self.page.route(re.compile(re.escape(BASE_URL)+r"/api/v1/satellites/999999999/position\?.*"), lambda route: route.fulfill(json=state))
            self.page.route(re.compile(re.escape(BASE_URL)+r"/api/v1/satellites/999999999/track\?.*"), lambda route: route.fulfill(json=track))
            self.page.route(BASE_URL+"/api/v1/contacts/products", product_route)
            self.page.add_init_script(DRAW_PROBE)
            self.page.clock.set_fixed_time(fixed)
            canvas = self._open()
            details = self.page.get_by_role("button", name="Toggle display details")
            if details.get_attribute("aria-expanded") == "true":
                details.click()
            marker = self.page.locator(".satellite-marker")
            core = marker.locator(".satellite-core")
            anchor = self.page.locator(f".ground-station-marker[data-station-id='{station['id']}']")
            status = self.page.locator("[data-layer='ground-station-contacts']")
            expect(marker).to_have_attribute("data-visibility","visible",timeout=30000)
            expect(anchor).to_be_visible(timeout=30000)
            expect(status).to_have_attribute("data-links","1",timeout=30000)
            expect(status).to_have_attribute("data-ready","true",timeout=30000)
            self.assertTrue(requests)
            self.assertEqual(requests[-1]["station_ids"],[station["id"]])
            self.assertEqual(requests[-1]["runs"],[{"satellite_id":sat_id,"run_id":run_id}])
            self.page.wait_for_function(
                "() => window.__worldsatVisualProbe.attempted.contact>1 && window.__worldsatVisualProbe.attempted.track>1",
                timeout=30000)
            # Hide only DOM marker overlays in the line screenshots. The real
            # MapLibre canvas and its final WebGL compositing remain untouched.
            overlay_style = ".satellite-marker,.ground-station-marker{visibility:hidden!important}"
            def screenshot(name):
                return canvas.screenshot(
                    path=str(ARTIFACTS/(self._testMethodName+"-"+name+".png")),
                    animations="disabled", style=overlay_style)
            def capture(mode):
                expect(status).to_have_attribute("data-placement",mode)
                expect(status).to_have_attribute("data-links","1")
                expect(status).to_have_attribute("data-ready","true")
                if mode=="orbit":
                    expect(status).not_to_have_attribute("data-max-altitude-m","0")
                else:
                    expect(status).to_have_attribute("data-max-altitude-m","0")
                self.page.wait_for_function("""mode => {
                    const marker=document.querySelector('.satellite-marker');
                    const core=marker?.querySelector('.satellite-core');
                    if(!core)return false;
                    const a=marker.getBoundingClientRect(),b=core.getBoundingClientRect();
                    const d=Math.hypot(a.x+a.width/2-b.x-b.width/2,a.y+a.height/2-b.y-b.height/2);
                    return mode==='orbit'?d>8:d<2;
                }""",arg=mode,timeout=15000)
                marker_png = core.screenshot(path=str(ARTIFACTS/(self._testMethodName+"-"+mode+"-marker.png")))
                marker_image = Image.open(BytesIO(marker_png)).convert("RGB")
                pixel = marker_image.getpixel((marker_image.width//2,marker_image.height//2))
                self.assertGreater(min(pixel),185,"Rendered selected satellite core is not visibly bright")
                box=canvas.bounding_box()
                relative=lambda element: tuple(v-o for v,o in zip(centre(element.bounding_box()),(box["x"],box["y"])))
                gs, sat = relative(anchor), relative(core)
                on = screenshot(mode+"-on")
                # Negative control: no production changes; renderer still
                # reports ready but its real draw calls are deliberately omitted.
                before=self.page.evaluate("""() => {
                    const p=window.__worldsatVisualProbe;
                    p.suppressed=true;return {...p.skipped};
                }""")
                try:
                    self.page.wait_for_function("""before => {
                        const p=window.__worldsatVisualProbe.skipped;
                        return p.contact>before.contact && p.track>before.track;
                    }""",arg=before,timeout=15000)
                    expect(status).to_have_attribute("data-links","1")
                    expect(status).to_have_attribute("data-ready","true")
                    off=screenshot(mode+"-draws-suppressed")
                finally:
                    self.page.evaluate("() => {window.__worldsatVisualProbe.suppressed=false;}")
                roi=(min(gs[0],sat[0])-12,min(gs[1],sat[1])-12,
                     max(gs[0],sat[0])+12,max(gs[1],sat[1])+12)
                contact_on=colour_pixels(on,"contact",roi)
                contact_off=colour_pixels(off,"contact",roi)
                track_on=colour_pixels(on,"track")
                track_off=colour_pixels(off,"track")
                # Difference from the suppressed image excludes unchanged
                # background colours and other UI, not just status flags.
                require_contact_pixels(contact_on-contact_off,gs,sat)
                require_track_pixels(track_on-track_off,sat)
                with self.assertRaises(AssertionError):
                    require_contact_pixels(contact_off,gs,sat)
                with self.assertRaises(AssertionError):
                    require_track_pixels(track_off,sat)
                diff=ImageChops.difference(Image.open(BytesIO(on)).convert("RGB"),Image.open(BytesIO(off)).convert("RGB"))
                diff.save(ARTIFACTS/(self._testMethodName+"-"+mode+"-diff.png"))
                print(f"Visual {mode}: contact pixels={len(contact_on-contact_off)}, track pixels={len(track_on-track_off)}, marker offset={math.dist(centre(marker.bounding_box()),centre(core.bounding_box())):.2f}",flush=True)
            capture("orbit")
            self._settings("ORBITAL").get_by_role("button",name="NADIR",exact=True).click()
            self.page.get_by_label("Application settings").get_by_role("button",name="Close settings").click()
            capture("nadir")
        finally:
            self.context.request.delete(station_url)

    def test_ui_021_analysis_workspace_navigation(self):
        canvas = self._open()
        about = self.page.get_by_role("button", name="ABOUT", exact=True)
        expect(about).to_have_count(1)
        expect(about).to_be_visible()
        self.page.evaluate("""() => {
            window.__analysisCanvas = document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas");
            window.__analysisWidth = window.__analysisCanvas.width;
            window.__analysisHeight = window.__analysisCanvas.height;
            window.__analysisLogicalWidth = window.__analysisCanvas.clientWidth;
            window.__analysisLogicalHeight = window.__analysisCanvas.clientHeight;
        }""")
        coordinates = self.page.locator(".coordinates")
        expect(coordinates).to_contain_text(re.compile(r"Z1[.][34]"))
        # A non-default close-up must survive navigation, not zoom out to Earth.
        details = self.page.get_by_role("button", name="Toggle display details")
        if details.get_attribute("aria-expanded") == "true":
            details.click()
        canvas.hover(position={"x": 800, "y": 350})
        for _ in range(3):
            self.page.mouse.wheel(0, -600)
        self.page.wait_for_function(
            """() => {
                const m = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/);
                return m && Number(m[1]) >= 2.4 && Number(m[1]) < 17;
            }""", timeout=15000)
        # Allow the wheel animation to settle to sample the final shared zoom.
        self.page.wait_for_timeout(1000)
        closeup = float(re.search(r"Z([0-9.]+)", coordinates.inner_text()).group(1))
        nav = self.page.get_by_role("navigation", name="Workspace", exact=True)
        nav.get_by_role("link", name="Analysis", exact=True).click()
        expect(self.page).to_have_url(re.compile(r"/analysis/?$"))
        expect(nav.get_by_role("link", name="Analysis", exact=True)).to_have_attribute("aria-current", "page")
        expect(self.page.get_by_role("region", name="Orbital analysis", exact=True)).to_be_visible()
        expect(self.page.get_by_role("region", name="Geometric contact timeline", exact=True)).to_be_visible()
        expect(canvas).to_have_count(1)
        expect(about).to_have_count(1)
        expect(about).to_be_visible()
        self.page.wait_for_function("""() => {
            const canvas = document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas");
            if (canvas !== window.__analysisCanvas || canvas.clientWidth !== window.__analysisLogicalWidth ||
                canvas.clientHeight !== window.__analysisLogicalHeight) return false;
            const rect = canvas.getBoundingClientRect();
            const sx = rect.width / canvas.clientWidth, sy = rect.height / canvas.clientHeight;
            const dpr = window.devicePixelRatio || 1;
            return sx > 0 && sx < 1 && Math.abs(sx - sy) < 0.01 &&
                Math.abs(canvas.width - rect.width * dpr) < 3 &&
                Math.abs(canvas.height - rect.height * dpr) < 3;
        }""", timeout=15000)
        self.page.wait_for_function("""zoom => {
            const m = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/);
            return m && Math.abs(Number(m[1]) - zoom) < 0.11;
        }""", arg=closeup, timeout=15000)
        # A smaller browser must still contain the full logical scene at the same zoom.
        self.page.set_viewport_size({"width": 1080, "height": 700})
        self.page.wait_for_function("""() => {
            const canvas = document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas");
            const rect = canvas.getBoundingClientRect();
            const parent = document.querySelector("[data-layer='workspace-globe']").getBoundingClientRect();
            return rect.width <= parent.width + 1 && rect.height <= parent.height + 1 &&
              canvas.clientWidth > rect.width && Math.abs(rect.width/canvas.clientWidth - rect.height/canvas.clientHeight) < 0.01;
        }""")
        self.page.wait_for_function("""zoom => {
            const m = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/);
            return m && Math.abs(Number(m[1]) - zoom) < 0.11;
        }""", arg=closeup)
        self.page.set_viewport_size({"width": 1280, "height": 800})
        nav.get_by_role("link", name="Globe", exact=True).click()
        expect(self.page).to_have_url(BASE_URL + "/")
        expect(nav.get_by_role("link", name="Globe", exact=True)).to_have_attribute("aria-current", "page")
        expect(self.page.get_by_role("region", name="Orbital analysis", exact=True)).to_have_count(0)
        self.page.wait_for_function("""() => {
            const canvas = document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas");
            return canvas === window.__analysisCanvas && canvas.width === window.__analysisWidth &&
              Math.abs(canvas.getBoundingClientRect().width - canvas.clientWidth) < 1;
        }""")
        self.page.wait_for_function("""zoom => {
            const m = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/);
            return m && Math.abs(Number(m[1]) - zoom) < 0.11;
        }""", arg=closeup, timeout=15000)
        nav.get_by_role("link", name="Analysis", exact=True).click()
        expect(self.page).to_have_url(re.compile(r"/analysis/?$"))
        # History navigation also uses the retained scene; no document remount.
        self.page.evaluate("history.back()")
        expect(self.page).to_have_url(BASE_URL + "/")
        expect(nav.get_by_role("link", name="Globe", exact=True)).to_have_attribute("aria-current", "page")
        self.page.evaluate("history.forward()")
        expect(self.page).to_have_url(re.compile(r"/analysis/?$"))
        expect(nav.get_by_role("link", name="Analysis", exact=True)).to_have_attribute("aria-current", "page")
        self.assertTrue(self.page.evaluate("""() => window.__analysisCanvas === document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas")"""))
        # Scaled scene remains interactive; zoom gestures change the same camera.
        canvas.hover(position={"x": 50, "y": 70})
        for _ in range(2):
            self.page.mouse.wheel(0, 400)
        self.page.wait_for_function("""zoom => {
            const m = document.querySelector('.coordinates')?.textContent?.match(/Z([0-9.]+)/);
            return m && Number(m[1]) < zoom - 0.3;
        }""", arg=closeup, timeout=15000)
        self.page.get_by_role("button", name="Reset globe camera").click()
        expect(coordinates).to_contain_text(re.compile(r"Z1[.][34]"), timeout=15000)
        self.page.goto(BASE_URL + "/analysis", wait_until="domcontentloaded")
        expect(self.page.locator("footer")).to_contain_text("API ONLINE", timeout=45000)
        expect(self.page.locator("footer")).to_contain_text("MAP READY", timeout=45000)
        expect(self.page.get_by_role("region", name="Orbital analysis", exact=True)).to_be_visible()
        expect(canvas).to_have_count(1)
        expect(canvas).to_be_visible()
        expect(about).to_have_count(1)
        expect(about).to_be_visible()
        expect(coordinates).to_contain_text(re.compile(r"Z1[.][34]"), timeout=15000)
        self.page.wait_for_function("""() => {
            const canvas = document.querySelector("[data-layer='globe-map'] canvas.maplibregl-canvas");
            return canvas.getBoundingClientRect().width < canvas.clientWidth;
        }""", timeout=15000)
        about.click()
        expect(self.page.get_by_label("About WorldSat Monitor", exact=True)).to_be_visible()
        self.page.get_by_role("button", name="Close about panel", exact=True).click()


    def test_ui_022_analysis_shared_time_cursor(self):
        """Actual simulation UTC and timestamped position API follow the cursor."""
        canvas = self._open()
        nav = self.page.get_by_role("navigation", name="Workspace", exact=True)
        nav.get_by_role("link", name="Analysis", exact=True).click()
        expect(self.page).to_have_url(re.compile(r"/analysis/?$"))
        cursor = self.page.get_by_label("Timeline cursor UTC", exact=True)
        slider = self.page.get_by_role("slider", name="Timeline UTC cursor", exact=True)
        snapshot = self.page.get_by_label("Orbital snapshot status", exact=True)
        clock = self.page.locator("[data-simulation-utc]")
        expect(slider).to_be_enabled(timeout=15000)
        self.page.get_by_label("Timeline window", exact=True).select_option("1")
        # Pause must not unmount the already-rendered orbit or clear its vertices.
        self.page.wait_for_function("""() => {
            const scene=document.querySelector('[data-layer="workspace-scene"]');
            return Number(scene?.dataset.orbitVertices)>0 && !!scene.querySelector('.satellite-marker');
        }""", timeout=45000)
        self.page.evaluate("""() => {
            const scene=document.querySelector('[data-layer="workspace-scene"]');
            window.__pauseMarker=scene.querySelector('.satellite-marker');
            window.__pauseDrops=0;
            window.__pauseObserver=new MutationObserver(records=>{
                if (Number(scene.dataset.orbitVertices)<=0 || !scene.contains(window.__pauseMarker) ||
                    records.some(r=>r.type==='attributes' && r.attributeName==='data-orbit-vertices' && Number(r.oldValue)<=0))
                    window.__pauseDrops++;
            });
            window.__pauseObserver.observe(scene,{subtree:true,childList:true,attributes:true,attributeFilter:['data-orbit-vertices'],attributeOldValue:true});
        }""")
        self.page.get_by_role("button", name="Pause simulation", exact=True).click()
        expect(self.page.get_by_role("button", name="Resume simulation", exact=True)).to_be_visible()
        expect(snapshot).to_have_text(re.compile(r"^(Synthetic|Propagated) orbital position available$"), timeout=45000)
        initial = cursor.inner_text()
        expect(clock).to_have_attribute("data-simulation-utc", initial)
        self.page.wait_for_timeout(1200)
        expect(cursor).to_have_text(initial)
        self.assertEqual(self.page.evaluate("""() => {window.__pauseObserver.disconnect();return window.__pauseDrops;}"""),0,"Pause discarded the visible orbit geometry or marker")

        # Seek to a near-future timestamp, requiring the actual backend request.
        with self.page.expect_request(lambda req: "/api/v1/satellites/999999999/position?" in req.url, timeout=15000) as captured:
            slider.press("End")
        selected = cursor.inner_text()
        self.assertNotEqual(selected, initial)
        self.assertEqual(parse_qs(urlsplit(captured.value.url).query)["at"][0], selected)
        expect(clock).to_have_attribute("data-simulation-utc", selected)
        expect(snapshot).to_have_text(re.compile(r"^(Synthetic|Propagated) orbital position available$"), timeout=45000)
        expect(self.page.get_by_text("State UTC", exact=False)).to_contain_text(selected[:19], timeout=15000)

        # Window navigation seeks the actual cursor by exactly one window.
        for button, delta in [("Next window", 3600), ("Previous window", -3600)]:
            previous = cursor.inner_text()
            with self.page.expect_request(lambda req: "/api/v1/satellites/999999999/position?" in req.url, timeout=15000) as captured:
                self.page.get_by_role("button", name=button, exact=True).click()
            selected = cursor.inner_text()
            self.assertEqual(parse_qs(urlsplit(captured.value.url).query)["at"][0], selected)
            self.assertEqual(self.page.evaluate("([a,b]) => (Date.parse(a)-Date.parse(b))/1000",[selected,previous]),delta)
            expect(snapshot).to_have_text(re.compile(r"^(Synthetic|Propagated) orbital position available$"), timeout=45000)
        with self.page.expect_request(lambda req: "/api/v1/satellites/999999999/position?" in req.url, timeout=15000) as captured:
            self.page.get_by_role("button", name="Seek window center", exact=True).click()
        selected = cursor.inner_text()
        self.assertEqual(parse_qs(urlsplit(captured.value.url).query)["at"][0], selected)
        expect(snapshot).to_have_text(re.compile(r"^(Synthetic|Propagated) orbital position available$"), timeout=45000)
        self.page.get_by_role("button", name="Center window on cursor", exact=True).click()
        expect(cursor).to_have_text(selected)

        # Navigation and collapsed/resized viewport retain one canvas and time.
        self.page.evaluate("""() => {window.__cursorCanvas=document.querySelector('[data-layer="globe-map"] canvas.maplibregl-canvas')}""")
        edge = self.page.get_by_role("separator", name="Resize miniature width", exact=True)
        size_before = int(edge.get_attribute("aria-valuenow"))
        box = edge.bounding_box()
        self.assertIsNotNone(box)
        x, y = box["x"]+box["width"]/2, box["y"]+box["height"]/2
        self.page.mouse.move(x,y)
        self.page.mouse.down()
        try:
            self.page.mouse.move(x+100,y,steps=8)
            expect(canvas).to_be_visible()
        finally:
            self.page.mouse.up()
        size_after = int(edge.get_attribute("aria-valuenow"))
        self.assertGreater(size_after,size_before)
        self.page.wait_for_function("""() => {
            const c=document.querySelector('[data-layer="globe-map"] canvas.maplibregl-canvas');
            return Math.abs(c.width - c.getBoundingClientRect().width * (window.devicePixelRatio||1)) < 3;
        }""", timeout=15000)
        self.page.get_by_role("button", name="Hide globe", exact=True).click()
        expect(canvas).not_to_be_visible()
        self.page.get_by_role("button", name="Show globe", exact=True).click()
        expect(canvas).to_be_visible()
        nav.get_by_role("link", name="Globe", exact=True).click()
        expect(clock).to_have_attribute("data-simulation-utc", selected)
        nav.get_by_role("link", name="Analysis", exact=True).click()
        expect(cursor).to_have_text(selected)
        expect(self.page.get_by_label("Timeline window", exact=True)).to_have_value("1")
        expect(self.page.get_by_role("separator", name="Resize miniature width", exact=True)).to_have_attribute("aria-valuenow",str(size_after))
        self.assertTrue(self.page.evaluate("""() => window.__cursorCanvas === document.querySelector('[data-layer="globe-map"] canvas.maplibregl-canvas')"""))

        # Negative control: no coverage at a new cursor may not display the old position.
        pattern = re.compile(r"/api/v1/satellites/999999999/position\?.*")
        self.page.route(pattern, lambda route: route.fulfill(status=404, json={"detail":"No orbital coverage at requested UTC"}))
        try:
            slider.press("Home")
            missing = cursor.inner_text()
            self.assertNotEqual(missing, selected)
            expect(snapshot).to_have_text("Orbital positions unavailable at cursor", timeout=15000)
            expect(self.page.locator(".satellite-marker")).to_have_count(0)
            expect(clock).to_have_attribute("data-simulation-utc", missing)
        finally:
            self.page.unroute(pattern)
        self.page.get_by_role("button", name="Resume simulation", exact=True).click()
        expect(self.page.get_by_role("button", name="Pause simulation", exact=True)).to_be_visible()
        self.page.wait_for_function("""old => document.querySelector('[data-simulation-utc]')?.dataset.simulationUtc !== old""", arg=missing)
        self.page.get_by_role("button", name="Current UTC", exact=True).click()
        self.page.wait_for_function("""() => Math.abs(Date.parse(document.querySelector('[data-simulation-utc]')?.dataset.simulationUtc) - Date.now()) < 4000""")
        expect(snapshot).to_have_text(re.compile(r"^(Synthetic|Propagated) orbital position available$"), timeout=45000)
        expect(self.page.get_by_role("region", name="Geometric contact timeline", exact=True)).to_be_visible()

    def test_ui_023_analysis_backend_contact_timeline(self):
        """Actual backend contact products create selectable visibility intervals."""
        if TARGET=="sites":
            self.skipTest("Sites explicitly does not support contact products")
        self._open()
        state=self.context.request.get(BASE_URL+"/api/v1/satellites/999999999/position").json()
        position=state["position"]
        name="QA-TIMELINE-"+uuid.uuid4().hex[:8]
        created=self.context.request.post(BASE_URL+"/api/v1/ground-stations",data={
            "name":name,"latitude_deg":position["lat_deg"],"longitude_deg":position["lon_deg"],
            "altitude_m":0,"min_elevation_deg":0,"max_range_km":None,"enabled":True})
        self.assertEqual(created.status,201,created.text())
        station_id=created.json()["id"]
        try:
            settings=self.context.request.get(BASE_URL+"/api/v1/settings").json()
            settings["map"]["ground_stations_visible"]=False
            self.assertEqual(self.context.request.put(BASE_URL+"/api/v1/settings",data=settings).status,200)
            self._open()
            nav=self.page.get_by_role("navigation", name="Workspace", exact=True)
            nav.get_by_role("link", name="Analysis", exact=True).click()
            timeline=self.page.get_by_role("region",name="Geometric contact timeline",exact=True)
            expect(timeline).to_be_visible()
            station_select=timeline.get_by_label("Contact timeline station",exact=True)
            expect(station_select.locator("option",has_text=name)).to_have_count(1,timeout=30000)
            station_select.select_option(str(station_id))
            row=timeline.locator(f'[data-timeline-station="{station_id}"]')
            expect(row).to_have_attribute("data-timeline-status","ready",timeout=90000)
            expect(row).to_contain_text("synthetic fixture")
            visible=row.get_by_role("button",name=re.compile("Visibility "+name))
            expect(visible.first).to_be_visible(timeout=30000)
            visible.first.click()
            expect(self.page.get_by_role("region",name="Selected contact interval",exact=True)).to_contain_text("not RF-verified")
            expect(self.page.get_by_role("button",name="Resume simulation",exact=True)).to_be_visible()
            nav.get_by_role("link",name="Globe",exact=True).click()
            nav.get_by_role("link",name="Analysis",exact=True).click()
            expect(station_select).to_have_value(str(station_id))
        finally:
            self.context.request.delete(BASE_URL+"/api/v1/ground-stations/"+str(station_id))
