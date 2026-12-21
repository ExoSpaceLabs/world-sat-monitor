"""Run all browser scenarios, or one exhaustive, non-overlapping CI shard."""
from __future__ import annotations

import argparse
from collections import Counter
import sys
import time
import unittest

from test_browser import BrowserSmokeTests

SHARDS = {
    "core": [
        "test_ui_001_browser_boot_and_panel_clicks",
        "test_ui_004_005_shadow_opacity_changes_actual_globe_pixels",
        "test_ui_005b_equinox_night_is_dark_and_noon_is_sunlit",
        "test_ui_007_manager_create_reload_delete",
        "test_ui_006_reset_view_restores_camera_zoom",
        "test_ui_008_group_creation_membership_display_and_cleanup",
        "test_ui_009_orbit_controls_persist_after_reload",
        "test_ui_010_group_create_failure_is_visible_and_non_destructive",
        "test_ui_011_mobile_controls_and_panels_fit_viewport",
        "test_ui_015_street_with_mixed_visibility_volumes_and_restart",
        "test_ui_016_contact_api_persisted_ecef_snapshot",
        "test_ui_021_analysis_workspace_navigation",
        "test_ui_022_analysis_shared_time_cursor",
        "test_ui_023_analysis_backend_contact_timeline"
    ],
    "volumes": [
        "test_ui_003_basemap_button_changes_rendered_pixels",
        "test_ui_014_ground_station_cones_render_and_persist",
        "test_ui_018_contact_geo_far_endpoint_and_earth_occlusion_pixels"
    ],
    "contacts": [
        "test_ui_013_ground_station_management_and_rendering",
        "test_ui_020_catalogue_import_and_source_ownership_ui",
        "test_ui_017_live_contact_lines_independent_of_cones_and_station_scope",
        "test_ui_019_rendered_orbit_nadir_contact_pixels"
    ]
}

def validate_shards():
    discovered = unittest.defaultTestLoader.getTestCaseNames(BrowserSmokeTests)
    assigned = [name for shard in SHARDS.values() for name in shard]
    if not discovered or Counter(discovered) != Counter(assigned):
        raise SystemExit(f"Browser shard coverage mismatch: discovered={discovered}, assigned={assigned}")
    return discovered


class TimedResult(unittest.TextTestResult):
    def startTest(self, test):
        self.started_at = time.perf_counter()
        super().startTest(test)
        # Separate the unittest description from the parseable timing line.
        self.stream.flush()

    def stopTest(self, test):
        duration = time.perf_counter() - self.started_at
        super().stopTest(test)
        print(f"TIMING {test._testMethodName} {duration:.3f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", choices=["all", *SHARDS], default="all")
    parser.add_argument("--list", action="store_true", help="Validate and list selected tests without opening a browser")
    args = parser.parse_args()
    discovered = validate_shards()
    names = discovered if args.shard == "all" else SHARDS[args.shard]
    print(f"Browser shard {args.shard}: {len(names)}/{len(discovered)} scenarios", flush=True)
    if args.list:
        print("\n".join(names))
        return 0
    suite = unittest.TestSuite(BrowserSmokeTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2, resultclass=TimedResult).run(suite)
    return 0 if result.wasSuccessful() and result.testsRun == len(names) else 1


if __name__ == "__main__":
    sys.exit(main())
