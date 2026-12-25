#!/usr/bin/env python3
"""
Test suite for flintwave-kdh-flasher.

Run all tests:
    python3 tests.py

Run specific test class:
    python3 -m pytest tests.py::TestCRC -v

Run with coverage (if pytest-cov installed):
    python3 -m pytest tests.py --cov=flash_firmware --cov-report=term-missing
"""

import os
import math
import json
import struct
import sys
import tempfile
import types
import unittest

import flash_firmware as fw


class TestCRC(unittest.TestCase):
    """CRC-16/CCITT implementation tests."""

    def test_empty(self):
        self.assertEqual(fw.crc16_ccitt(b""), 0x0000)

    def test_single_byte(self):
        result = fw.crc16_ccitt(b"\x00")
        self.assertIsInstance(result, int)
        self.assertTrue(0 <= result <= 0xFFFF)

    def test_known_value(self):
        # "123456789" is the standard CRC-16/CCITT test vector
        # CRC-16/CCITT (poly 0x1021, init 0x0000) of "123456789" = 0x31C3
        self.assertEqual(fw.crc16_ccitt(b"123456789"), 0x31C3)

    def test_bootloader_string(self):
        result = fw.crc16_ccitt(b"BOOTLOADER")
        self.assertIsInstance(result, int)
        self.assertTrue(0 <= result <= 0xFFFF)

    def test_all_zeros(self):
        result = fw.crc16_ccitt(b"\x00" * 1024)
        self.assertIsInstance(result, int)

    def test_all_ones(self):
        result = fw.crc16_ccitt(b"\xff" * 1024)
        self.assertIsInstance(result, int)

    def test_deterministic(self):
        data = os.urandom(256)
        self.assertEqual(fw.crc16_ccitt(data), fw.crc16_ccitt(data))


class TestPacketBuilding(unittest.TestCase):
    """Packet construction tests."""

    def test_header_and_trailer(self):
        pkt = fw.build_packet(0x01, 0x00)
        self.assertEqual(pkt[0], 0xAA)
        self.assertEqual(pkt[-1], 0xEF)

    def test_minimum_packet_size(self):
        # No data: AA + cmd + seed + lenH + lenL + crcH + crcL + EF = 8
        pkt = fw.build_packet(0x01, 0x00)
        self.assertEqual(len(pkt), 8)

    def test_command_and_seed(self):
        pkt = fw.build_packet(0x42, 0x05)
        self.assertEqual(pkt[1], 0x42)
        self.assertEqual(pkt[2], 0x05)

    def test_data_length_encoding(self):
        data = b"BOOTLOADER"  # 10 bytes
        pkt = fw.build_packet(0x01, 0x00, data)
        length = (pkt[3] << 8) | pkt[4]
        self.assertEqual(length, 10)

    def test_data_in_packet(self):
        data = b"BOOTLOADER"
        pkt = fw.build_packet(0x01, 0x00, data)
        self.assertEqual(pkt[5:15], data)

    def test_crc_validates(self):
        data = b"BOOTLOADER"
        pkt = fw.build_packet(0x01, 0x00, data)
        payload = pkt[1:-3]  # cmd + seed + len + data
        crc_in_pkt = (pkt[-3] << 8) | pkt[-2]
        self.assertEqual(fw.crc16_ccitt(payload), crc_in_pkt)

    def test_1024_byte_chunk(self):
        chunk = os.urandom(1024)
        pkt = fw.build_packet(fw.CMD_UPDATE, 0, chunk)
        # 8 bytes overhead + 1024 data = 1032
        self.assertEqual(len(pkt), 1032)
        # Verify CRC
        payload = pkt[1:-3]
        crc_in_pkt = (pkt[-3] << 8) | pkt[-2]
        self.assertEqual(fw.crc16_ccitt(payload), crc_in_pkt)

    def test_all_commands(self):
        for cmd in [fw.CMD_HANDSHAKE, fw.CMD_UPDATE, fw.CMD_UPDATE_DATA_PACKAGES,
                    fw.CMD_INTO_BOOT, fw.CMD_UPDATE_END]:
            pkt = fw.build_packet(cmd, 0)
            self.assertEqual(pkt[0], 0xAA)
            self.assertEqual(pkt[-1], 0xEF)
            self.assertEqual(pkt[1], cmd)

    def test_seed_wrapping(self):
        pkt = fw.build_packet(fw.CMD_UPDATE, 255, b"\x00" * 1024)
        self.assertEqual(pkt[2], 255)

    def test_known_handshake_packet(self):
        """Verify the handshake packet matches the expected hex from dry run."""
        pkt = fw.build_packet(fw.CMD_HANDSHAKE, 0, b"BOOTLOADER")
        self.assertEqual(pkt.hex(), "aa0100000a424f4f544c4f4144455252abef")

    def test_known_into_boot_packet(self):
        pkt = fw.build_packet(fw.CMD_INTO_BOOT, 0)
        self.assertEqual(pkt.hex(), "aa4200000083f4ef")

    def test_known_end_packet(self):
        pkt = fw.build_packet(fw.CMD_UPDATE_END, 0)
        self.assertEqual(pkt.hex(), "aa45000000d2d9ef")


class TestFirmwareValidation(unittest.TestCase):
    """Firmware file validation tests."""

    def _make_firmware(self, sp=0x200078E0, reset=0x08001185, size=1024):
        """Create a minimal valid firmware blob."""
        header = struct.pack("<II", sp, reset)
        padding = b"\x00" * (size - len(header))
        return header + padding

    def test_valid_firmware(self):
        firmware = self._make_firmware()
        # Should not raise
        fw.validate_firmware(firmware, "test.kdhx")

    def test_too_small(self):
        with self.assertRaises(ValueError) as ctx:
            fw.validate_firmware(b"\x00" * 100, "test.kdhx")
        self.assertIn("too small", str(ctx.exception))

    def test_too_large(self):
        firmware = self._make_firmware(size=fw.MAX_FIRMWARE_BYTES + 1)
        with self.assertRaises(ValueError) as ctx:
            fw.validate_firmware(firmware, "test.kdhx")
        self.assertIn("too large", str(ctx.exception))

    def test_too_many_chunks(self):
        # 256 * 1024 = 262144 bytes, needs 256 chunks > MAX_CHUNKS (255)
        firmware = self._make_firmware(size=256 * 1024)
        with self.assertRaises(ValueError) as ctx:
            fw.validate_firmware(firmware, "test.kdhx")
        self.assertIn("chunks", str(ctx.exception))

    def test_invalid_stack_pointer(self):
        firmware = self._make_firmware(sp=0x00000000)
        with self.assertRaises(ValueError) as ctx:
            fw.validate_firmware(firmware, "test.kdhx")
        self.assertIn("stack pointer", str(ctx.exception).lower())

    def test_invalid_reset_handler(self):
        firmware = self._make_firmware(reset=0x00000000)
        with self.assertRaises(ValueError) as ctx:
            fw.validate_firmware(firmware, "test.kdhx")
        self.assertIn("reset handler", str(ctx.exception).lower())

    def test_max_valid_size(self):
        # 255 chunks * 1024 = 261120 bytes — should be fine
        firmware = self._make_firmware(size=255 * 1024)
        fw.validate_firmware(firmware, "test.kdhx")

    def test_chunk_count_boundary(self):
        firmware = self._make_firmware(size=255 * 1024)
        total_chunks = math.ceil(len(firmware) / 1024)
        self.assertEqual(total_chunks, 255)
        self.assertLessEqual(total_chunks, fw.MAX_CHUNKS)


class TestPacketRoundTrip(unittest.TestCase):
    """Verify packets can be built and self-verified."""

    def test_handshake_roundtrip(self):
        pkt = fw.build_packet(fw.CMD_HANDSHAKE, 0, b"BOOTLOADER")
        # Parse it back
        self.assertEqual(pkt[0], fw.HEADER)
        self.assertEqual(pkt[-1], fw.TRAILER)
        cmd = pkt[1]
        seed = pkt[2]
        data_len = (pkt[3] << 8) | pkt[4]
        data = pkt[5:5 + data_len]
        crc_recv = (pkt[5 + data_len] << 8) | pkt[5 + data_len + 1]
        crc_calc = fw.crc16_ccitt(pkt[1:5 + data_len])
        self.assertEqual(cmd, fw.CMD_HANDSHAKE)
        self.assertEqual(seed, 0)
        self.assertEqual(data, b"BOOTLOADER")
        self.assertEqual(crc_recv, crc_calc)

    def test_all_chunks_of_random_firmware(self):
        """Simulate a full firmware flash packet sequence."""
        firmware = self._make_firmware(size=10 * 1024 + 500)
        total_chunks = math.ceil(len(firmware) / 1024)
        self.assertEqual(total_chunks, 11)

        for i in range(total_chunks):
            chunk = firmware[i * 1024:(i + 1) * 1024]
            pkt = fw.build_packet(fw.CMD_UPDATE, i & 0xFF, chunk)
            # Verify structure
            self.assertEqual(pkt[0], fw.HEADER)
            self.assertEqual(pkt[-1], fw.TRAILER)
            self.assertEqual(pkt[1], fw.CMD_UPDATE)
            self.assertEqual(pkt[2], i & 0xFF)
            # Verify CRC
            data_len = (pkt[3] << 8) | pkt[4]
            payload = pkt[1:5 + data_len]
            crc_recv = (pkt[5 + data_len] << 8) | pkt[5 + data_len + 1]
            self.assertEqual(fw.crc16_ccitt(payload), crc_recv)
            # Verify data
            self.assertEqual(pkt[5:5 + data_len], chunk)

    def _make_firmware(self, size=1024):
        header = struct.pack("<II", 0x200078E0, 0x08001185)
        return header + os.urandom(size - len(header))


class TestResponseParsing(unittest.TestCase):
    """Test response buffer safety limits."""

    def test_max_response_data_constant(self):
        self.assertGreater(fw.MAX_RESPONSE_DATA, 0)
        self.assertLessEqual(fw.MAX_RESPONSE_DATA, 256)

    def test_safety_limits_defined(self):
        self.assertGreater(fw.MAX_FIRMWARE_BYTES, 0)
        self.assertGreater(fw.MIN_FIRMWARE_BYTES, 0)
        self.assertGreater(fw.MAX_CHUNKS, 0)
        self.assertLessEqual(fw.MAX_CHUNKS, 255)


class TestDryRun(unittest.TestCase):
    """Test dry run with actual firmware file if available."""

    FIRMWARE_PATH = os.path.expanduser(
        "~/baofeng-firmware/F8HPPRO-V53-Update-Bundle/BTECH_V0.53_260116.kdhx"
    )

    @unittest.skipUnless(
        os.path.exists(FIRMWARE_PATH),
        "Firmware file not available"
    )
    def test_dry_run_real_firmware(self):
        result = fw.dry_run(self.FIRMWARE_PATH)
        self.assertTrue(result)

    def test_dry_run_synthetic_firmware(self):
        header = struct.pack("<II", 0x200078E0, 0x08001185)
        firmware = header + os.urandom(50 * 1024 - len(header))

        with tempfile.NamedTemporaryFile(suffix=".kdhx", delete=False) as f:
            f.write(firmware)
            path = f.name

        try:
            result = fw.dry_run(path)
            self.assertTrue(result)
        finally:
            os.unlink(path)

    def test_dry_run_invalid_file(self):
        with tempfile.NamedTemporaryFile(suffix=".kdhx", delete=False) as f:
            f.write(b"\x00" * 100)
            path = f.name

        try:
            result = fw.dry_run(path)
            self.assertFalse(result)
        finally:
            os.unlink(path)


class TestRadioDefinitions(unittest.TestCase):
    """Validate radios.json structure."""

    def setUp(self):
        radios_path = os.path.join(os.path.dirname(__file__), "radios.json")
        with open(radios_path) as f:
            self.data = json.load(f)
        self.radios = self.data["radios"]
        self.variant_groups = self.data.get("variant_groups", {})
        self.ids = {r["id"] for r in self.radios}

    def test_has_radios(self):
        self.assertGreater(len(self.radios), 0)

    def test_required_fields(self):
        required = ["id", "name", "manufacturer", "model_type",
                     "bootloader_keys", "connector", "tested"]
        for radio in self.radios:
            for field in required:
                self.assertIn(field, radio, f"Radio {radio.get('id', '?')} missing '{field}'")

    def test_unique_ids(self):
        ids = [r["id"] for r in self.radios]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate radio IDs found")

    def test_model_types_are_strings(self):
        for radio in self.radios:
            self.assertIsInstance(radio["model_type"], str)
            self.assertGreater(len(radio["model_type"]), 0)

    def test_firmware_urls_are_https_or_null(self):
        for radio in self.radios:
            url = radio.get("firmware_url")
            if url is not None:
                self.assertTrue(url.startswith("https://"),
                                f"Radio {radio['id']} has non-HTTPS URL: {url}")

    def test_tested_is_bool(self):
        for radio in self.radios:
            self.assertIsInstance(radio["tested"], bool)

    # --- Variant-group integrity (additive schema) -------------------------

    def test_member_variant_group_references_exist(self):
        """Every member's variant_group names a real top-level group."""
        for radio in self.radios:
            gid = radio.get("variant_group")
            if gid is None:
                continue
            self.assertIn(gid, self.variant_groups,
                          f"Radio {radio['id']} references unknown "
                          f"variant_group {gid!r}")

    def test_variant_group_options_resolve_to_distinct_real_ids(self):
        """Each group's options map to real, distinct radio ids."""
        for gid, group in self.variant_groups.items():
            options = group.get("options", [])
            self.assertIsInstance(options, list,
                                  f"{gid} options must be an ordered list")
            option_ids = [o["radio_id"] for o in options]
            for rid in option_ids:
                self.assertIn(rid, self.ids,
                              f"{gid} option radio_id {rid!r} is not a radio")
            self.assertEqual(len(option_ids), len(set(option_ids)),
                             f"{gid} has duplicate option radio_ids")

    def test_variant_group_members_all_share_the_group(self):
        """Every radio_id an option points at actually carries that group."""
        group_of = {r["id"]: r.get("variant_group") for r in self.radios}
        for gid, group in self.variant_groups.items():
            for opt in group.get("options", []):
                rid = opt["radio_id"]
                self.assertEqual(group_of.get(rid), gid,
                                 f"{rid} is an option of {gid} but its "
                                 f"variant_group is {group_of.get(rid)!r}")


class TestVariantGroups(unittest.TestCase):
    """Validate the top-level variant_groups block: each group must carry the
    identification prose, a confirm link, and at least two answer options so
    the walkthrough is well-formed."""

    def setUp(self):
        radios_path = os.path.join(os.path.dirname(__file__), "radios.json")
        with open(radios_path) as f:
            self.data = json.load(f)
        self.variant_groups = self.data.get("variant_groups", {})

    def test_each_group_has_question_and_steps(self):
        for gid, group in self.variant_groups.items():
            for field in ("question", "steps"):
                val = group.get(field)
                self.assertIsInstance(val, str, f"{gid}.{field} must be a string")
                self.assertTrue(val.strip(), f"{gid}.{field} must be non-empty")

    def test_each_group_has_firmware_page(self):
        for gid, group in self.variant_groups.items():
            page = group.get("firmware_page")
            self.assertIsInstance(page, str, f"{gid} needs a firmware_page")
            self.assertTrue(page.startswith("https://"),
                            f"{gid} firmware_page must be HTTPS")

    def test_each_group_has_at_least_two_options(self):
        for gid, group in self.variant_groups.items():
            self.assertGreaterEqual(len(group.get("options", [])), 2,
                                    f"{gid} needs at least two variant options")


class TestDownloader(unittest.TestCase):
    """Test firmware download safety checks."""

    def test_url_validation_https_only(self):
        import firmware_download as dl
        with self.assertRaises(ValueError):
            dl.validate_url("http://baofengtech.com/file.zip")

    def test_url_validation_allowed_domains(self):
        import firmware_download as dl
        # Should not raise
        dl.validate_url("https://baofengtech.com/file.zip")
        dl.validate_url("https://www.baofengtech.com/file.zip")
        dl.validate_url("https://www.radtels.com/file.zip")

    def test_url_validation_blocked_domains(self):
        import firmware_download as dl
        with self.assertRaises(ValueError):
            dl.validate_url("https://evil.com/file.zip")

    def test_url_validation_path_traversal(self):
        import firmware_download as dl
        with self.assertRaises(ValueError):
            dl.validate_url("https://baofengtech.com/../../../etc/passwd")

    def test_load_radios(self):
        import firmware_download as dl
        radios = dl.load_radios()
        self.assertIsInstance(radios, list)
        self.assertGreater(len(radios), 0)

    def test_get_radio_by_id(self):
        import firmware_download as dl
        radio = dl.get_radio_by_id("bf-f8hp-pro")
        self.assertIsNotNone(radio)
        self.assertEqual(radio["name"], "BTECH BF-F8HP Pro (NRF)")

    def test_get_radio_by_id_unknown(self):
        import firmware_download as dl
        radio = dl.get_radio_by_id("nonexistent-radio")
        self.assertIsNone(radio)


class TestFirmwareVariantSelection(unittest.TestCase):
    """Hardware-variant firmware safety: vendors ship bundles containing
    several non-interchangeable .kdhx files (BF-F8HP Pro NRF vs NRFB), so the
    downloader must resolve a radio's pattern to exactly one file and refuse
    to guess otherwise.
    """

    # The actual contents of BaofengTech's F8HPPRO-V53-Update-Bundle.zip
    # after the 2026-07 repack that split the firmware per hardware version.
    F8HP_BUNDLE_FILES = [
        "NRF_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx",
        "NRFB_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx",
    ]

    def test_f8hp_variant_patterns_each_match_exactly_one_file(self):
        import fnmatch
        import firmware_download as dl
        for radio_id, expected in (
            ("bf-f8hp-pro", "NRF_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx"),
            ("bf-f8hp-pro-nrfb", "NRFB_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx"),
        ):
            radio = dl.get_radio_by_id(radio_id)
            self.assertIsNotNone(radio, f"{radio_id} missing from radios.json")
            pattern = radio["firmware_filename_pattern"]
            matches = [f for f in self.F8HP_BUNDLE_FILES
                       if fnmatch.fnmatch(f, pattern)]
            self.assertEqual(matches, [expected],
                             f"{radio_id} pattern {pattern!r} must match "
                             f"exactly its own variant file")

    def test_select_single_match_returns_it(self):
        import firmware_download as dl
        path = "/tmp/NRF_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx"
        self.assertEqual(dl.select_firmware_file([path], "NRF_ONLY_*.kdhx"), path)

    def test_select_multiple_matches_raises_and_names_files(self):
        import firmware_download as dl
        paths = ["/tmp/" + f for f in self.F8HP_BUNDLE_FILES]
        with self.assertRaises(ValueError) as ctx:
            dl.select_firmware_file(paths, "*.kdhx")
        msg = str(ctx.exception)
        for f in self.F8HP_BUNDLE_FILES:
            self.assertIn(f, msg)
        self.assertIn("NOT", msg)  # non-interchangeable warning present

    def test_select_no_match_raises_and_lists_bundle_contents(self):
        import firmware_download as dl
        with self.assertRaises(ValueError) as ctx:
            dl.select_firmware_file([], "BTECH_V*.kdhx",
                                    available=self.F8HP_BUNDLE_FILES)
        msg = str(ctx.exception)
        for f in self.F8HP_BUNDLE_FILES:
            self.assertIn(f, msg)

    def test_extract_zip_with_variant_pattern(self):
        """End-to-end through the real zip extractor: a bundle holding both
        variants plus junk yields exactly the requested variant."""
        import tempfile
        import zipfile as zf_mod
        import firmware_download as dl
        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "bundle.zip")
            with zf_mod.ZipFile(bundle, "w") as zf:
                for name in self.F8HP_BUNDLE_FILES:
                    zf.writestr(f"F8HPPRO_V53_Update_Bundle/{name}", b"fw")
                zf.writestr("F8HPPRO_V53_Update_Bundle/.DS_Store", b"junk")
                zf.writestr("F8HPPRO_V53_Update_Bundle/manual.pdf", b"junk")
            extracted = dl.extract_kdhx(bundle, "NRF_ONLY_*.kdhx")
            self.assertEqual(
                [os.path.basename(p) for p in extracted],
                ["NRF_ONLY_BF-F8HP-PRO_FIRMWARE_V0.53.kdhx"])
            self.assertEqual(sorted(dl.list_archive_kdhx(bundle)),
                             sorted(self.F8HP_BUNDLE_FILES))


class TestVariantResolution(unittest.TestCase):
    """The group-aware selection helpers in firmware_download: they must
    resolve a chosen answer to a concrete member id and refuse to produce any
    firmware id for the unknown / "I'm not sure" path."""

    def setUp(self):
        import firmware_download as dl
        self.dl = dl
        self.groups = dl.load_variant_groups()

    def test_load_variant_groups_is_dict(self):
        self.assertIsInstance(self.groups, dict)

    def test_get_variant_group_unknown_is_none(self):
        self.assertIsNone(self.dl.get_variant_group("does-not-exist"))
        self.assertIsNone(self.dl.get_variant_group(None))

    def test_variant_members_follow_option_order(self):
        for gid, group in self.groups.items():
            expected = [o["radio_id"] for o in group.get("options", [])]
            self.assertEqual(self.dl.variant_members(gid), expected)

    def test_variant_members_unknown_group_is_empty(self):
        self.assertEqual(self.dl.variant_members("nope"), [])

    def test_resolve_variant_returns_concrete_member(self):
        for gid, group in self.groups.items():
            for opt in group.get("options", []):
                rid = opt["radio_id"]
                resolved = self.dl.resolve_variant(gid, rid)
                self.assertIsNotNone(resolved)
                self.assertEqual(resolved["id"], rid)

    def test_resolve_variant_unknown_or_not_sure_is_none(self):
        # None (unanswered / "I'm not sure") and a foreign id both refuse to
        # resolve — the caller gets no firmware id to act on.
        for gid in self.groups:
            self.assertIsNone(self.dl.resolve_variant(gid, None))
            self.assertIsNone(self.dl.resolve_variant(gid, "generic"))
            self.assertIsNone(self.dl.resolve_variant(gid, "__unsure__"))

    def test_resolve_variant_unknown_group_is_none(self):
        self.assertIsNone(self.dl.resolve_variant("nope", "bf-f8hp-pro"))


class TestRadioBootloaderKeys(unittest.TestCase):
    """Verify all radios have usable bootloader key info."""

    def setUp(self):
        radios_path = os.path.join(os.path.dirname(__file__), "radios.json")
        with open(radios_path) as f:
            self.radios = json.load(f)["radios"]

    def test_bootloader_keys_not_empty(self):
        for radio in self.radios:
            self.assertIsInstance(radio["bootloader_keys"], str)
            self.assertGreater(len(radio["bootloader_keys"]), 0,
                               f"Radio {radio['id']} has empty bootloader_keys")

    def test_connector_not_empty(self):
        for radio in self.radios:
            self.assertIsInstance(radio["connector"], str)
            self.assertGreater(len(radio["connector"]), 0)


class TestUpdater(unittest.TestCase):
    """Test auto-updater module."""

    def test_get_local_commit(self):
        import updater
        commit = updater.get_local_commit()
        # Should return a 40-char hex string if in a git repo
        if commit:
            self.assertEqual(len(commit), 40)
            self.assertTrue(all(c in "0123456789abcdef" for c in commit))

    def test_repo_dir_exists(self):
        import updater
        self.assertTrue(os.path.isdir(updater.REPO_DIR))


class TestUpdaterFlatpak(unittest.TestCase):
    """Inside a Flatpak sandbox the updater must never try to replace the binary."""

    def setUp(self):
        import updater
        self.updater = updater
        self._env = os.environ.get("FLATPAK_ID")
        self._frozen = getattr(sys, "frozen", None)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("FLATPAK_ID", None)
        else:
            os.environ["FLATPAK_ID"] = self._env
        if self._frozen is None:
            if hasattr(sys, "frozen"):
                del sys.frozen
        else:
            sys.frozen = self._frozen

    def test_detects_flatpak_via_env(self):
        os.environ["FLATPAK_ID"] = "io.github.flintwave.FlintWaveFlash"
        self.assertTrue(self.updater.is_flatpak())

    def test_no_auto_install_in_flatpak(self):
        os.environ["FLATPAK_ID"] = "io.github.flintwave.FlintWaveFlash"
        sys.frozen = True  # would otherwise allow a Linux in-place swap
        self.assertFalse(self.updater.can_auto_install())

    def test_install_mode_is_flatpak(self):
        os.environ["FLATPAK_ID"] = "io.github.flintwave.FlintWaveFlash"
        sys.frozen = True
        self.assertEqual(self.updater.install_mode(), "flatpak")
        self.assertIsNone(self.updater.install_target())

    def test_apply_staged_update_noop_in_flatpak(self):
        os.environ["FLATPAK_ID"] = "io.github.flintwave.FlintWaveFlash"
        sys.frozen = True
        self.assertFalse(self.updater.apply_staged_update())

    def test_releases_url_still_available(self):
        self.assertTrue(self.updater.get_releases_url().startswith("https://github.com/"))


class TestUpdaterAutoUpdate(unittest.TestCase):
    """Test auto-updater install helpers."""

    def test_asset_patterns_complete(self):
        import updater
        self.assertIn("linux_appimage", updater.ASSET_PATTERNS)
        self.assertIn("windows_exe", updater.ASSET_PATTERNS)
        self.assertIn("macos_dmg", updater.ASSET_PATTERNS)

    def test_can_auto_install_git(self):
        import updater
        orig_git, orig_fp = updater.is_git_install, updater.is_flatpak
        try:
            updater.is_git_install = lambda: True
            updater.is_flatpak = lambda: False
            self.assertTrue(updater.can_auto_install())
        finally:
            updater.is_git_install, updater.is_flatpak = orig_git, orig_fp

    def test_get_current_executable_not_frozen(self):
        import updater
        orig = updater.is_frozen
        try:
            updater.is_frozen = lambda: False
            self.assertIsNone(updater.get_current_executable())
        finally:
            updater.is_frozen = orig


class TestVersionConsistency(unittest.TestCase):
    """Verify version string exists in GUI code."""

    def test_version_format(self):
        """Version should be in YY.MM.N format."""
        import re
        gui_path = os.path.join(os.path.dirname(__file__), "version.py")
        with open(gui_path) as f:
            content = f.read()
        matches = re.findall(r'VERSION\s*=\s*"(\d+\.\d+\.\d+)"', content)
        self.assertGreater(len(matches), 0, "No VERSION found in GUI code")
        for ver in matches:
            parts = ver.split(".")
            self.assertEqual(len(parts), 3)
            for p in parts:
                self.assertTrue(p.isdigit())


class TestReportURLs(unittest.TestCase):
    """Verify test report URL generation is safe. These exercise the REAL
    build_report_subject / build_report_body / build_report_url functions in
    gui_dialogs (not a hand-rolled copy), so the shipped code path is guarded."""

    def setUp(self):
        import i18n
        i18n.load_bundled_en()
        try:
            import gui_dialogs
        except ImportError:
            self.skipTest("gui_dialogs not importable in this environment")
        self.gd = gui_dialogs

    def test_github_issue_url_is_valid(self):
        import urllib.parse
        subject = self.gd.build_report_subject("BTECH BF-F8HP Pro", True)
        body = self.gd.build_report_body("BTECH BF-F8HP Pro", "test.kdhx", True, "")
        url = self.gd.build_report_url(subject, body)
        self.assertTrue(url.startswith("https://github.com/FlintWave/flintwave-kdh-flasher/"))
        parsed = urllib.parse.urlparse(url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.hostname, "github.com")

    def test_github_url_includes_label(self):
        subject = self.gd.build_report_subject("BTECH BF-F8HP Pro", True)
        body = self.gd.build_report_body("BTECH BF-F8HP Pro", "test.kdhx", True, "")
        url = self.gd.build_report_url(subject, body)
        self.assertIn("labels=test-report", url)

    def test_special_characters_escaped(self):
        subject = self.gd.build_report_subject('Radio "Special" & <weird>', False)
        body = self.gd.build_report_body(
            'Radio "Special" & <weird>', "fw<>.kdhx", False,
            'boom & <error> "quoted"', "Line1\nLine2\n")
        url = self.gd.build_report_url(subject, body)
        self.assertNotIn("<", url)
        self.assertNotIn(">", url)
        self.assertNotIn('"', url)

    def test_url_length_budget(self):
        # Regression guard for the URL-length analysis in design.md: a
        # worst-case log tail of all newlines (each encodes to "%0A", 3 bytes)
        # at the documented truncation cap must still keep the fully encoded
        # issues/new URL under the ~8000-char practical browser/GitHub ceiling.
        log = "\n" * (self.gd.LOG_TRUNCATE_CHARS + 500)
        subject = self.gd.build_report_subject("Some Radio Model", False)
        body = self.gd.build_report_body(
            "Some Radio Model", "firmware_v1.2.3.kdhx", False,
            "some representative error message string", log)
        url = self.gd.build_report_url(subject, body)
        self.assertLess(len(url), 8000,
                        f"encoded report URL is {len(url)} chars, over the 8000 budget")


class TestReportGeneration(unittest.TestCase):
    """Test that report body content is well-formed. Exercises the REAL
    build_report_body function in gui_dialogs."""

    def setUp(self):
        import i18n
        i18n.load_bundled_en()
        try:
            import gui_dialogs
        except ImportError:
            self.skipTest("gui_dialogs not importable in this environment")
        self.gd = gui_dialogs

    def test_success_report_body(self):
        report = self.gd.build_report_body(
            "BTECH BF-F8HP Pro",
            "/home/user/downloads/BTECH_V0.53_260116.kdhx", True, "")
        self.assertIn("Radio: BTECH BF-F8HP Pro", report)
        self.assertIn("Firmware: BTECH_V0.53_260116.kdhx", report)  # basename only
        self.assertNotIn("/home/user/", report)  # no local path leaks
        self.assertIn("Result: SUCCESS", report)
        self.assertNotIn("Error:", report)

    def test_failure_report_body(self):
        report = self.gd.build_report_body(
            "RT-470", "test.kdhx", False, "No response from radio")
        self.assertIn("Result: FAILED", report)
        self.assertIn("Error: No response from radio", report)

    def test_report_body_has_os_info(self):
        import platform
        report = self.gd.build_report_body("X", "f.kdhx", True, "")
        self.assertIn(platform.system(), report)
        self.assertIn(platform.python_version(), report)

    def test_additional_notes_placeholder(self):
        report = self.gd.build_report_body("Test", "f.kdhx", True, "")
        self.assertIn("Additional notes:", report)

    def test_missing_firmware_path_uses_unknown(self):
        report = self.gd.build_report_body("X", "", True, "")
        self.assertIn("Firmware: unknown", report)

    def test_log_truncated_to_cap(self):
        # A log longer than the cap keeps only its last LOG_TRUNCATE_CHARS chars.
        cap = self.gd.LOG_TRUNCATE_CHARS
        log = "A" * 100 + "B" * (cap + 500)
        report = self.gd.build_report_body("X", "f.kdhx", True, "", log)
        self.assertIn("--- Log ---", report)
        self.assertNotIn("A" * 100, report)  # leading chars dropped
        log_section = report.split("--- Log ---\n", 1)[1]
        self.assertLessEqual(len(log_section), cap + 1)  # +1 for trailing newline

    def test_short_log_not_truncated(self):
        report = self.gd.build_report_body("X", "f.kdhx", True, "", "short log\n")
        self.assertIn("short log", report)


class TestThemeTokens(unittest.TestCase):
    """Named colour tokens (theme_tokens) and their WCAG contrast ratios."""

    def setUp(self):
        import theme_tokens
        self.tt = theme_tokens

    def test_both_themes_have_the_same_named_tokens(self):
        self.assertEqual(set(self.tt.LIGHT), set(self.tt.DARK))
        for name, tokens in self.tt.THEMES.items():
            for key, value in tokens.items():
                rgb = self.tt.hex_to_rgb(value)
                self.assertEqual(len(rgb), 3, (name, key))

    def test_mockup_colours(self):
        self.assertEqual(self.tt.LIGHT["accent"], "#1d4ed8")
        self.assertEqual(self.tt.LIGHT["card_outline"], "#d5d8e0")
        self.assertEqual(self.tt.DARK["accent"], "#9db8ff")
        self.assertEqual(self.tt.DARK["warning_outline"], "#f0c674")

    def test_contrast_maths(self):
        self.assertAlmostEqual(self.tt.contrast_ratio("#000000", "#ffffff"), 21.0, 3)
        self.assertAlmostEqual(self.tt.contrast_ratio("#777777", "#777777"), 1.0, 3)

    def test_every_pair_meets_wcag_aa(self):
        for theme, fg, bg, ratio, minimum, label in self.tt.contrast_table():
            self.assertGreaterEqual(ratio, minimum, (theme, label, ratio))
        # Text pairs are held to 4.5:1 and control outlines to 3:1.
        mins = {label: m for _fg, _bg, m, label in self.tt.CONTRAST_PAIRS}
        self.assertEqual(mins["body text on a card"], 4.5)
        self.assertEqual(mins["control outline on a card"], 3.0)
        self.assertEqual(mins["active step outline / accent text"], 3.0)

    def test_appearance_normalising(self):
        self.assertEqual(self.tt.normalize_appearance("mocha"), "dark")
        self.assertEqual(self.tt.normalize_appearance("latte"), "light")
        self.assertEqual(self.tt.normalize_appearance("bogus"), "system")
        self.assertEqual(self.tt.resolve_theme("system", True), "dark")
        self.assertEqual(self.tt.resolve_theme("system", False), "light")
        self.assertEqual(self.tt.resolve_theme("light", True), "light")


class TestHintCopy(unittest.TestCase):
    """Verify the FlasherFrame's hint state machine has every state the GUI
    transitions through, and that each state resolves to a non-empty
    (title, body) pair through the active translation catalog. Catches typos
    and missing keys that would otherwise only surface at runtime."""

    REQUIRED_STATES = {
        # Idle / pre-action states
        "no_firmware", "no_handset", "ready_flash", "batch_ready",
        # In-progress states
        "downloading", "flashing", "dryrun", "diagnostics",
        # Terminal states
        "complete", "dryrun_complete", "diag_complete", "failed",
    }

    def test_all_required_states_present(self):
        # Inspect HINT_STATES at the class level so we don't have to instantiate
        # the wx Frame (which requires a display).
        import importlib
        try:
            gm = importlib.import_module("gui_main")
        except ImportError:
            self.skipTest("gui_main not importable in this environment")
        keys = set(gm.FlasherFrame.HINT_STATES)
        missing = self.REQUIRED_STATES - keys
        self.assertFalse(missing, f"Missing HINT_STATES entries: {missing}")

    def test_each_state_resolves_through_i18n(self):
        """For every declared state, ensure the i18n catalog has matching
        hint.<state>.title and hint.<state>.body keys that resolve to
        non-empty strings."""
        import importlib
        try:
            gm = importlib.import_module("gui_main")
            i18n = importlib.import_module("i18n")
        except ImportError:
            self.skipTest("gui_main / i18n not importable in this environment")
        i18n.load_bundled_en()
        for state in gm.FlasherFrame.HINT_STATES:
            title = i18n.t(f"hint.{state}.title")
            body = i18n.t(f"hint.{state}.body")
            # If the raw key is returned, the catalog entry is missing.
            self.assertNotEqual(title, f"hint.{state}.title",
                                f"missing translation for hint.{state}.title")
            self.assertNotEqual(body, f"hint.{state}.body",
                                f"missing translation for hint.{state}.body")
            self.assertGreater(len(title), 0)
            self.assertGreater(len(body), 0)

    def test_dryrun_complete_does_not_say_power_cycle(self):
        """Regression: dry run hint must NOT instruct the user to power-cycle
        the radio (it never touched the radio). That copy belongs to 'complete'."""
        import importlib
        try:
            i18n = importlib.import_module("i18n")
        except ImportError:
            self.skipTest("i18n not importable in this environment")
        i18n.load_bundled_en()
        body = i18n.t("hint.dryrun_complete.body")
        self.assertNotIn("Power cycle", body)
        self.assertNotIn("power cycle", body)


class TestHandsetStatusConstants(unittest.TestCase):
    """Verify all per-handset status strings used by the batch flash flow are
    defined in gui_handset (the source of truth since the handset behavior was
    extracted there). These constants are translation keys (e.g. "status.ready")
    rather than English literals; the rendering layer translates them at
    write-time."""

    EXPECTED_KEYS = {
        "STATUS_UNKNOWN": "status.unknown",
        "STATUS_PROBING": "status.probing",
        "STATUS_READY": "status.ready",
        "STATUS_NO_RESP": "status.no_response",
        "STATUS_FLASHING": "status.flashing",
        "STATUS_DONE": "status.done",
        "STATUS_FAILED": "status.failed",
        "STATUS_SKIPPED": "status.skipped",
    }

    def test_status_constants_defined(self):
        import importlib
        try:
            gh = importlib.import_module("gui_handset")
        except ImportError:
            self.skipTest("gui_handset not importable in this environment")
        for name, expected_key in self.EXPECTED_KEYS.items():
            self.assertTrue(hasattr(gh, name), f"Missing status constant: {name}")
            self.assertEqual(getattr(gh, name), expected_key,
                             f"{name} should be the i18n key '{expected_key}'")

    def test_status_keys_resolve(self):
        """Every status key resolves to a non-empty English string."""
        import importlib
        try:
            i18n = importlib.import_module("i18n")
        except ImportError:
            self.skipTest("i18n not importable in this environment")
        i18n.load_bundled_en()
        for key in self.EXPECTED_KEYS.values():
            value = i18n.t(key)
            self.assertNotEqual(value, key, f"missing translation for {key}")
            self.assertGreater(len(value), 0)


class TestRadioNameDedup(unittest.TestCase):
    """Match the dedup rule used by both the radio dropdown and
    _format_radio_info: don't double-stamp the manufacturer when the model name
    already starts with it."""

    @staticmethod
    def _full_name(manufacturer, name):
        # Delegates to the real production helper (gui_columns.radio_display_name),
        # shared by the firmware dropdown and the frame's per-radio info panel.
        import gui_columns
        return gui_columns.radio_display_name(name, manufacturer)

    def test_name_already_starts_with_manufacturer(self):
        self.assertEqual(self._full_name("BTECH", "BTECH BF-F8HP Pro"),
                         "BTECH BF-F8HP Pro")

    def test_name_does_not_start_with_manufacturer(self):
        self.assertEqual(self._full_name("Baofeng", "UV-25 Plus"),
                         "Baofeng UV-25 Plus")

    def test_real_radios_do_not_double_up(self):
        """Run the rule against radios.json so adding a new entry that breaks
        the rule is caught immediately."""
        radios_path = os.path.join(os.path.dirname(__file__), "radios.json")
        with open(radios_path) as f:
            radios = json.load(f)["radios"]
        for r in radios:
            mfr, name = r["manufacturer"], r["name"]
            full = self._full_name(mfr, name)
            # The bug we're guarding against is "BTECH BTECH BF-F8HP Pro".
            self.assertNotIn(f"{mfr} {mfr}", full,
                             f"Manufacturer '{mfr}' doubled in '{full}'")


class TestUpdaterReleasesURL(unittest.TestCase):
    """Verify get_releases_url returns a usable GitHub releases URL."""

    def test_returns_releases_page_url(self):
        import updater
        url = updater.get_releases_url()
        self.assertIsInstance(url, str)
        self.assertTrue(url.startswith("https://"),
                        f"Expected https URL, got: {url}")
        self.assertIn("github.com", url)
        self.assertIn("releases", url)


class TestFirmwareVersion(unittest.TestCase):
    """Tests for firmware_version.py."""

    def test_parse_simple_version(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version("0.53"), (0, 53, 0, 0))

    def test_parse_version_with_prefix(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version("V0.53"), (0, 53, 0, 0))
        self.assertEqual(fv.parse_version("v0.53"), (0, 53, 0, 0))

    def test_parse_version_with_alpha(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version("1.27a"), (1, 27, 0, 1))

    def test_parse_version_uppercase_alpha(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version("V2.13A"), (2, 13, 0, 1))

    def test_parse_none_returns_zero(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version(None), (0, 0, 0, 0))
        self.assertEqual(fv.parse_version(""), (0, 0, 0, 0))
        self.assertEqual(fv.parse_version("garbage"), (0, 0, 0, 0))

    def test_compare_equal(self):
        import firmware_version as fv
        self.assertEqual(fv.compare_versions("0.53", "0.53"), 0)

    def test_compare_newer(self):
        import firmware_version as fv
        self.assertEqual(fv.compare_versions("0.54", "0.53"), 1)

    def test_compare_older(self):
        import firmware_version as fv
        self.assertEqual(fv.compare_versions("0.52", "0.53"), -1)

    def test_compare_alpha_ordering(self):
        import firmware_version as fv
        self.assertTrue(fv.is_newer("1.27b", "1.27a"))
        self.assertTrue(fv.is_newer("1.27a", "1.27"))
        self.assertFalse(fv.is_newer("1.27", "1.27a"))

    def test_compare_major_minor(self):
        import firmware_version as fv
        self.assertTrue(fv.is_newer("2.13A", "1.27a"))
        self.assertFalse(fv.is_newer("0.53", "1.03"))

    def test_extract_from_btech_filename(self):
        import firmware_version as fv
        self.assertEqual(fv.extract_version_from_filename("BTECH_V0.53_260116.kdhx"), "0.53")

    def test_extract_from_uv25_filename(self):
        import firmware_version as fv
        self.assertEqual(fv.extract_version_from_filename("UV25Pro_NRF_401+_V0.20_250217.kdhx"), "0.20")

    def test_extract_from_radtel_filename(self):
        import firmware_version as fv
        self.assertEqual(fv.extract_version_from_filename("RT-470_2.13A.rar"), "2.13A")
        self.assertEqual(fv.extract_version_from_filename("1.27a_firmware_240523.rar"), "1.27a")

    def test_extract_from_version_in_name(self):
        import firmware_version as fv
        self.assertEqual(fv.extract_version_from_filename("Firmware_Version_1.03.zip"), "1.03")

    def test_extract_from_unknown_filename(self):
        import firmware_version as fv
        self.assertIsNone(fv.extract_version_from_filename("random.kdhx"))
        self.assertIsNone(fv.extract_version_from_filename(None))

    # --- three-part versions / cross-scheme handling (RT-490 new PCB) ---

    def test_parse_three_part_version(self):
        import firmware_version as fv
        self.assertEqual(fv.parse_version("1.0.7"), (1, 0, 7, 0))
        self.assertEqual(fv.parse_version("v1.0.7"), (1, 0, 7, 0))
        self.assertEqual(fv.parse_version("1.0.7a"), (1, 0, 7, 1))

    def test_letter_suffix_does_not_collide_with_next_patch(self):
        import firmware_version as fv
        self.assertEqual(fv.compare_versions("1.0.7a", "1.0.7"), 1)
        self.assertEqual(fv.compare_versions("1.0.8", "1.0.7a"), 1)
        self.assertTrue(fv.parse_version("1.0.7") < fv.parse_version("1.0.7a")
                        < fv.parse_version("1.0.8"))

    def test_extract_three_part_ignores_date(self):
        import firmware_version as fv
        self.assertEqual(
            fv.extract_version_from_filename("rt-490gps_AT_20230616_2_v1.0.7.kdhx"),
            "1.0.7")

    def test_cross_scheme_comparison_is_not_ordered(self):
        """1.25a (two-part) vs 1.0.7 (three-part) have no known order."""
        import firmware_version as fv
        self.assertIsNone(fv.compare_versions("1.0.7", "1.25a"))
        self.assertIsNone(fv.compare_versions("1.25a", "1.0.7"))
        self.assertFalse(fv.is_newer("1.0.7", "1.25a"))
        self.assertFalse(fv.is_newer("1.25a", "1.0.7"))

    def test_existing_radio_versions_unchanged(self):
        """Regression: two-part versions order exactly as before."""
        import firmware_version as fv
        order = ["0.20", "0.53", "1.03", "1.25a", "2.13A", "V2.13C"]
        for lo, hi in zip(order, order[1:]):
            self.assertEqual(fv.compare_versions(lo, hi), -1, (lo, hi))
            self.assertEqual(fv.compare_versions(hi, lo), 1, (lo, hi))
        self.assertEqual(fv.compare_versions("V2.13A", "2.13a"), 0)
        self.assertEqual(fv.compare_versions("1.25a", "1.24a"), 1)
        # unparseable still sorts oldest, never None
        self.assertEqual(fv.compare_versions("garbage", "0.53"), -1)
        self.assertEqual(fv.compare_versions(None, None), 0)

    def test_gui_flash_guards_cross_scheme_none(self):
        """gui_flash must compare with ==-1 so None never warns 'older'."""
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "gui_flash.py"), encoding="utf-8").read()
        self.assertNotIn("compare_versions(file_version, last[\"version\"]) < 0", src)
        self.assertNotIn("cmp < 0", src)



class TestFirmwareManifest(unittest.TestCase):
    """Tests for firmware_manifest.py state management."""

    def setUp(self):
        self._orig_state_file = None

    def _use_temp_state(self):
        import firmware_manifest as fm_mod
        self._orig_state_file = fm_mod.STATE_FILE
        self._tmpdir = tempfile.mkdtemp()
        fm_mod.STATE_FILE = os.path.join(self._tmpdir, "state.json")
        fm_mod.STATE_DIR = self._tmpdir
        return fm_mod

    def tearDown(self):
        if self._orig_state_file:
            import firmware_manifest as fm_mod
            fm_mod.STATE_FILE = self._orig_state_file
            import shutil
            shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_load_state_missing_file(self):
        fm_mod = self._use_temp_state()
        self.assertEqual(fm_mod._load_state(), {})

    def test_save_and_load_roundtrip(self):
        fm_mod = self._use_temp_state()
        data = {"test_key": "test_value", "nested": {"a": 1}}
        fm_mod._save_state(data)
        loaded = fm_mod._load_state()
        self.assertEqual(loaded, data)

    def test_ui_sashes_roundtrip_and_malformed(self):
        fm_mod = self._use_temp_state()
        self.assertEqual(fm_mod.get_ui_sashes(), {})
        fm_mod.set_ui_sashes(0.6180339, 0.5)
        saved = fm_mod.get_ui_sashes()
        self.assertEqual(saved, {"main": 0.618, "bottom": 0.5})
        # Malformed persisted value degrades to {} instead of raising.
        state = fm_mod._load_state()
        state["ui_sashes"] = "garbage"
        fm_mod._save_state(state)
        self.assertEqual(fm_mod.get_ui_sashes(), {})

    def test_record_flash_creates_entry(self):
        fm_mod = self._use_temp_state()
        fm_mod.record_flash("bf-f8hp-pro", "0.53", "abc123")
        last = fm_mod.get_last_flashed("bf-f8hp-pro")
        self.assertIsNotNone(last)
        self.assertEqual(last["version"], "0.53")
        self.assertEqual(last["firmware_sha256"], "abc123")
        self.assertIn("timestamp", last)

    def test_get_last_flashed_unknown_radio(self):
        fm_mod = self._use_temp_state()
        self.assertIsNone(fm_mod.get_last_flashed("nonexistent"))

    def test_record_flash_overwrites(self):
        fm_mod = self._use_temp_state()
        fm_mod.record_flash("test-radio", "1.0", "hash1")
        fm_mod.record_flash("test-radio", "2.0", "hash2")
        last = fm_mod.get_last_flashed("test-radio")
        self.assertEqual(last["version"], "2.0")

    def test_get_radio_firmware_info_with_manifest(self):
        import firmware_manifest as fm_mod
        manifest = {
            "bf-f8hp-pro": {
                "firmware_version": "0.53",
                "firmware_url": "https://example.com/fw.zip",
            }
        }
        info = fm_mod.get_radio_firmware_info("bf-f8hp-pro", manifest)
        self.assertEqual(info["firmware_version"], "0.53")

    def test_get_radio_firmware_info_missing(self):
        import firmware_manifest as fm_mod
        self.assertIsNone(fm_mod.get_radio_firmware_info("nope", {}))
        self.assertIsNone(fm_mod.get_radio_firmware_info("nope", None))

    def test_test_report_status_fresh_is_none(self):
        fm_mod = self._use_temp_state()
        self.assertIsNone(fm_mod.get_test_report_status("bf-f8hp-pro", "0.53"))

    def test_mark_test_report_roundtrip(self):
        fm_mod = self._use_temp_state()
        fm_mod.mark_test_report("bf-f8hp-pro", "0.53", "submitted")
        self.assertEqual(
            fm_mod.get_test_report_status("bf-f8hp-pro", "0.53"), "submitted")

    def test_mark_test_report_skipped_status(self):
        fm_mod = self._use_temp_state()
        fm_mod.mark_test_report("rt-470", "1.0", "skipped")
        self.assertEqual(fm_mod.get_test_report_status("rt-470", "1.0"), "skipped")

    def test_test_report_status_different_version_is_none(self):
        fm_mod = self._use_temp_state()
        fm_mod.mark_test_report("bf-f8hp-pro", "0.53", "submitted")
        # A version bump on the same radio is a fresh combination.
        self.assertIsNone(fm_mod.get_test_report_status("bf-f8hp-pro", "0.54"))

    def test_test_report_falsy_version_uses_sentinel(self):
        fm_mod = self._use_temp_state()
        # An unparseable (falsy) version falls back to a sentinel; mark and get
        # agree on it, so suppression degrades to keying on radio id alone.
        fm_mod.mark_test_report("rt-950-pro", None, "submitted")
        self.assertEqual(
            fm_mod.get_test_report_status("rt-950-pro", None), "submitted")
        self.assertEqual(
            fm_mod.get_test_report_status("rt-950-pro", ""), "submitted")
        self.assertEqual(
            fm_mod.get_test_report_status(
                "rt-950-pro", fm_mod.TEST_REPORT_UNKNOWN_VERSION),
            "submitted")

    def test_test_report_coexists_with_last_flashed(self):
        fm_mod = self._use_temp_state()
        fm_mod.record_flash("rt-470", "1.0", "hash1")
        fm_mod.mark_test_report("rt-470", "1.0", "submitted")
        # Both blocks live side by side in the same state file.
        self.assertEqual(fm_mod.get_last_flashed("rt-470")["version"], "1.0")
        self.assertEqual(fm_mod.get_test_report_status("rt-470", "1.0"), "submitted")


class TestManifestSchema(unittest.TestCase):
    """Validate firmware_manifest.json structure."""

    def setUp(self):
        manifest_path = os.path.join(os.path.dirname(__file__), "firmware_manifest.json")
        with open(manifest_path) as f:
            self.manifest = json.load(f)
        radios_path = os.path.join(os.path.dirname(__file__), "radios.json")
        with open(radios_path) as f:
            self.radios = json.load(f)["radios"]

    def test_manifest_has_version(self):
        self.assertIn("manifest_version", self.manifest)
        self.assertIsInstance(self.manifest["manifest_version"], int)

    def test_variant_migration_preserves_compat_surface(self):
        """Simulated old-client path: the variant migration must not rename or
        drop the ids the remote manifest is keyed by. All four migrated member
        ids stay real radio ids AND stay resolvable through the unchanged,
        id-keyed manifest shape (offline; BTECH ids don't scrape)."""
        import firmware_download as dl
        import firmware_manifest as fm_mod
        migrated = ["bf-f8hp-pro", "bf-f8hp-pro-nrfb", "rt-490", "rt-490-new"]
        radio_ids = {r["id"] for r in self.radios}
        manifest_ids = set(self.manifest["radios"].keys())
        for rid in migrated:
            self.assertIn(rid, radio_ids, f"{rid} lost as a radio id")
            self.assertIsNotNone(dl.get_radio_by_id(rid))
            self.assertIn(rid, manifest_ids,
                          f"{rid} lost as a manifest key (breaks old clients)")
        # An old-shaped manifest keyed by these ids still resolves (no network:
        # the two BTECH ids have no Radtel scrape path).
        fake_manifest = {rid: {"firmware_version": "9.9",
                               "firmware_url": "https://example.com/fw.zip"}
                         for rid in ("bf-f8hp-pro", "bf-f8hp-pro-nrfb")}
        for rid in fake_manifest:
            info = fm_mod.get_radio_firmware_info(rid, fake_manifest)
            self.assertEqual(info["firmware_version"], "9.9")

    def test_rt490_new_entry_pinned_and_conservative(self):
        import json as _json
        entry = self.manifest["radios"]["rt-490-new"]
        self.assertEqual(entry["firmware_version"], "1.0.7")
        self.assertEqual(
            entry["firmware_sha256"],
            "1a86a1ce0ae64a5e52bc37d2ad3e5185b1ad20fd26d8c3fd548eebea10efff45")
        self.assertTrue(entry["firmware_url"].endswith(
            "rt-490gps_update_with_channel_name_edit_by_manual.rar"))
        import firmware_download as dl
        self.assertTrue(dl.validate_url(entry["firmware_url"]))
        notes = entry["release_notes"].lower()
        self.assertIn("unconfirmed", notes)
        self.assertIn("new-pcb", notes)
        self.assertNotIn("only use", notes)
        self.assertNotIn("latest", notes)
        radio = dl.get_radio_by_id("rt-490-new")
        self.assertFalse(radio["tested"])
        self.assertIn("P1", radio["bootloader_keys"])
        self.assertIn("green LED", radio["bootloader_keys"])
        self.assertIn("V2.11A", radio["notes"])
        self.assertIn("brick", radio["notes"])
        self.assertNotIn("Only use", radio["notes"])

    def test_rt490_new_translations_follow_english(self):
        import json as _json
        base = os.path.dirname(os.path.abspath(__file__))
        for lang in ("ar", "de", "es", "fr", "it", "ru", "zh-CN"):
            with open(os.path.join(base, "translations", lang + ".json"),
                      encoding="utf-8") as f:
                cat = _json.load(f)
            keys = cat["radio.rt-490-new.bootloader_keys"]
            notes = cat["radio.rt-490-new.notes"]
            self.assertIn("P1", keys, lang)
            self.assertNotIn("v1.23a/v1.24a/v1.25a", notes.split("1.0.7")[0], lang)
            self.assertIn("1.0.7", notes, lang)
            self.assertIn("V2.11A", notes, lang)

    def test_old_pcb_scraper_ignores_new_pcb_package(self):
        """The rt-490 scraper regex matches the new-PCB .rar URL, but its
        filename has no version, so the scraper must not select it."""
        import firmware_manifest as fm_mod
        url = ("https://cdn.shopify.com/s/files/1/0564/8855/8800/files/"
               "rt-490gps_update_with_channel_name_edit_by_manual.rar")
        old = ("https://cdn.shopify.com/s/files/1/0564/8855/8800/files/"
               "Firmware_Version_1.03.zip")
        html = '<a href="%s">new</a><a href="%s">old</a>' % (url, old)
        orig = fm_mod._fetch_radtel_page
        fm_mod._fetch_radtel_page = lambda: html
        try:
            got = fm_mod._scrape_radtel_firmware("rt-490")
        finally:
            fm_mod._fetch_radtel_page = orig
        self.assertEqual(got["firmware_url"], old)

    def test_rt490_new_bundle_selects_single_kdhx(self):
        """The real bundle layout: one .kdhx next to an .exe and a .png."""
        import firmware_download as dl
        tmp = tempfile.mkdtemp()
        zp = os.path.join(tmp, "b.zip")
        import zipfile
        d = "rt-490gps update with channel name edit by manual/"
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr(d + "rt-490gps_AT_20230616_2_v1.0.7.kdhx", b"x")
            z.writestr(d + "Radtel RT-490 Bootloader Pro.exe", b"x")
            z.writestr(d + "read ME.png", b"x")
        radio = dl.get_radio_by_id("rt-490-new")
        found = dl.extract_kdhx(zp, radio["firmware_filename_pattern"])
        chosen = dl.select_firmware_file(found, radio["firmware_filename_pattern"])
        self.assertEqual(os.path.basename(chosen),
                         "rt-490gps_AT_20230616_2_v1.0.7.kdhx")

    def test_manifest_covers_radios_with_firmware(self):
        """Every radio with a firmware_url in radios.json should be in the manifest."""
        manifest_ids = set(self.manifest["radios"].keys())
        for radio in self.radios:
            if radio["id"] == "generic" or not radio.get("firmware_url"):
                continue
            self.assertIn(radio["id"], manifest_ids,
                          f"Radio {radio['id']} missing from manifest")

    def test_all_entries_with_url_must_have_hash(self):
        """Every manifest entry with a firmware_url must pin a SHA-256.

        Null hashes are the blind spot that let a vendor silently repack a
        bundle at an unchanged URL undetected (2026-07-10 BaofengTech
        incident). This gate keeps future entries from shipping unpinned.
        """
        for radio_id, info in self.manifest["radios"].items():
            if not info.get("firmware_url"):
                continue
            sha = info.get("firmware_sha256")
            self.assertIsInstance(
                sha, str,
                f"Radio {radio_id} has firmware_url but no firmware_sha256 — "
                f"download the bundle, verify its contents, and pin the hash")
            self.assertRegex(
                sha, r"^[0-9a-f]{64}$",
                f"Radio {radio_id} firmware_sha256 is not a lowercase "
                f"hex SHA-256")

    def test_manifest_urls_are_valid(self):
        import firmware_download as dl
        for radio_id, info in self.manifest["radios"].items():
            url = info.get("firmware_url")
            if url:
                try:
                    dl.validate_url(url)
                except ValueError as e:
                    self.fail(f"Radio {radio_id} has invalid URL: {e}")

    def test_manifest_versions_are_parseable(self):
        import firmware_version as fv_mod
        for radio_id, info in self.manifest["radios"].items():
            ver = info.get("firmware_version")
            if ver:
                parsed = fv_mod.parse_version(ver)
                self.assertNotEqual(parsed, (0, 0, 0),
                                    f"Radio {radio_id} version '{ver}' did not parse")


class TestBtfProtocol(unittest.TestCase):
    """Verify the BTF (RT-950 Pro) protocol module — packet framing, CRC,
    validation, and the protocol-driver alias.
    """

    def test_module_exposes_driver_interface(self):
        # The GUI dispatches via a uniform interface; verify all required
        # callables exist on the BTF module so dispatch can't NameError.
        import flash_btf as btf
        for name in ("probe_port", "flash_to_port", "validate_firmware",
                     "MAX_FIRMWARE_BYTES", "build_packet", "dry_run"):
            self.assertTrue(hasattr(btf, name),
                            f"flash_btf missing {name} (driver interface)")

    def test_constants_match_spec(self):
        import flash_btf as btf
        self.assertEqual(btf.HEADER, 0xAA)
        self.assertEqual(btf.TRAILER, 0x55)
        self.assertEqual(btf.ACK, 0x06)
        self.assertEqual(btf.CMD_PROBE, 0x42)
        self.assertEqual(btf.CMD_VERSION, 0x0A)
        self.assertEqual(btf.CMD_MODEL, 0x02)
        self.assertEqual(btf.CMD_PKG_COUNT, 0x04)
        self.assertEqual(btf.CMD_DATA, 0x03)
        self.assertEqual(btf.CMD_END, 0x45)
        self.assertEqual(btf.VERSION_STRING, b"BOOTLOADER_V3")
        self.assertEqual(btf.BTF_MODEL_OFFSET, 0x3E0)
        self.assertEqual(btf.BTF_MODEL_SIZE, 32)
        self.assertEqual(btf.BTF_KEY_OFFSET, 0x400)
        self.assertEqual(btf.DATA_BLOCK_SIZE, 1024)

    def test_build_packet_framing(self):
        import flash_btf as btf
        # CMD_PROBE with no payload — anchors the framing format end-to-end.
        pkt = btf.build_packet(btf.CMD_PROBE)
        self.assertEqual(pkt[0], btf.HEADER)
        self.assertEqual(pkt[-1], btf.TRAILER)
        self.assertEqual(pkt[1], btf.CMD_PROBE)
        # args=0, len=0 → 4 zero bytes after cmd
        self.assertEqual(pkt[2:6], b"\x00\x00\x00\x00")
        self.assertEqual(len(pkt), 9)  # header + 5 + 0 + 2crc + trailer

    def test_build_packet_data_carries_2byte_seq(self):
        # CMD_DATA's seq# is a 16-bit big-endian field in args. Verify it
        # round-trips and survives values > 255 (KDH used 1 byte; BTF uses 2).
        import flash_btf as btf
        block = b"\xab" * 1024
        pkt = btf.build_packet(btf.CMD_DATA, args=0x0102, data=block)
        self.assertEqual(pkt[1], btf.CMD_DATA)
        self.assertEqual(pkt[2], 0x01)  # args_hi
        self.assertEqual(pkt[3], 0x02)  # args_lo
        self.assertEqual(pkt[4], 0x04)  # len_hi (1024 = 0x0400)
        self.assertEqual(pkt[5], 0x00)  # len_lo
        self.assertEqual(len(pkt), 1 + 5 + 1024 + 2 + 1)

    def test_build_packet_crc_self_consistent(self):
        import flash_btf as btf
        from flash_firmware import crc16_ccitt
        for cmd, args, data in [
            (btf.CMD_PROBE, 0, b""),
            (btf.CMD_VERSION, 0, btf.VERSION_STRING),
            (btf.CMD_MODEL, 0, b"RT-950      " + b"\x00" * 20),
            (btf.CMD_DATA, 0xFFFE, b"\x55" * 1024),
            (btf.CMD_END, 0, b""),
        ]:
            pkt = btf.build_packet(cmd, args, data)
            payload = pkt[1:-3]
            pkt_crc = (pkt[-3] << 8) | pkt[-2]
            self.assertEqual(crc16_ccitt(payload), pkt_crc,
                             f"CRC mismatch on cmd 0x{cmd:02X}")

    def test_parse_response_valid(self):
        import flash_btf as btf
        # Mock a 9-byte response: [AA][cmd][00][result][00][00][crcH][crcL][55]
        body = bytes([btf.HEADER, btf.CMD_PROBE, 0x00, btf.ACK,
                      0x00, 0x00, 0xDE, 0xAD, btf.TRAILER])
        parsed = btf.parse_response(body)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed, (btf.CMD_PROBE, btf.ACK))

    def test_parse_response_rejects_short_or_unframed(self):
        import flash_btf as btf
        self.assertIsNone(btf.parse_response(b""))
        self.assertIsNone(btf.parse_response(None))
        self.assertIsNone(btf.parse_response(b"\xAA\x42"))  # too short
        self.assertIsNone(btf.parse_response(b"\x99" + b"\x00" * 7 + b"\x55"))  # bad header
        self.assertIsNone(btf.parse_response(b"\xAA" + b"\x00" * 7 + b"\x99"))  # bad trailer

    def test_validate_btf_rejects_too_small(self):
        import flash_btf as btf
        with self.assertRaises(ValueError):
            btf.validate_firmware(b"\x00" * 100, "tiny.btf")

    def test_validate_btf_rejects_invalid_vector_table(self):
        import flash_btf as btf
        size = btf.BTF_KEY_OFFSET + btf.BTF_KEY_SIZE + btf.DATA_BLOCK_SIZE
        bad = bytearray(b"\x00" * size)
        bad[0:4] = (0xDEADBEEF).to_bytes(4, "little")  # SP outside SRAM
        bad[4:8] = (0x08003001).to_bytes(4, "little")
        with self.assertRaises(ValueError):
            btf.validate_firmware(bytes(bad), "bad-sp.btf")

    def test_validate_btf_accepts_valid_layout(self):
        import flash_btf as btf
        size = btf.BTF_KEY_OFFSET + btf.BTF_KEY_SIZE + btf.DATA_BLOCK_SIZE
        blob = bytearray(b"\x00" * size)
        blob[0:4] = (0x20001000).to_bytes(4, "little")
        blob[4:8] = (0x08003101).to_bytes(4, "little")
        blob[btf.BTF_MODEL_OFFSET:btf.BTF_MODEL_OFFSET + 12] = b"TEST-RADIO  "
        info = btf.validate_firmware(bytes(blob), "ok.btf")
        self.assertEqual(info["model_str"], "TEST-RADIO")
        self.assertEqual(info["size"], size)
        self.assertGreater(info["chunks"], 0)

    def test_error_messages_cover_documented_codes(self):
        import flash_btf as btf
        for code in (0xE1, 0xE2, 0xE3, 0xE5, 0xE6):
            self.assertIn(code, btf.ERROR_MESSAGES,
                          f"missing error message for 0x{code:02X}")

    def test_radio_with_btf_protocol_is_registered(self):
        # Catches accidental removal of the RT-950 Pro entry, and confirms
        # the field is actually `protocol: "btf"` so dispatch will fire.
        import json, os
        radios = json.load(open(os.path.join(
            os.path.dirname(__file__), "radios.json")))["radios"]
        btf_radios = [r for r in radios if r.get("protocol") == "btf"]
        self.assertGreater(len(btf_radios), 0,
                           "Expected at least one radio with protocol='btf'")
        for r in btf_radios:
            self.assertEqual(r.get("firmware_filename_pattern"), "*.BTF",
                             f"BTF radio {r['id']} should match *.BTF")


class TestTranslationReviewMeta(unittest.TestCase):
    """The _meta.reviewed convention (CONTRIBUTING.md > Translations):
    a boolean tracking native-speaker review, surfaced in the language
    picker via i18n.is_reviewed()."""

    ALL_LANGS = ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]

    def _catalog(self, code):
        path = os.path.join(os.path.dirname(__file__),
                            "translations", f"{code}.json")
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_meta_reviewed_is_bool_everywhere(self):
        for code in self.ALL_LANGS:
            reviewed = self._catalog(code).get("_meta", {}).get("reviewed")
            self.assertIsInstance(
                reviewed, bool,
                f"{code}: _meta.reviewed must be a bool, got {reviewed!r}")

    def test_english_is_always_reviewed(self):
        import i18n
        self.assertTrue(i18n.is_reviewed("en"))
        self.assertTrue(self._catalog("en")["_meta"]["reviewed"])

    def test_is_reviewed_reflects_meta(self):
        import i18n
        for code in self.ALL_LANGS[1:]:
            expected = self._catalog(code)["_meta"]["reviewed"]
            self.assertEqual(i18n.is_reviewed(code), expected, code)

    def test_unreviewed_hint_key_translated_everywhere(self):
        en_val = self._catalog("en")["dialog.language.unreviewed"]
        for code in self.ALL_LANGS[1:]:
            val = self._catalog(code).get("dialog.language.unreviewed")
            self.assertIsInstance(val, str, f"{code}: missing picker hint key")
            self.assertNotEqual(val.strip(), en_val.strip(),
                                f"{code}: hint echoes English")


class TestRadioStringTranslations(unittest.TestCase):
    """Verify per-radio strings (bootloader_keys, connector, notes) have
    coverage in every shipped translation catalog. Catches contributors
    adding a new radio without the i18n keys, or a translation file
    drifting out of sync.
    """
    REQUIRED_LANGS = ["zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    TRANSLATABLE_FIELDS = ("bootloader_keys", "connector", "notes",
                           "variant_label")

    def setUp(self):
        import json, os
        repo = os.path.dirname(__file__)
        self.radios = json.load(open(os.path.join(repo, "radios.json")))["radios"]
        self.catalogs = {}
        for code in self.REQUIRED_LANGS:
            path = os.path.join(repo, "translations", f"{code}.json")
            self.catalogs[code] = json.load(open(path, encoding="utf-8"))

    def test_every_radio_field_translated_in_every_lang(self):
        missing = []
        for r in self.radios:
            rid = r["id"]
            for field in self.TRANSLATABLE_FIELDS:
                src = r.get(field)
                if not isinstance(src, str) or not src.strip():
                    continue
                key = f"radio.{rid}.{field}"
                for code, cat in self.catalogs.items():
                    if key not in cat:
                        missing.append(f"{code}: {key}")
        self.assertEqual(missing, [],
                         f"{len(missing)} missing radio translations: "
                         f"{missing[:5]}")

    def test_translations_are_actually_translated(self):
        # A common failure mode is the model echoing the English source.
        # Catch any radio.* key whose value is identical to the English source.
        echoed = []
        for r in self.radios:
            rid = r["id"]
            for field in self.TRANSLATABLE_FIELDS:
                src = r.get(field)
                if not isinstance(src, str) or not src.strip():
                    continue
                key = f"radio.{rid}.{field}"
                for code, cat in self.catalogs.items():
                    if cat.get(key, "").strip() == src.strip():
                        echoed.append(f"{code}: {key}")
        self.assertEqual(echoed, [],
                         f"{len(echoed)} translations identical to English "
                         f"source (model echo): {echoed[:5]}")


class TestDialogReportTranslations(unittest.TestCase):
    """Every `dialog.report.*` key in the English catalog must be present in
    each shipped catalog, and prose keys must not echo the English source.

    Guards the new "don't ask again" affordance the same way
    TestRadioStringTranslations guards per-radio strings. A small allowlist
    covers keys whose value is a loanword/abbreviation/proper-noun legitimately
    identical across locales ("Firmware:", "OS:", "Python:", "Radio:",
    "Error:", "--- Log ---")."""

    REQUIRED_LANGS = ["zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    # Keys whose English value may legitimately appear verbatim in a catalog.
    ECHO_ALLOWED = {
        "dialog.report.body_radio",
        "dialog.report.body_firmware",
        "dialog.report.body_os",
        "dialog.report.body_python",
        "dialog.report.body_error",
        "dialog.report.body_log_header",
    }

    def setUp(self):
        repo = os.path.dirname(__file__)
        with open(os.path.join(repo, "translations", "en.json"),
                  encoding="utf-8") as f:
            self.en = json.load(f)
        self.catalogs = {}
        for code in self.REQUIRED_LANGS:
            path = os.path.join(repo, "translations", f"{code}.json")
            with open(path, encoding="utf-8") as f:
                self.catalogs[code] = json.load(f)
        self.report_keys = [k for k in self.en if k.startswith("dialog.report.")]

    def test_dont_ask_again_key_exists(self):
        self.assertIn("dialog.report.dont_ask_again", self.en)

    def test_all_report_keys_present_in_every_lang(self):
        missing = []
        for key in self.report_keys:
            for code, cat in self.catalogs.items():
                if key not in cat:
                    missing.append(f"{code}: {key}")
        self.assertEqual(missing, [],
                         f"{len(missing)} missing dialog.report translations: "
                         f"{missing[:5]}")

    def test_prose_report_keys_actually_translated(self):
        echoed = []
        for key in self.report_keys:
            if key in self.ECHO_ALLOWED:
                continue
            src = self.en[key].strip()
            for code, cat in self.catalogs.items():
                if cat.get(key, "").strip() == src:
                    echoed.append(f"{code}: {key}")
        self.assertEqual(echoed, [],
                         f"{len(echoed)} dialog.report translations identical to "
                         f"English source (model echo): {echoed[:5]}")


class TestOfferTestReportSuppression(unittest.TestCase):
    """FlashController.offer_test_report must not show the dialog once a report
    was submitted or explicitly skipped for a given radio+version, and must
    persist the dialog's outcome otherwise. Bound onto a lightweight controller
    stub (with a fake ``frame``) so it runs headlessly (no wx.Frame / display),
    the pattern the variant-gating tests use. The report dialog itself is
    monkeypatched out. Repointed from FlasherFrame to gui_flash when the flash
    workers were extracted into FlashController (slice 3)."""

    def setUp(self):
        import importlib
        try:
            self.gf = importlib.import_module("gui_flash")
        except ImportError:
            self.skipTest("gui_flash not importable in this environment")
        import firmware_manifest as fm_mod
        self.fm = fm_mod
        self._orig_state_file = fm_mod.STATE_FILE
        self._orig_state_dir = fm_mod.STATE_DIR
        self._tmpdir = tempfile.mkdtemp()
        fm_mod.STATE_FILE = os.path.join(self._tmpdir, "state.json")
        fm_mod.STATE_DIR = self._tmpdir
        self._orig_dialog = self.gf.show_test_report_dialog

    def tearDown(self):
        self.fm.STATE_FILE = self._orig_state_file
        self.fm.STATE_DIR = self._orig_state_dir
        self.gf.show_test_report_dialog = self._orig_dialog
        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _stub(self, dialog_return):
        calls = []

        def fake_dialog(*args, **kwargs):
            calls.append(args)
            return dialog_return

        self.gf.show_test_report_dialog = fake_dialog
        frame = types.SimpleNamespace()
        frame.log = types.SimpleNamespace(GetValue=lambda: "log text")
        stub = types.SimpleNamespace()
        stub.frame = frame
        stub.offer_firmware_cleanup = lambda path: None
        stub.offer_test_report = \
            self.gf.FlashController.offer_test_report.__get__(stub)
        return stub, calls

    def test_suppressed_after_submitted(self):
        self.fm.mark_test_report("radio-x", "1.0", "submitted")
        stub, calls = self._stub(None)
        stub.offer_test_report("Radio X", "/tmp/fw.kdhx", True, "",
                               radio_id="radio-x", file_version="1.0")
        self.assertEqual(calls, [], "dialog must not be shown when suppressed")

    def test_suppressed_after_skipped(self):
        self.fm.mark_test_report("radio-x", "1.0", "skipped")
        stub, calls = self._stub(None)
        stub.offer_test_report("Radio X", "/tmp/fw.kdhx", False, "boom",
                               radio_id="radio-x", file_version="1.0")
        self.assertEqual(calls, [])

    def test_shown_when_not_recorded_and_plain_skip_does_not_persist(self):
        stub, calls = self._stub(None)  # dialog returns None => plain Skip
        stub.offer_test_report("Radio Y", "/tmp/fw.kdhx", True, "",
                               radio_id="radio-y", file_version="1.0")
        self.assertEqual(len(calls), 1)
        # Plain Skip persists nothing, so a future flash still prompts.
        self.assertIsNone(self.fm.get_test_report_status("radio-y", "1.0"))

    def test_submit_outcome_persisted(self):
        stub, calls = self._stub("submitted")
        stub.offer_test_report("Radio Z", "/tmp/fw.kdhx", True, "",
                               radio_id="radio-z", file_version="2.0")
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            self.fm.get_test_report_status("radio-z", "2.0"), "submitted")

    def test_skip_with_checkbox_persisted(self):
        stub, calls = self._stub("skipped")
        stub.offer_test_report("Radio W", "/tmp/fw.kdhx", False, "boom",
                               radio_id="radio-w", file_version="3.0")
        self.assertEqual(
            self.fm.get_test_report_status("radio-w", "3.0"), "skipped")

    def test_new_version_prompts_again(self):
        self.fm.mark_test_report("radio-x", "1.0", "submitted")
        stub, calls = self._stub(None)
        stub.offer_test_report("Radio X", "/tmp/fw.kdhx", True, "",
                               radio_id="radio-x", file_version="2.0")
        self.assertEqual(len(calls), 1, "a new firmware version must prompt again")


class TestCatalogCacheOverlay(unittest.TestCase):
    """A downloaded catalog cached by an OLDER app version predates keys this
    build ships; the loader must overlay the cache on the bundled catalog so
    those keys resolve to their bundled translation instead of silently
    falling back to English (found in visual QA: a stale Arabic cache left
    the variant walkthrough in English while the rest of the UI was Arabic).
    """

    def test_stale_cache_overlaid_on_bundled(self):
        import tempfile
        import i18n
        with tempfile.TemporaryDirectory() as tmp:
            # Simulate an old cache: German catalog with ONE overridden key
            # and (crucially) missing a key the bundled catalog ships.
            stale = {"_meta": {"language": "de"},
                     "app.title": "COMMUNITY-REFRESHED TITLE"}
            with open(os.path.join(tmp, "de.json"), "w",
                      encoding="utf-8") as f:
                json.dump(stale, f)
            orig = i18n._cache_translations_dir
            i18n._cache_translations_dir = lambda: tmp
            try:
                merged = i18n._load_cached("de")
            finally:
                i18n._cache_translations_dir = orig
        self.assertIsNotNone(merged)
        # Cache wins for keys it has...
        self.assertEqual(merged["app.title"], "COMMUNITY-REFRESHED TITLE")
        # ...bundled fills what the stale cache predates.
        self.assertIn("info.variant_pointer", merged)
        self.assertIn("dialog.language.unreviewed", merged)

    def test_missing_both_returns_none(self):
        import tempfile
        import i18n
        with tempfile.TemporaryDirectory() as tmp:
            orig_cache = i18n._cache_translations_dir
            orig_bundled = i18n._bundled_translations_dir
            i18n._cache_translations_dir = lambda: tmp
            i18n._bundled_translations_dir = lambda: tmp
            try:
                self.assertIsNone(i18n._load_cached("de"))
            finally:
                i18n._cache_translations_dir = orig_cache
                i18n._bundled_translations_dir = orig_bundled


class TestVariantPointerTranslations(unittest.TestCase):
    """The Instructions panel's pointer to the relocated variant walkthrough
    must exist, translated, in every catalog."""

    LANGS = ["zh-CN", "fr", "de", "it", "es", "ar", "ru"]

    def test_pointer_key_translated_everywhere(self):
        repo = os.path.dirname(__file__)
        with open(os.path.join(repo, "translations", "en.json"),
                  encoding="utf-8") as f:
            en_val = json.load(f)["info.variant_pointer"]
        for code in self.LANGS:
            with open(os.path.join(repo, "translations", f"{code}.json"),
                      encoding="utf-8") as f:
                val = json.load(f).get("info.variant_pointer")
            self.assertIsInstance(val, str, f"{code}: missing pointer key")
            self.assertNotEqual(val.strip(), en_val.strip(),
                                f"{code}: pointer echoes English")


class TestVariantGroupTranslations(unittest.TestCase):
    """Mirror of TestRadioStringTranslations for group-level identification
    strings. The question/steps of every variant group must have a
    non-echoed translation in each shipped catalog, keyed
    `variant_group.<group_id>.<field>`."""

    REQUIRED_LANGS = ["zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    TRANSLATABLE_FIELDS = ("question", "steps")

    def setUp(self):
        import json, os
        repo = os.path.dirname(__file__)
        data = json.load(open(os.path.join(repo, "radios.json")))
        self.groups = data.get("variant_groups", {})
        self.catalogs = {}
        for code in self.REQUIRED_LANGS:
            path = os.path.join(repo, "translations", f"{code}.json")
            self.catalogs[code] = json.load(open(path, encoding="utf-8"))

    def test_every_group_field_translated_in_every_lang(self):
        missing = []
        for gid, group in self.groups.items():
            for field in self.TRANSLATABLE_FIELDS:
                src = group.get(field)
                if not isinstance(src, str) or not src.strip():
                    continue
                key = f"variant_group.{gid}.{field}"
                for code, cat in self.catalogs.items():
                    if key not in cat:
                        missing.append(f"{code}: {key}")
        self.assertEqual(missing, [],
                         f"{len(missing)} missing variant-group translations: "
                         f"{missing[:5]}")

    def test_group_translations_are_actually_translated(self):
        echoed = []
        for gid, group in self.groups.items():
            for field in self.TRANSLATABLE_FIELDS:
                src = group.get(field)
                if not isinstance(src, str) or not src.strip():
                    continue
                key = f"variant_group.{gid}.{field}"
                for code, cat in self.catalogs.items():
                    if cat.get(key, "").strip() == src.strip():
                        echoed.append(f"{code}: {key}")
        self.assertEqual(echoed, [],
                         f"{len(echoed)} variant-group translations identical "
                         f"to English source (model echo): {echoed[:5]}")


class TestEndToEndFlashKDH(unittest.TestCase):
    """Drive flash_firmware.flash_to_port end-to-end against a mock radio.

    These exercise the full send/receive state machine — handshake, chunk-count
    announce, per-chunk streaming, retry-on-error, finalize — which the framing
    tests above never touch. The mock is a strict bootloader: it verifies CRCs,
    enforces command ordering, and reassembles the bytes it was sent so we can
    assert the radio received exactly the firmware, padded, in order.
    """

    def setUp(self):
        import mock_bootloader as mb
        self.flash_firmware = fw
        self.mb = mb

    def _firmware(self, size):
        header = struct.pack("<II", 0x200078E0, 0x08001185)
        return header + bytes((i * 7) & 0xFF for i in range(size - len(header)))

    def _padded(self, firmware):
        pad = (-len(firmware)) % 1024
        return firmware + b"\x00" * pad

    def _flash(self, engine, firmware):
        logs, prog = [], []
        with self.mb.patch_serial(self.flash_firmware, engine=engine):
            self.flash_firmware.flash_to_port(
                "/dev/mock", firmware,
                log_cb=logs.append, progress_cb=prog.append)
        return logs, prog

    def test_full_flash_delivers_exact_bytes(self):
        firmware = self._firmware(3 * 1024 + 200)   # 4 chunks, last padded
        engine = self.mb.KDHBootloader()
        _, prog = self._flash(engine, firmware)
        self.assertTrue(engine.finished)
        self.assertEqual(len(engine.received_chunks), 4)
        self.assertEqual(engine.reassembled_firmware(), self._padded(firmware))
        self.assertAlmostEqual(prog[-1], 100.0)

    def test_command_sequence_and_order(self):
        firmware = self._firmware(2 * 1024)
        engine = self.mb.KDHBootloader()
        self._flash(engine, firmware)
        cmds = engine.commands_seen()
        # Handshake first, then announce, then the data chunks, then end.
        self.assertEqual(cmds[0], fw.CMD_HANDSHAKE)
        self.assertEqual(cmds[1], fw.CMD_UPDATE_DATA_PACKAGES)
        self.assertEqual(cmds[-1], fw.CMD_UPDATE_END)
        self.assertEqual(cmds.count(fw.CMD_UPDATE), 2)

    def test_announced_chunk_count_matches_data(self):
        firmware = self._firmware(5 * 1024)
        engine = self.mb.KDHBootloader()
        self._flash(engine, firmware)
        self.assertEqual(engine.expected_chunks, 5)
        self.assertEqual(len(engine.received_chunks), engine.expected_chunks)

    def test_retryable_error_recovers(self):
        # Chunk 1 NAKs once (0xE2) then succeeds; the flasher must resend it and
        # still deliver every byte in order.
        firmware = self._firmware(3 * 1024)
        engine = self.mb.KDHBootloader(chunk_nak_once={1})
        self._flash(engine, firmware)
        self.assertTrue(engine.finished)
        self.assertEqual(len(engine.received_chunks), 3)
        self.assertEqual(engine.reassembled_firmware(), self._padded(firmware))

    def test_corrupted_chunk_reply_aborts_without_resend(self):
        # Fix 7 (review): a bad-CRC reply to a data chunk means the radio most
        # likely wrote it; whether a resend overwrites or appends is unknown,
        # so the flash stops instead of resending that chunk.
        import contextlib, io
        firmware = self._firmware(4 * 1024)
        engine = self.mb.KDHBootloader(corrupt_reply_once={2})
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError) as cm:
                self._flash(engine, firmware)
        self.assertIn("not written twice", str(cm.exception))
        self.assertFalse(engine.finished)
        self.assertEqual(engine.commands_seen().count(fw.CMD_UPDATE), 3)
        self.assertNotIn(fw.CMD_UPDATE_END, engine.commands_seen())

    def test_corrupted_handshake_reply_is_retried(self):
        # Non-data commands are safe to resend: one corrupted handshake reply
        # is retried and the flash completes with exact bytes.
        import contextlib, io
        firmware = self._firmware(3 * 1024)
        engine = self.mb.KDHBootloader(corrupt_handshake_once=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self._flash(engine, firmware)
        self.assertTrue(engine.finished)
        self.assertEqual(engine.commands_seen().count(fw.CMD_HANDSHAKE), 2)
        self.assertEqual(engine.reassembled_firmware(), self._padded(firmware))

    def test_persistent_corruption_fails_cleanly(self):
        import contextlib, io
        saved = fw.time
        fw.time = types.SimpleNamespace(sleep=lambda s: None, time=saved.time)
        try:
            engine = self.mb.KDHBootloader(corrupt_all_replies=True)
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError) as cm:
                    self._flash(engine, self._firmware(2 * 1024))
        finally:
            fw.time = saved
        self.assertIn("Corrupted reply", str(cm.exception))
        self.assertEqual(len(engine.received_chunks), 0)
        self.assertEqual(engine.commands_seen(), [fw.CMD_HANDSHAKE] * 5)

    def test_fatal_error_aborts(self):
        firmware = self._firmware(3 * 1024)
        engine = self.mb.KDHBootloader(chunk_fatal=(1, 0xE4))  # flash write error
        with self.assertRaises(RuntimeError):
            self._flash(engine, firmware)
        self.assertFalse(engine.finished)

    def test_bad_handshake_aborts_before_streaming(self):
        firmware = self._firmware(2 * 1024)
        engine = self.mb.KDHBootloader(bad_handshake=True)
        with self.assertRaises(RuntimeError):
            self._flash(engine, firmware)
        self.assertEqual(len(engine.received_chunks), 0)

    def test_probe_port_detects_bootloader(self):
        engine = self.mb.KDHBootloader()
        with self.mb.patch_serial(self.flash_firmware, engine=engine):
            self.assertTrue(self.flash_firmware.probe_port("/dev/mock"))

    def test_out_of_order_command_rejected(self):
        # Directly poke the state machine: a data chunk before the count
        # announce must be refused with 0xE5 (command error), so a flasher that
        # skipped the announce step would fail here instead of on a radio.
        engine = self.mb.KDHBootloader()
        engine.state = "handshaked"          # handshaked but no chunk count yet
        pkt = fw.build_packet(fw.CMD_UPDATE, 0, b"\x00" * 1024)
        resp = engine.handle(pkt)
        # response args byte carries the error code
        self.assertEqual(resp[2], 0xE5)


class TestEndToEndFlashBTF(unittest.TestCase):
    """Drive flash_btf.flash_to_port end-to-end against a mock RT-950 Pro."""

    def setUp(self):
        import flash_btf
        import mock_bootloader as mb
        self.flash_btf = flash_btf
        self.mb = mb

    def _btf(self, data_chunks):
        size = self.flash_btf.BTF_KEY_OFFSET + self.flash_btf.BTF_KEY_SIZE \
            + data_chunks * 1024
        blob = bytearray(struct.pack("<II", 0x20001000, 0x08003185))
        blob += bytes((i * 3) & 0xFF for i in range(size - 8))
        sig = b"RT950PRO\x00"
        blob[self.flash_btf.BTF_MODEL_OFFSET:
             self.flash_btf.BTF_MODEL_OFFSET + len(sig)] = sig
        return bytes(blob)

    def _padded(self, blob):
        pad = (-len(blob)) % 1024
        return blob + b"\x00" * pad

    def _flash(self, engine, blob):
        import contextlib
        import io
        logs = []
        with contextlib.redirect_stdout(io.StringIO()):
            with self.mb.patch_serial(self.flash_btf, engine=engine):
                self.flash_btf.flash_to_port(
                    "/dev/mock", blob, log_cb=logs.append)
        return logs

    def test_full_btf_flash_delivers_exact_bytes(self):
        blob = self._btf(3)
        engine = self.mb.BTFBootloader()
        self._flash(engine, blob)
        self.assertTrue(engine.finished)
        self.assertEqual(engine.reassembled_firmware(), self._padded(blob))

    def test_btf_command_sequence(self):
        blob = self._btf(2)
        engine = self.mb.BTFBootloader()
        self._flash(engine, blob)
        import flash_btf as b
        cmds = engine.commands_seen()
        self.assertEqual(cmds[0], b.CMD_PROBE)
        self.assertIn(b.CMD_VERSION, cmds)
        self.assertIn(b.CMD_MODEL, cmds)
        self.assertIn(b.CMD_PKG_COUNT, cmds)
        self.assertEqual(cmds[-1], b.CMD_END)

    def test_btf_pkg_count_is_chunks_minus_one(self):
        blob = self._btf(4)
        total = math.ceil(len(blob) / 1024)
        engine = self.mb.BTFBootloader()
        self._flash(engine, blob)
        # flash_btf announces (total_chunks - 1); the radio decodes it back to
        # the full count and receives exactly that many chunks.
        self.assertEqual(engine.expected_chunks, total)
        self.assertEqual(len(engine.received_chunks), total)

    def test_btf_retryable_error_recovers(self):
        blob = self._btf(3)
        engine = self.mb.BTFBootloader(chunk_nak_once={1})
        self._flash(engine, blob)
        self.assertTrue(engine.finished)
        self.assertEqual(engine.reassembled_firmware(), self._padded(blob))

    def test_btf_model_mismatch_aborts(self):
        blob = self._btf(2)
        engine = self.mb.BTFBootloader(model_mismatch=True)
        with self.assertRaises(RuntimeError):
            self._flash(engine, blob)
        self.assertEqual(len(engine.received_chunks), 0)

    def test_btf_probe_port_detects_bootloader(self):
        engine = self.mb.BTFBootloader()
        with self.mb.patch_serial(self.flash_btf, engine=engine):
            self.assertTrue(self.flash_btf.probe_port("/dev/mock"))

    def _silent_flash(self, silent_at):
        # Fake clock: each time() call advances 10 ms so read timeouts expire
        # without real waiting.
        clock = {"t": 0.0}

        def fake_time():
            clock["t"] += 0.01
            return clock["t"]
        saved = self.flash_btf.time
        self.flash_btf.time = types.SimpleNamespace(
            time=fake_time, sleep=lambda s: None)
        try:
            engine = self.mb.BTFBootloader(silent_at=silent_at)
            with self.assertRaises(TimeoutError) as cm:
                self._flash(engine, self._btf(3))
        finally:
            self.flash_btf.time = saved
        return engine, str(cm.exception)

    def test_btf_silent_radio_reports_step(self):
        # Fix 8: a missing reply used to crash with a TypeError formatting
        # None as 0x{:02X}; now it is a TimeoutError naming the step.
        b = self.flash_btf
        _, msg = self._silent_flash((b.CMD_MODEL, None))
        self.assertIn("No response from radio at step: model verification", msg)
        engine, msg = self._silent_flash((b.CMD_DATA, 1))
        self.assertIn("chunk 2/", msg)
        self.assertFalse(engine.finished)

    def test_btf_end_nonack_is_tolerated(self):
        # The radio may reset mid-END and reply with a non-ACK status; the
        # flasher treats that as still-successful (logs, does not raise).
        blob = self._btf(2)
        engine = self.mb.BTFBootloader(end_status=0xE5)
        logs = self._flash(engine, blob)
        self.assertTrue(engine.finished)
        self.assertTrue(any("complete" in m.lower() for m in logs))


class TestBatchFlashRouting(unittest.TestCase):
    """Multiple ports route to independent mock radios (batch-flash shape)."""

    def test_two_ports_flash_independently(self):
        import mock_bootloader as mb
        firmware = struct.pack("<II", 0x200078E0, 0x08001185) + b"\x5A" * (2 * 1024 - 8)
        eng_a = mb.KDHBootloader()
        eng_b = mb.KDHBootloader()
        registry = {"/dev/ttyUSB0": eng_a, "/dev/ttyUSB1": eng_b}
        with mb.patch_serial(fw, registry=registry):
            for port in registry:
                fw.flash_to_port(port, firmware)
        self.assertTrue(eng_a.finished)
        self.assertTrue(eng_b.finished)
        pad = firmware + b"\x00" * ((-len(firmware)) % 1024)
        self.assertEqual(eng_a.reassembled_firmware(), pad)
        self.assertEqual(eng_b.reassembled_firmware(), pad)


class TestFlashControllerWrappers(unittest.TestCase):
    """Headless, mock_bootloader-driven coverage of the extracted flash /
    dry-run / diagnostics GUI workers (gui_flash.FlashController).

    Before slice 3's driver convergence the single-flash KDH worker, the KDH
    dry-run branch and the diagnostics worker hand-rolled ``serial.Serial`` +
    ``send_command`` inline, so none of them had any headless coverage — they
    could only be verified against a real radio. They now delegate to the
    already-tested driver functions (``fw.flash_to_port`` / ``fw.dry_run`` /
    ``driver.diagnostic_probe``), so the GUI wrapper is exercisable end-to-end
    through ``mock_bootloader.patch_serial``, exactly like TestEndToEndFlashKDH
    drives the driver directly. The controller touches widgets only through the
    frame, so we bind it to a lightweight stub with fake widgets and a
    synchronous ``wx.CallAfter``; the driver ``time.sleep`` pacing is stubbed
    out so the suite stays fast."""

    def setUp(self):
        try:
            import gui_flash
            import mock_bootloader as mb
            import flash_btf
            import i18n
        except ImportError:
            self.skipTest("gui_flash / mock_bootloader not importable")
        i18n.load_bundled_en()
        self.gf = gui_flash
        self.mb = mb
        self.fw = fw
        self.btf = flash_btf
        import firmware_manifest as fm_mod
        self.fm = fm_mod
        self._orig_state_file = fm_mod.STATE_FILE
        self._orig_state_dir = fm_mod.STATE_DIR
        self._tmpdir = tempfile.mkdtemp()
        fm_mod.STATE_FILE = os.path.join(self._tmpdir, "state.json")
        fm_mod.STATE_DIR = self._tmpdir
        # Route worker->widget writes synchronously and stub the report dialog.
        self._saved_wx = gui_flash.wx
        self._saved_dialog = gui_flash.show_test_report_dialog
        gui_flash.wx = self._FakeWx
        gui_flash.show_test_report_dialog = lambda *a, **k: None
        # Stub the drivers' serial-pacing sleeps (MockSerial answers
        # synchronously, so the 0.02s/chunk and 1.0s diag waits are pure
        # latency the headless test shouldn't pay).
        import time as _time
        noslp = types.SimpleNamespace(sleep=lambda *a, **k: None, time=_time.time)
        self._saved_fw_time = fw.time
        self._saved_btf_time = flash_btf.time
        fw.time = noslp
        flash_btf.time = noslp

    def tearDown(self):
        self.gf.wx = self._saved_wx
        self.gf.show_test_report_dialog = self._saved_dialog
        self.fw.time = self._saved_fw_time
        self.btf.time = self._saved_btf_time
        self.fm.STATE_FILE = self._orig_state_file
        self.fm.STATE_DIR = self._orig_state_dir
        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    class _FakeWx:
        @staticmethod
        def CallAfter(func, *a, **k):
            func(*a, **k)

    class _FakeWidget:
        def __init__(self, value=None):
            self.value = value
            self.enabled = None
            self.label = None

        def Enable(self, flag=True):
            self.enabled = flag

        def SetValue(self, v):
            self.value = v

        def GetValue(self):
            return self.value

        def Clear(self):
            self.value = ""

        def AppendText(self, s):
            self.value = (self.value or "") + s

        def SetLabel(self, s):
            self.label = s

    class _SilentEngine:
        """A radio that swallows the probe and answers nothing (diag "no
        response" path)."""
        def try_extract(self, buf):
            return ("packet", len(buf)) if buf else (None, 0)

        def handle(self, packet):
            return b""

    def _frame(self, radio, **overrides):
        f = types.SimpleNamespace()
        f._closing = False
        f._busy = True
        f._busy_state = "flashing"
        f._terminal_state = None
        f.log = self._FakeWidget("")
        f.progress = self._FakeWidget(0)
        for name in ("flash_btn", "dryrun_btn", "diag_btn", "download_btn",
                     "refresh_btn", "select_all_btn", "select_none_btn",
                     "radio_combo", "browse_btn"):
            setattr(f, name, self._FakeWidget())
        f.file_path = self._FakeWidget("")
        f.handset_status = []
        f.handset_progress = []
        f._set_handset_status = lambda idx, s: f.handset_status.append((idx, s))
        f._set_handset_progress = lambda idx, s: f.handset_progress.append((idx, s))
        f._get_selected_radio = lambda: radio
        f._driver_for = lambda r: (
            self.btf if (r or {}).get("protocol") == "btf" else self.fw)
        f._get_firmware_url_and_version = lambda r: (None, None)
        f._is_permission_denied = lambda e: False
        f._log_dialout_hint = lambda port: None
        f._set_hint = lambda s: None
        f._compute_hint_state = lambda: "computed"
        f._update_radio_info = lambda: None
        f._update_workflow_gating = lambda: None
        for k, v in overrides.items():
            setattr(f, k, v)
        return f

    def _job(self, ctrl, path, selected=()):
        """Build the FlashJob on the "GUI thread", then make the live selection
        unreadable: a worker that re-reads it after the job is built fails."""
        frame = ctrl.frame
        frame._handset_ports = [{"device": "/dev/mock", "cable": "PC03"}]
        job = ctrl.make_job(path, selected)

        def _no_reads(*a, **k):
            raise AssertionError("worker re-read the GUI selection")
        frame._get_selected_radio = _no_reads
        frame._handset_ports = None
        return job

    def test_job_is_immutable_snapshot(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio)
        ctrl = self.gf.FlashController(frame)
        job = self._job(ctrl, "/x.kdhx", (0,))
        radio["id"] = "changed"            # later GUI-side mutation
        self.assertEqual(job.radio["id"], "acme-x1")
        self.assertEqual(job.ports, ((0, "/dev/mock", "PC03"),))
        with self.assertRaises(AttributeError):
            job.firmware_path = "/other"

    def _valid_kdh(self, nchunks=2):
        header = struct.pack("<II", 0x200078E0, 0x08001185)
        size = nchunks * 1024
        return header + bytes((i * 7) & 0xFF for i in range(size - len(header)))

    def _write(self, data, name):
        path = os.path.join(self._tmpdir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    # -- single-flash KDH wrapper (converged onto fw.flash_to_port) ------- #
    def test_single_flash_kdh_delivers_bytes_and_completes(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio)
        firmware = self._valid_kdh(3)
        path = self._write(firmware, "ACME_V1.2_x.kdhx")
        ctrl = self.gf.FlashController(frame)
        engine = self.mb.KDHBootloader()
        with self.mb.patch_serial(self.fw, engine=engine):
            ctrl.flash_thread(self._job(ctrl, path, (0,)))
        self.assertTrue(engine.finished)
        self.assertEqual(engine.reassembled_firmware(), firmware)
        self.assertEqual(frame._terminal_state, "complete")
        self.assertFalse(frame._busy)
        self.assertEqual(frame.progress.value, 100)
        self.assertIn((0, self.gf.STATUS_DONE), frame.handset_status)
        # The flashed version was recorded (single source of truth for the
        # same/older-version guard on the next flash).
        self.assertEqual(self.fm.get_last_flashed("acme-x1")["version"], "1.2")
        # Buttons are re-enabled by the finally-block re-gating pass.
        self.assertTrue(frame.flash_btn.enabled)

    def test_single_flash_kdh_failure_marks_failed(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio)
        path = self._write(self._valid_kdh(2), "ACME_V1.2_x.kdhx")
        ctrl = self.gf.FlashController(frame)
        engine = self.mb.KDHBootloader(bad_handshake=True)
        with self.mb.patch_serial(self.fw, engine=engine):
            ctrl.flash_thread(self._job(ctrl, path, (0,)))
        self.assertFalse(engine.finished)
        self.assertEqual(frame._terminal_state, "failed")
        self.assertFalse(frame._busy)
        self.assertIn((0, self.gf.STATUS_FAILED), frame.handset_status)
        # A failed flash records nothing.
        self.assertIsNone(self.fm.get_last_flashed("acme-x1"))

    def _valid_btf(self, data_chunks=2):
        off = self.btf.BTF_KEY_OFFSET + self.btf.BTF_KEY_SIZE
        size = off + data_chunks * 1024
        blob = bytearray(struct.pack("<II", 0x20001000, 0x08003185))
        blob += bytes((i * 3) & 0xFF for i in range(size - 8))
        sig = b"RT950PRO\x00"
        blob[self.btf.BTF_MODEL_OFFSET:
             self.btf.BTF_MODEL_OFFSET + len(sig)] = sig
        return bytes(blob)

    def test_single_flash_btf_delivers_bytes_and_completes(self):
        # flash_thread dispatches a protocol="btf" radio to flash_thread_btf,
        # which delegates the wire work to fw_btf.flash_to_port. This also
        # exercises the same os-before-local-import fix in the BTF worker.
        import contextlib
        import io
        radio = {"id": "rt950", "name": "RT-950 Pro", "protocol": "btf"}
        frame = self._frame(radio)
        path = self._write(self._valid_btf(2), "RT950_V2.0_x.BTF")
        ctrl = self.gf.FlashController(frame)
        engine = self.mb.BTFBootloader()
        with contextlib.redirect_stdout(io.StringIO()):
            with self.mb.patch_serial(self.btf, engine=engine):
                ctrl.flash_thread(self._job(ctrl, path, (0,)))
        self.assertTrue(engine.finished)
        self.assertEqual(frame._terminal_state, "complete")
        self.assertFalse(frame._busy)
        self.assertIn((0, self.gf.STATUS_DONE), frame.handset_status)

    # -- dry-run wrapper (converged onto driver.dry_run) ----------------- #
    def test_dryrun_kdh_passes(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio, _busy_state="dryrun")
        path = self._write(self._valid_kdh(2), "fw.kdhx")
        ctrl = self.gf.FlashController(frame)
        ctrl.dryrun_thread(self._job(ctrl, path))
        self.assertEqual(frame._terminal_state, "dryrun_complete")
        self.assertEqual(frame.progress.value, 100)
        self.assertFalse(frame._busy)

    def test_dryrun_kdh_invalid_fails(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio, _busy_state="dryrun")
        path = self._write(b"\x00" * 100, "bad.kdhx")   # too small / bad vectors
        ctrl = self.gf.FlashController(frame)
        ctrl.dryrun_thread(self._job(ctrl, path))
        self.assertEqual(frame._terminal_state, "failed")
        self.assertFalse(frame._busy)

    # -- diagnostics wrapper (converged onto driver.diagnostic_probe) ---- #
    def test_diagnostics_kdh_responding(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio, _busy_state="diagnostics")
        ctrl = self.gf.FlashController(frame)
        engine = self.mb.KDHBootloader()
        with self.mb.patch_serial(self.fw, engine=engine):
            ctrl.diag_thread(self._job(ctrl, "", (0,)))
        self.assertEqual(frame._terminal_state, "diag_complete")
        self.assertEqual(frame.progress.value, 100)
        self.assertFalse(frame._busy)

    def test_diagnostics_btf_uses_btf_probe(self):
        radio = {"id": "rt950", "name": "RT-950 Pro", "protocol": "btf"}
        frame = self._frame(radio, _busy_state="diagnostics")
        ctrl = self.gf.FlashController(frame)
        engine = self.mb.BTFBootloader()
        with self.mb.patch_serial(self.btf, engine=engine):
            ctrl.diag_thread(self._job(ctrl, "", (0,)))
        # A BTF radio answers CMD_PROBE; the diag path dispatched through
        # _driver_for must send the BTF probe, not the KDH handshake.
        self.assertEqual(engine.commands_seen()[0], self.btf.CMD_PROBE)
        self.assertEqual(frame._terminal_state, "diag_complete")

    def test_diagnostics_no_response_fails(self):
        radio = {"id": "acme-x1", "name": "Acme X1"}
        frame = self._frame(radio, _busy_state="diagnostics")
        ctrl = self.gf.FlashController(frame)
        with self.mb.patch_serial(self.fw, engine=self._SilentEngine()):
            ctrl.diag_thread(self._job(ctrl, "", (0,)))
        self.assertEqual(frame._terminal_state, "failed")
        self.assertFalse(frame._busy)


class TestWorkflowStateMachine(unittest.TestCase):
    """Pure workflow logic extracted from FlasherFrame (gui_workflow).

    These run with no wxPython and no display — the whole point of pulling the
    hint/gating decisions out of the GUI god-class is that they're now testable
    in isolation.
    """

    def setUp(self):
        import gui_workflow
        self.w = gui_workflow

    def test_terminal_state_is_sticky(self):
        for state in ("complete", "failed", "dryrun_complete", "diag_complete"):
            # A terminal state wins even over busy / firmware / handset inputs.
            self.assertEqual(
                self.w.compute_hint_state(state, True, True, 5), state)

    def test_busy_reports_busy_state(self):
        self.assertEqual(
            self.w.compute_hint_state(None, True, True, 1), "flashing")
        self.assertEqual(
            self.w.compute_hint_state(None, True, True, 1,
                                      busy_state="downloading"), "downloading")

    def test_no_firmware_before_anything_else(self):
        self.assertEqual(
            self.w.compute_hint_state(None, False, False, 0), "no_firmware")
        # No firmware outranks having handsets checked.
        self.assertEqual(
            self.w.compute_hint_state(None, False, False, 3), "no_firmware")

    def test_no_handset_when_firmware_ready_but_none_checked(self):
        self.assertEqual(
            self.w.compute_hint_state(None, False, True, 0), "no_handset")

    def test_single_vs_batch(self):
        self.assertEqual(
            self.w.compute_hint_state(None, False, True, 1), "ready_flash")
        self.assertEqual(
            self.w.compute_hint_state(None, False, True, 2), "batch_ready")

    def test_every_state_is_a_known_hint_key(self):
        # Any state the machine can emit must have a hint.<state>.* entry.
        produced = {
            self.w.compute_hint_state(None, False, False, 0),
            self.w.compute_hint_state(None, False, True, 0),
            self.w.compute_hint_state(None, False, True, 1),
            self.w.compute_hint_state(None, False, True, 2),
            self.w.compute_hint_state(None, True, True, 1, busy_state="downloading"),
            self.w.compute_hint_state(None, True, True, 1, busy_state="flashing"),
        }
        produced |= set(self.w.TERMINAL_STATES)
        self.assertTrue(produced <= set(self.w.HINT_STATES),
                        f"unknown hint keys: {produced - set(self.w.HINT_STATES)}")

    def test_gates_download_needs_radio(self):
        g = self.w.compute_gates(radio_chosen=False, firmware_ready=True,
                                 handset_ready=True)
        self.assertFalse(g.download)
        g = self.w.compute_gates(radio_chosen=True, firmware_ready=False,
                                 handset_ready=False)
        self.assertTrue(g.download)

    def test_gates_handset_needs_firmware(self):
        self.assertFalse(self.w.compute_gates(True, False, True).handset)
        self.assertTrue(self.w.compute_gates(True, True, False).handset)

    def test_gates_flash_needs_firmware_and_handset(self):
        self.assertFalse(self.w.compute_gates(True, True, False).flash)
        self.assertFalse(self.w.compute_gates(True, False, True).flash)
        self.assertTrue(self.w.compute_gates(True, True, True).flash)

    def test_gates_return_plain_bools(self):
        # Frame passes truthy objects (e.g. a radio dict); gates must normalize.
        g = self.w.compute_gates(radio_chosen={"id": "x"}, firmware_ready=1,
                                 handset_ready=[0])
        self.assertIs(g.download, True)
        self.assertIs(g.handset, True)
        self.assertIs(g.flash, True)


class TestStatusBarModule(unittest.TestCase):
    """Pure status-bar helpers + import contract (widget tested via wx in CI)."""

    def setUp(self):
        import gui_statusbar
        self.s = gui_statusbar

    def test_status_line_text(self):
        self.assertEqual(
            self.s.status_line_text("26.12.5", "English", 150,
                                    "Version {version} · {language} · Text size {scale}%"),
            "Version 26.12.5 · English · Text size 150%")

    def test_module_imports_and_exposes_statusbar(self):
        # Importable without wxPython; StatusBar is a class in CI, None here.
        self.assertTrue(hasattr(self.s, "StatusBar"))
        self.assertTrue(self.s.RELEASES_URL.startswith("https://"))


class TestColumnsModule(unittest.TestCase):
    """Pure radio-name helper + import contract (widgets tested via wx in CI)."""

    def setUp(self):
        import gui_columns
        self.c = gui_columns

    def test_radio_display_name_no_double_stamp(self):
        # Name already starts with manufacturer -> used as-is.
        self.assertEqual(
            self.c.radio_display_name("BTECH BF-F8HP Pro", "BTECH"),
            "BTECH BF-F8HP Pro")

    def test_radio_display_name_prefixes_manufacturer(self):
        self.assertEqual(
            self.c.radio_display_name("UV-25 Plus", "Baofeng"),
            "Baofeng UV-25 Plus")

    def test_radio_display_name_strips(self):
        # Empty manufacturer must not leave a leading space.
        self.assertEqual(self.c.radio_display_name("RT-490", ""), "RT-490")

    def test_module_imports_and_exposes_columns(self):
        # Importable without wxPython; the column classes are defined in CI.
        for name in ("RadioStep", "ConnectStep", "FlashStep", "DetailsCard",
                     "FirmwareColumn", "HandsetColumn", "FlashColumn"):
            self.assertTrue(hasattr(self.c, name))


class TestVariantSelectionGating(unittest.TestCase):
    """Exercise the FlasherFrame variant-selection logic headlessly.

    The methods under test (_radio_rows / _selected_row / _get_selected_group /
    _get_selected_radio) read only plain attributes off the frame, so we bind
    them onto a lightweight stub with a fake combo instead of constructing a
    wx.Frame (which needs a display). This asserts the Download gate: a family
    row disables Download, resolving a variant enables it, and "I'm not sure"
    keeps it disabled while still exposing the group (and its firmware_page)."""

    def setUp(self):
        import importlib
        try:
            self.gm = importlib.import_module("gui_main")
        except ImportError:
            self.skipTest("gui_main not importable in this environment")
        import firmware_download as dl
        self.dl = dl
        # Locate the first variant-group family row in dropdown order, plus a
        # plain (ungrouped) radio row, so the assertions are data-driven.
        self.groups = dl.load_variant_groups()
        self.assertTrue(self.groups, "expected at least one variant group")

    class _StubCombo:
        def __init__(self, idx):
            self._idx = idx

        def GetSelection(self):
            return self._idx

    def _make_frame(self, selection):
        gm = self.gm
        stub = types.SimpleNamespace()
        stub.radios = self.dl.load_radios()
        stub._variant_choice = {}
        stub.VARIANT_UNSURE = gm.FlasherFrame.VARIANT_UNSURE
        stub.radio_combo = self._StubCombo(selection)
        # Bind the unbound methods so they run against the stub.
        for name in ("_radio_rows", "_selected_row", "_get_selected_group",
                     "_get_selected_radio"):
            setattr(stub, name, getattr(gm.FlasherFrame, name).__get__(stub))
        return stub

    def _first_group_row_index(self, stub):
        rows = stub._radio_rows()
        for i, row in enumerate(rows):
            if row["kind"] == "group":
                return i + 1, row  # +1 for the placeholder at index 0
        self.fail("no group row present in dropdown")

    def test_rows_collapse_group_members_to_one_family_row(self):
        stub = self._make_frame(0)
        rows = stub._radio_rows()
        # Every grouped member id appears behind exactly one family row.
        group_rows = [r for r in rows if r["kind"] == "group"]
        self.assertEqual(len(group_rows), len(self.groups))
        # No grouped member leaks in as its own radio row.
        grouped_ids = {o["radio_id"] for g in self.groups.values()
                       for o in g["options"]}
        radio_row_ids = {r["radio"]["id"] for r in rows if r["kind"] == "radio"}
        self.assertEqual(grouped_ids & radio_row_ids, set())

    def test_family_row_unresolved_selects_no_radio(self):
        stub = self._make_frame(0)
        idx, row = self._first_group_row_index(stub)
        stub.radio_combo._idx = idx
        # Family selected, no answer yet → the group is visible but no concrete
        # radio resolves, so Download stays gated.
        self.assertIsNotNone(stub._get_selected_group())
        self.assertIsNone(stub._get_selected_radio())

    def test_choosing_a_variant_resolves_and_enables(self):
        stub = self._make_frame(0)
        idx, row = self._first_group_row_index(stub)
        stub.radio_combo._idx = idx
        gid = row["group_id"]
        member = self.dl.variant_members(gid)[0]
        stub._variant_choice[gid] = member
        resolved = stub._get_selected_radio()
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["id"], member)

    def test_not_sure_keeps_gated_but_exposes_group_link(self):
        stub = self._make_frame(0)
        idx, row = self._first_group_row_index(stub)
        stub.radio_combo._idx = idx
        gid = row["group_id"]
        stub._variant_choice[gid] = stub.VARIANT_UNSURE
        # Still no concrete radio (Download disabled) ...
        self.assertIsNone(stub._get_selected_radio())
        # ... but the group — and its confirm link — remain available.
        group_sel = stub._get_selected_group()
        self.assertIsNotNone(group_sel)
        self.assertTrue(group_sel[1].get("firmware_page", "").startswith("https://"))

    def test_ungrouped_radio_row_resolves_directly(self):
        stub = self._make_frame(0)
        rows = stub._radio_rows()
        for i, r in enumerate(rows):
            if r["kind"] == "radio":
                stub.radio_combo._idx = i + 1
                self.assertIsNone(stub._get_selected_group())
                self.assertEqual(stub._get_selected_radio()["id"],
                                 r["radio"]["id"])
                break
        else:
            self.fail("no ungrouped radio row present")


class TestHandsetPortEnumeration(unittest.TestCase):
    """Pure port-discovery logic from the HandsetController (gui_handset).

    Runs with no pyserial and no display: enumerate_serial_ports takes an
    injectable comports() so the USB filtering / cable-naming / PC03 detection
    is testable in isolation, and poll_signature is pure. The threaded/widget
    parts of the controller are verified against real hardware.
    """

    class FakePort:
        def __init__(self, device, vid, pid, description=""):
            self.device, self.vid, self.pid = device, vid, pid
            self.description = description

    def setUp(self):
        import gui_handset
        self.h = gui_handset

    def _comports(self, *ports):
        return lambda: list(ports)

    def test_filters_non_usb_ports(self):
        # A port with no vid/pid (motherboard UART) is dropped.
        comports = self._comports(
            self.FakePort("/dev/ttyUSB0", 0x1A86, 0x7523),
            self.FakePort("/dev/ttyS0", None, None, "onboard"),
        )
        ports = self.h.enumerate_serial_ports(comports=comports)
        self.assertEqual([p["device"] for p in ports], ["/dev/ttyUSB0"])

    def test_names_known_cable_and_flags_pc03(self):
        comports = self._comports(
            self.FakePort("/dev/ttyUSB0", 0x0403, 0x6015),   # PC03
            self.FakePort("/dev/ttyUSB1", 0x1A86, 0x7523),   # CH340
        )
        ports = self.h.enumerate_serial_ports(comports=comports)
        self.assertEqual(ports[0]["cable"], "FTDI FT231X (PC03)")
        self.assertTrue(ports[0]["is_pc03"])
        self.assertEqual(ports[1]["cable"], "CH340")
        self.assertFalse(ports[1]["is_pc03"])

    def test_unknown_cable_falls_back_to_description(self):
        comports = self._comports(
            self.FakePort("/dev/ttyUSB0", 0x1234, 0x5678, "Acme UART"))
        ports = self.h.enumerate_serial_ports(comports=comports)
        self.assertEqual(ports[0]["cable"], "Acme UART")

    def test_initial_status_is_unknown(self):
        comports = self._comports(self.FakePort("/dev/ttyUSB0", 0x1A86, 0x7523))
        ports = self.h.enumerate_serial_ports(comports=comports)
        self.assertEqual(ports[0]["status"], self.h.STATUS_UNKNOWN)
        self.assertEqual(ports[0]["progress"], "")

    def test_poll_signature_is_order_independent(self):
        a = {"device": "/dev/ttyUSB0"}
        b = {"device": "/dev/ttyUSB1"}
        self.assertEqual(self.h.poll_signature([a, b]),
                         self.h.poll_signature([b, a]))

    def test_poll_signature_changes_on_plug_unplug(self):
        one = [{"device": "/dev/ttyUSB0"}]
        two = [{"device": "/dev/ttyUSB0"}, {"device": "/dev/ttyUSB1"}]
        self.assertNotEqual(self.h.poll_signature(one),
                            self.h.poll_signature(two))

    def test_module_exposes_controller_and_statuses(self):
        self.assertTrue(hasattr(self.h, "HandsetController"))
        for name in ("STATUS_UNKNOWN", "STATUS_PROBING", "STATUS_READY",
                     "STATUS_NO_RESP", "STATUS_FLASHING", "STATUS_DONE",
                     "STATUS_FAILED", "STATUS_SKIPPED"):
            self.assertTrue(hasattr(self.h, name))


class TestRadioInfoFormatting(unittest.TestCase):
    """Pure per-radio info / variant-prompt string-building from the
    HintPresenter (gui_hints).

    Runs with no display and no pyserial: ``format_radio_info(radio,
    firmware_version)`` and ``format_variant_prompt(group_id, group)`` take plain
    dicts and return the instructions text, so the name / bootloader-keys /
    connector / tested / latest-firmware / notes composition is testable in
    isolation, following the ``format_radio_info`` / ``compute_hint_state``
    precedent. Assertions build the expected line through ``i18n.t`` so they stay
    byte-identical to what the GUI renders."""

    @classmethod
    def setUpClass(cls):
        try:
            import gui_hints
            import i18n
        except ImportError:
            raise unittest.SkipTest("gui_hints / i18n not importable")
        i18n.load_bundled_en()
        cls.gh = gui_hints
        cls.i18n = i18n

    def _lines(self, radio, version):
        return self.gh.format_radio_info(radio, version).split("\n")

    def test_ungrouped_radio_renders_all_fields(self):
        t = self.i18n.t
        radio = {
            "id": "acme-x1",
            "name": "Acme X1",
            "manufacturer": "Acme",
            "bootloader_keys": "SK1 + SK2",
            "connector": "K1 Kenwood 2-pin",
            "tested": True,
            "notes": "Works on V1.0.",
        }
        lines = self._lines(radio, "1.0.3")
        # radio_display_name dedups: "Acme X1" already starts with "Acme", so
        # the manufacturer is not double-stamped.
        self.assertEqual(lines[0],
                         t("info.radio_label").format(name="Acme X1"))
        self.assertIn(t("info.bootloader_keys").format(keys="SK1 + SK2"), lines)
        self.assertIn(
            t("info.connector").format(connector="K1 Kenwood 2-pin"), lines)
        self.assertIn(t("info.tested"), lines)
        self.assertNotIn(t("info.untested"), lines)
        self.assertIn(
            t("info.latest_firmware").format(version="1.0.3"), lines)
        # Notes are preceded by a blank spacer line and rendered last.
        self.assertEqual(lines[-1], "Works on V1.0.")
        self.assertEqual(lines[-2], "")

    def test_untested_radio_shows_untested_and_omits_optional_fields(self):
        t = self.i18n.t
        radio = {"id": "bare", "name": "Bare Radio", "tested": False}
        lines = self._lines(radio, None)
        self.assertIn(t("info.untested"), lines)
        self.assertNotIn(t("info.tested"), lines)
        # No bootloader keys / connector / version / notes provided → those
        # lines are absent; only the name label + tested flag remain.
        joined = "\n".join(lines)
        self.assertNotIn("info.bootloader_keys", joined)
        self.assertNotIn(t("info.latest_firmware").format(version=""), joined)
        self.assertEqual(
            lines, [t("info.radio_label").format(name="Bare Radio"),
                    t("info.untested")])

    def test_no_version_omits_latest_firmware_line(self):
        t = self.i18n.t
        radio = {"id": "r", "name": "R", "tested": True}
        with_ver = self.gh.format_radio_info(radio, "9.9")
        without_ver = self.gh.format_radio_info(radio, None)
        self.assertIn(t("info.latest_firmware").format(version="9.9"),
                      with_ver)
        self.assertNotIn("info.latest_firmware", without_ver)

    def test_grouped_variant_member_formats_like_a_concrete_radio(self):
        # A resolved variant member is just a concrete radio dict; its info
        # renders identically to an ungrouped radio (the group only matters
        # while unresolved — see the variant-prompt test below).
        t = self.i18n.t
        with open("radios.json") as f:
            rows = json.load(f)
        rows = rows["radios"] if isinstance(rows, dict) else rows
        member = next(r for r in rows if r.get("variant_group"))
        lines = self.gh.format_radio_info(member, None).split("\n")
        # First line is always the name label; tested flag is always present.
        from gui_columns import radio_display_name
        self.assertEqual(
            lines[0],
            t("info.radio_label").format(name=radio_display_name(
                member.get("name", ""), member.get("manufacturer", ""))))
        self.assertIn(t("info.tested") if member.get("tested")
                      else t("info.untested"), lines)
        if member.get("bootloader_keys"):
            self.assertIn(
                t("info.bootloader_keys").format(
                    keys=self.i18n.t_radio_field(
                        member["id"], "bootloader_keys",
                        member["bootloader_keys"])), lines)

    def test_variant_prompt_renders_question_and_steps(self):
        t = self.i18n.t
        group = {
            "name": "Widget Pro",
            "manufacturer": "Acme",
            "question": "Which board revision?",
            "steps": "Open the battery door and read the label.",
        }
        out = self.gh.format_variant_prompt("widget-pro-family", group)
        lines = out.split("\n")
        # Name doesn't start with the manufacturer, so it's prefixed.
        self.assertEqual(
            lines[0],
            t("info.radio_label").format(name="Acme Widget Pro"))
        self.assertIn(t("info.variant_question"), lines)
        self.assertIn("Which board revision?", lines)
        self.assertIn(t("info.variant_steps"), lines)
        self.assertIn("Open the battery door and read the label.", lines)

    def test_variant_prompt_from_real_group(self):
        with open("radios.json") as f:
            radios = json.load(f)
        groups = radios.get("variant_groups", {}) if isinstance(radios, dict) \
            else {}
        if not groups:
            self.skipTest("no variant_groups in radios.json")
        gid, group = next(iter(groups.items()))
        out = self.gh.format_variant_prompt(gid, group)
        # Non-empty and includes the group's identification question text.
        self.assertTrue(out)
        if group.get("question"):
            self.assertIn(group["question"], out)


class TestHintPresenterModule(unittest.TestCase):
    """The gui_hints module exposes the presenter + pure helpers under the
    names the frame delegators and tests rely on."""

    def setUp(self):
        try:
            import gui_hints
        except ImportError:
            self.skipTest("gui_hints not importable")
        self.gh = gui_hints

    def test_module_exposes_presenter_and_pure_helpers(self):
        self.assertTrue(hasattr(self.gh, "HintPresenter"))
        self.assertTrue(callable(self.gh.format_radio_info))
        self.assertTrue(callable(self.gh.format_variant_prompt))

    def test_frame_keeps_same_named_delegators(self):
        # Extraction must not rename the call-site surface: the frame still
        # exposes _set_hint / _compute_hint_state / _get_hint_copy /
        # _format_radio_info / _on_state_change and the HINT_STATES /
        # _RADIO_INFO_STATES class attributes (workers, retranslate_ui and
        # HandsetController call these by name).
        import importlib
        try:
            gm = importlib.import_module("gui_main")
        except ImportError:
            self.skipTest("gui_main not importable in this environment")
        for name in ("_set_hint", "_compute_hint_state", "_get_hint_copy",
                     "_format_radio_info", "_on_state_change"):
            self.assertTrue(hasattr(gm.FlasherFrame, name),
                            f"frame lost delegator {name}")
        self.assertTrue(hasattr(gm.FlasherFrame, "HINT_STATES"))
        self.assertTrue(hasattr(gm.FlasherFrame, "_RADIO_INFO_STATES"))


class TestDownloadController(unittest.TestCase):
    """Headless coverage of the extracted DownloadController (gui_download).

    The controller drives widgets only through the frame, so we bind it to a
    lightweight stub with fake widgets / plumbing instead of a wx.Frame (which
    needs a display). This exercises the firmware-discovery resolution (manifest
    vs radios.json, variant-gated Download label/state) and the download worker's
    progress scaling / terminal-state transitions with a fake ``dl``. No display,
    no network, no pyserial — following the enumerate_serial_ports /
    format_radio_info precedent."""

    def setUp(self):
        try:
            import gui_download
            import i18n
        except ImportError:
            self.skipTest("gui_download / i18n not importable")
        i18n.load_bundled_en()
        self.gd = gui_download
        self.i18n = i18n

    # -- small fakes ----------------------------------------------------- #
    class _FakeButton:
        def __init__(self):
            self.enabled = None
            self.label = None

        def Enable(self, flag=True):
            self.enabled = flag

        def SetLabel(self, text):
            self.label = text

    class _FakeText:
        def __init__(self):
            self.value = None

        def SetValue(self, v):
            self.value = v

        def Clear(self):
            self.value = ""

    def _stub_frame(self, **overrides):
        """A SimpleNamespace frame with the collaborators the controller reads.

        Records log lines, progress values, set_buttons calls and hint states so
        assertions can inspect what the worker posted."""
        f = types.SimpleNamespace()
        f._closing = False
        f._busy = False
        f._busy_state = None
        f._terminal_state = "sentinel"
        f.download_btn = self._FakeButton()
        f.file_path = self._FakeText()
        f.log = self._FakeText()
        f.progress_values = []
        f.log_lines = []
        f.set_buttons_calls = []
        f.hint_states = []
        f.set_progress = lambda pct: f.progress_values.append(pct)
        f.log_msg = lambda msg: f.log_lines.append(msg)
        f.set_buttons = lambda enabled: f.set_buttons_calls.append(enabled)
        f._set_hint = lambda state: f.hint_states.append(state)
        f._compute_hint_state = lambda: "computed"
        f._update_workflow_gating = lambda: None
        f._render_variant_options = lambda *a: setattr(f, "rendered_group", a)
        f._clear_variant_panel = lambda: setattr(f, "variant_cleared", True)
        f._get_selected_radio = lambda: None
        f._get_selected_group = lambda: None
        for k, v in overrides.items():
            setattr(f, k, v)
        return f

    class _FakeCallAfterWx:
        """Stand-in for the wx module: CallAfter runs synchronously so the
        headless test can assert on the resulting widget writes."""
        @staticmethod
        def CallAfter(func, *args, **kwargs):
            func(*args, **kwargs)

    def _controller(self, frame):
        dc = self.gd.DownloadController(frame)
        return dc

    # -- module surface / delegators ------------------------------------- #
    def test_module_exposes_controller(self):
        self.assertTrue(hasattr(self.gd, "DownloadController"))

    def test_frame_keeps_same_named_delegators(self):
        import importlib
        try:
            gm = importlib.import_module("gui_main")
        except ImportError:
            self.skipTest("gui_main not importable in this environment")
        for name in ("on_download", "on_browse", "on_radio_changed",
                     "_update_radio_info", "_get_firmware_url_and_version",
                     "_download_thread", "_fetch_manifest", "_check_update",
                     "_notify_update", "_show_update_link"):
            self.assertTrue(hasattr(gm.FlasherFrame, name),
                            f"frame lost delegator {name}")
        # manifest is a property shim over the controller (not a plain attr).
        self.assertIsInstance(gm.FlasherFrame.manifest, property)

    # -- firmware discovery ---------------------------------------------- #
    def test_manifest_url_and_version_win_over_radios_json(self):
        dc = self._controller(self._stub_frame())
        dc.manifest = {"acme-x1": {"firmware_version": "1.2",
                                   "firmware_url": "https://example.com/new.zip"}}
        radio = {"id": "acme-x1",
                 "firmware_url": "https://example.com/old.zip"}
        url, version = dc.get_firmware_url_and_version(radio)
        self.assertEqual(url, "https://example.com/new.zip")
        self.assertEqual(version, "1.2")

    def test_falls_back_to_radios_json_without_manifest(self):
        dc = self._controller(self._stub_frame())
        dc.manifest = None
        radio = {"id": "acme-x1",
                 "firmware_url": "https://example.com/old.zip"}
        url, version = dc.get_firmware_url_and_version(radio)
        self.assertEqual(url, "https://example.com/old.zip")
        self.assertIsNone(version)

    # -- update_radio_info: variant-gated + concrete paths --------------- #
    def test_update_radio_info_gates_unresolved_variant_group(self):
        t = self.i18n.t
        group = ("acme-family", {"name": "Acme Fam", "manufacturer": "Acme"})
        frame = self._stub_frame(
            _get_selected_radio=lambda: None,
            _get_selected_group=lambda: group,
        )
        dc = self._controller(frame)
        dc.update_radio_info()
        # Family answer controls are (re)rendered, Download stays disabled with
        # the "identify first" label, and the hint is refreshed.
        self.assertEqual(frame.rendered_group, group)
        self.assertFalse(frame.download_btn.enabled)
        self.assertEqual(frame.download_btn.label, t("button.identify_first"))
        self.assertEqual(frame.hint_states[-1], "computed")

    def test_update_radio_info_enables_download_for_concrete_radio(self):
        t = self.i18n.t
        radio = {"id": "acme-x1", "name": "Acme X1",
                 "firmware_url": "https://example.com/fw.zip"}
        frame = self._stub_frame(
            _get_selected_radio=lambda: radio,
            _get_selected_group=lambda: None,
        )
        dc = self._controller(frame)
        dc.manifest = {"acme-x1": {"firmware_version": "3.1",
                                   "firmware_url": "https://example.com/fw.zip"}}
        dc.update_radio_info()
        self.assertTrue(frame.variant_cleared)
        self.assertTrue(frame.download_btn.enabled)
        self.assertEqual(frame.download_btn.label,
                         t("button.download_versioned").format(version="3.1"))

    def test_update_radio_info_bails_while_closing(self):
        frame = self._stub_frame(_closing=True)
        dc = self._controller(frame)
        dc.update_radio_info()  # must not touch widgets
        self.assertIsNone(frame.download_btn.label)
        self.assertEqual(frame.hint_states, [])

    # -- download worker: progress scaling + terminal state -------------- #
    def test_download_thread_scales_progress_and_completes(self):
        frame = self._stub_frame()
        dc = self._controller(frame)
        dc.manifest = {}   # fetched already: no network in this test
        radio = {"id": "acme-x1", "name": "Acme X1",
                 "firmware_url": "https://example.com/fw.zip"}

        def fake_extract(radio_id, progress_callback=None, url_override=None,
                         expected_sha256=None):
            progress_callback(50)   # mid-download
            return ("/tmp/acme.kdhx", None)

        saved_dl = self.gd.dl
        saved_wx = self.gd.wx
        try:
            self.gd.dl = types.SimpleNamespace(download_and_extract=fake_extract)
            self.gd.wx = self._FakeCallAfterWx
            dc.download_thread(radio, url="https://example.com/fw.zip",
                               expected_sha256="0" * 64)
        finally:
            self.gd.dl = saved_dl
            self.gd.wx = saved_wx

        # 50% download progress is scaled to 80% of the bar (50 * 0.8 == 40),
        # then the extract step drives it to 100.
        self.assertIn(40.0, frame.progress_values)
        self.assertEqual(frame.progress_values[-1], 100)
        self.assertEqual(frame.file_path.value, "/tmp/acme.kdhx")
        self.assertIsNone(frame._terminal_state)   # cleared on success
        self.assertFalse(frame._busy)
        self.assertEqual(frame.set_buttons_calls[-1], True)

    def test_download_before_manifest_fetch_still_uses_hash_pin(self):
        # Review: Download clicked before the startup manifest fetch finished
        # must not skip the SHA-256 pin; the worker fetches the manifest.
        frame = self._stub_frame()
        dc = self._controller(frame)
        self.assertIsNone(dc.manifest)
        radio = {"id": "acme-x1", "name": "Acme X1",
                 "firmware_url": "https://example.com/fw.zip"}
        seen = {}

        def fake_extract(radio_id, progress_callback=None, url_override=None,
                         expected_sha256=None):
            seen["sha"] = expected_sha256
            return ("/tmp/acme.kdhx", None)

        saved = self.gd.dl, self.gd.wx, self.gd.fm.fetch_manifest
        try:
            self.gd.dl = types.SimpleNamespace(download_and_extract=fake_extract)
            self.gd.wx = self._FakeCallAfterWx
            self.gd.fm.fetch_manifest = lambda force=False: {"acme-x1": {
                "firmware_url": "https://example.com/fw.zip",
                "firmware_sha256": "ab" * 32}}
            dc.download_thread(radio, url="https://example.com/fw.zip")
        finally:
            self.gd.dl, self.gd.wx, self.gd.fm.fetch_manifest = saved
        self.assertEqual(seen["sha"], "ab" * 32)

    def test_download_thread_marks_failure(self):
        frame = self._stub_frame()
        dc = self._controller(frame)
        dc.manifest = {}
        radio = {"id": "acme-x1", "name": "Acme X1",
                 "firmware_url": "https://example.com/fw.zip",
                 "firmware_page": "https://example.com/page"}

        def boom(*a, **k):
            raise RuntimeError("No direct download URL for this radio")

        saved_dl = self.gd.dl
        saved_wx = self.gd.wx
        try:
            self.gd.dl = types.SimpleNamespace(download_and_extract=boom)
            self.gd.wx = self._FakeCallAfterWx
            dc.download_thread(radio, url="https://example.com/fw.zip",
                               expected_sha256="0" * 64)
        finally:
            self.gd.dl = saved_dl
            self.gd.wx = saved_wx

        self.assertEqual(frame._terminal_state, "failed")
        self.assertFalse(frame._busy)
        self.assertEqual(frame.set_buttons_calls[-1], True)
        # The firmware_page is surfaced when the URL is missing.
        self.assertTrue(any("example.com/page" in line for line in frame.log_lines))


class TestSerialPerms(unittest.TestCase):
    """serial_perms: pure permission check with injected system hooks."""

    ETC_DEBIAN = "root:x:0:\ndialout:x:20:erik\n"
    UID_GROUPS = {20: "dialout", 14: "uucp", 0: "root"}

    def _env(self, **kw):
        import serial_perms as sp
        files = kw.pop("files", {})
        devices = kw.pop("devices", ["/dev/ttyUSB0"])
        dev_gid = kw.pop("dev_gid", 20)
        names = kw.pop("names", self.UID_GROUPS)
        existing = set(devices) | set(kw.pop("exist", []))
        opts = dict(
            platform="linux",
            environ={},
            glob=lambda pat: [d for d in devices if pat.rstrip("*") in d],
            exists=lambda p: p in existing,
            access=lambda p, m: False,
            stat_gid=lambda p: dev_gid,
            getgroups=lambda: [1000],
            getgid=lambda: 1000,
            group_name=lambda gid: names[gid],
            username=lambda: "erik",
            read_text=lambda p: files.get(p),
        )
        opts.update(kw)
        return sp.Env(**opts)

    def setUp(self):
        import serial_perms
        self.sp = serial_perms

    def test_debian_accessible_is_ok(self):
        env = self._env(files={"/etc/group": self.ETC_DEBIAN},
                        access=lambda p, m: True, getgroups=lambda: [1000, 20])
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.OK)
        self.assertEqual(r.commands, [])

    def test_debian_needs_group(self):
        env = self._env(files={"/etc/group": "dialout:x:20:\n"})
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.NEEDS_GROUP)
        self.assertEqual(r.group, "dialout")
        self.assertFalse(r.image_based)
        self.assertEqual(r.commands, ["sudo usermod -aG dialout $USER"])

    def test_arch_uucp(self):
        env = self._env(files={"/etc/group": "uucp:x:14:\n"}, dev_gid=14)
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.NEEDS_GROUP)
        self.assertEqual(r.commands, ["sudo usermod -aG uucp $USER"])

    def test_image_based_fedora_copies_group_first(self):
        env = self._env(files={"/etc/group": "root:x:0:\n",
                               "/usr/lib/group": "dialout:x:20:\n"},
                        exist=["/run/ostree-booted"])
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.NEEDS_GROUP)
        self.assertTrue(r.image_based)
        self.assertTrue(r.needs_copy)
        self.assertEqual(r.commands, [
            "grep -E '^dialout:' /usr/lib/group | sudo tee -a /etc/group",
            "sudo usermod -aG dialout $USER"])

    def test_image_based_after_copy_only_usermod(self):
        env = self._env(files={"/etc/group": "dialout:x:20:\n",
                               "/usr/lib/group": "dialout:x:20:\n"},
                        exist=["/run/ostree-booted"])
        r = self.sp.check(env=env)
        self.assertTrue(r.image_based)
        self.assertFalse(r.needs_copy)
        self.assertEqual(r.commands, ["sudo usermod -aG dialout $USER"])

    def test_needs_relogin_when_member_but_not_active(self):
        env = self._env(files={"/etc/group": self.ETC_DEBIAN})
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.NEEDS_RELOGIN)
        self.assertEqual(r.commands, [])
        self.assertTrue(r.needs_action)

    def test_active_group_but_denied_is_unknown(self):
        env = self._env(files={"/etc/group": self.ETC_DEBIAN},
                        getgroups=lambda: [1000, 20])
        self.assertEqual(self.sp.check(env=env).state, self.sp.UNKNOWN)

    def test_root_owned_device_is_unknown(self):
        env = self._env(files={"/etc/group": "dialout:x:20:\n"}, dev_gid=0)
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.UNKNOWN)
        self.assertNotIn("root", r.group)

    def test_no_device_falls_back(self):
        env = self._env(files={"/etc/group": "uucp:x:14:\n"}, devices=[])
        r = self.sp.check(env=env)
        self.assertEqual(r.state, self.sp.UNKNOWN)
        self.assertIsNone(r.device)
        self.assertEqual(r.group, "uucp")
        env = self._env(files={"/etc/group": self.ETC_DEBIAN}, devices=[])
        self.assertEqual(self.sp.check(env=env).group, "dialout")
        self.assertFalse(self.sp.check(env=env).needs_action)

    def test_candidate_ports_are_checked(self):
        env = self._env(files={"/etc/group": "dialout:x:20:\n"}, devices=[],
                        exist=["/dev/ttyS5"])
        r = self.sp.check(["/dev/ttyS5"], env=env)
        self.assertEqual(r.device, "/dev/ttyS5")
        self.assertEqual(r.state, self.sp.NEEDS_GROUP)

    def test_non_linux_is_noop(self):
        for plat in ("darwin", "win32"):
            r = self.sp.check(env=self._env(platform=plat))
            self.assertEqual(r.state, self.sp.OK)
            self.assertEqual(r.commands, [])
            self.assertFalse(r.needs_action)

    def test_flatpak_detected_by_env_and_file(self):
        files = {"/etc/group": "dialout:x:20:\n"}
        r = self.sp.check(env=self._env(files=files,
                                        environ={"FLATPAK_ID": "x.y"}))
        self.assertTrue(r.flatpak)
        r = self.sp.check(env=self._env(files=files, exist=["/.flatpak-info"]))
        self.assertTrue(r.flatpak)
        r = self.sp.check(env=self._env(files=files))
        self.assertFalse(r.flatpak)

    def test_flatpak_wording_keys_exist_in_all_catalogs(self):
        base = os.path.dirname(os.path.abspath(__file__))
        keys = ("dialog.serialperm.flatpak_note", "log.dialout_terminal_note",
                "dialog.serialperm.body", "log.dialout_user")
        for lang in ("en", "ar", "de", "es", "fr", "it", "ru", "zh-CN"):
            with open(os.path.join(base, "translations", lang + ".json"),
                      encoding="utf-8") as fh:
                cat = json.load(fh)
            for k in keys:
                self.assertIn(k, cat, (lang, k))
            self.assertIn("{group}", cat["log.dialout_user"])
            self.assertIn("{port}", cat["log.dialout_user"])
            self.assertNotIn("log.dialout_fix_cmd", cat)

    def test_internal_error_returns_unknown(self):
        def boom(p):
            raise RuntimeError("x")
        r = self.sp.check(env=self._env(exists=boom))
        self.assertEqual(r.state, self.sp.UNKNOWN)


class _FakeClock:
    """Deterministic clock: advances ``step`` seconds on every call."""

    def __init__(self, step=0.0):
        self.t = 0.0
        self.step = step

    def __call__(self):
        self.t += self.step
        return self.t


# Test-only clone_block fixture. No shipped radio uses clone_block: CHIRP's
# UV-17Pro family (BF-F8HP Pro, UV-25) does not use the UV-5R style
# 0x1E80/0x1EC0 "S" reads, so those entries ship with version_read "none".
# This keeps the generic clone_block code path covered.
_SYNTH_BLOCK_RADIO = {
    "id": "synthetic-block", "version_read": "clone_block",
    "version_read_verified": False,
    "clone": {
        "magic": "PROGRAMBF5RTECHU", "baud": 115200,
        "handshake": [{"send": "46", "reply_len": 16},
                      {"send": "4D", "reply_len": 15}],
        "block": {"read_cmd": "53", "reply_hdr": "58", "size": 64,
                  "dummy_addr": "0x1E80", "addr": "0x1EC0",
                  "offset": 48, "length": 14},
        "exit": "45",
    },
}


def _radio_entry(rid):
    if rid == "synthetic-block":
        return json.loads(json.dumps(_SYNTH_BLOCK_RADIO))
    with open(os.path.join(os.path.dirname(__file__), "radios.json")) as f:
        return next(r for r in json.load(f)["radios"] if r["id"] == rid)


class TestVersionReadCapabilities(unittest.TestCase):
    """radios.json capability fields for version detection."""

    def setUp(self):
        with open(os.path.join(os.path.dirname(__file__), "radios.json")) as f:
            self.radios = json.load(f)["radios"]

    def test_every_clone_method_ships_unverified(self):
        import radio_version as rv
        for r in self.radios:
            method = r.get("version_read", "none")
            self.assertIn(method, ("none",) + rv.METHODS, r["id"])
            if method != "none":
                self.assertIs(r.get("version_read_verified"), False,
                              f"{r['id']}: clone read must ship unverified")
                self.assertIsNotNone(rv.CloneSpec.from_radio(r), r["id"])

    def test_expected_radios_declare_methods(self):
        got = {r["id"]: r.get("version_read", "none") for r in self.radios}
        for rid in ("bf-f8hp-pro", "bf-f8hp-pro-nrfb", "uv-25-pro"):
            self.assertEqual(got[rid], "none")
            self.assertNotIn("clone", _radio_entry(rid))
        for rid in ("rt-470", "a36plus"):
            self.assertEqual(got[rid], "clone_ident")
        for rid in ("rt-490", "rt-950-pro", "generic"):
            self.assertEqual(got[rid], "none")

    def test_ambiguous_fingerprint_not_in_any_table(self):
        for rid in ("rt-470", "a36plus"):
            fps = _radio_entry(rid)["clone"]["fingerprints"]
            self.assertNotIn("0000004200 20F004".replace(" ", ""), fps)

    def test_malformed_clone_spec_is_rejected(self):
        import radio_version as rv
        r = dict(_radio_entry("rt-470"))
        r["clone"] = {"magic": "X", "baud": 0}
        self.assertIsNone(rv.CloneSpec.from_radio(r))
        self.assertIsNone(rv.CloneSpec.from_radio({"version_read": "none"}))

    def test_screen_hint_for_bf_f8hp_pro(self):
        import radio_version as rv
        self.assertEqual(rv.screen_hint_key(_radio_entry("bf-f8hp-pro")),
                         "version.hint.bf-f8hp-pro")
        self.assertEqual(rv.screen_hint_key(_radio_entry("rt-470")),
                         "version.hint.generic")


class TestReadInstalledVersion(unittest.TestCase):
    """radio_version.read_installed_version against FakeCloneRadio."""

    def setUp(self):
        import mock_bootloader as mb
        import radio_version as rv
        self.mb, self.rv = mb, rv
        self.nosleep = lambda s: None

    def _run(self, radio_id, fake, **kw):
        radio = dict(_radio_entry(radio_id))
        kw.setdefault("experimental", True)
        return self.rv.read_installed_version(
            radio, "/dev/fake", io=fake, sleep=self.nosleep, **kw)

    def test_clone_block_reads_version(self):
        fake = self.mb.FakeCloneRadio.uv17pro(version=b"V0.53")
        res = self._run("synthetic-block", fake)
        self.assertEqual(res.version, "0.53")
        self.assertEqual(res.source, "radio")
        self.assertEqual(res.confidence, "read")
        self.assertTrue(res.unconfirmed)
        fake.assert_clean()

    def test_clone_block_other_version(self):
        fake = self.mb.FakeCloneRadio.uv17pro(version=b"0.23")
        self.assertEqual(self._run("synthetic-block", fake).version, "0.23")
        fake.assert_clean()

    def test_baofeng_entries_never_touch_port(self):
        # CHIRP does not confirm a clone_block read for these: nothing is sent.
        for rid in ("bf-f8hp-pro", "bf-f8hp-pro-nrfb", "uv-25-pro"):
            fake = self.mb.FakeCloneRadio.uv17pro()
            self.assertIsNone(self._run(rid, fake), rid)
            self.assertEqual(fake.writes, [], rid)

    def test_clone_block_non_version_field_is_unknown(self):
        fake = self.mb.FakeCloneRadio.uv17pro(version=b"\xff\xfe garbage")
        self.assertIsNone(self._run("synthetic-block", fake))
        fake.assert_clean()
        fake = self.mb.FakeCloneRadio.uv17pro(version=b"")
        self.assertIsNone(self._run("synthetic-block", fake))
        fake.assert_clean()

    def test_clone_ident_known_fingerprints(self):
        cases = [("rt-470", b"PROGRAMJC81U", "000000 3A 00 20 E8 04", "1.25A"),
                 ("rt-470", b"PROGRAMJC81U", "000000 36 00 20 DC 04", "2.13A"),
                 ("a36plus", b"PROGRAMJC37U", "000000 FA 00 20 40 05", "1.4")]
        for rid, magic, fp, want in cases:
            fake = self.mb.FakeCloneRadio.jc8810(
                magic=magic, fingerprint=bytes.fromhex(fp.replace(" ", "")))
            res = self._run(rid, fake)
            self.assertEqual(res.version, want)
            self.assertEqual(res.confidence, "table")
            fake.assert_clean()

    def test_clone_ident_unknown_and_ambiguous_fingerprint(self):
        for fp in ("000000 42 00 20 F0 04", "01 02 03 04 05 06 07 08"):
            for rid, magic in (("rt-470", b"PROGRAMJC81U"),
                               ("a36plus", b"PROGRAMJC37U")):
                fake = self.mb.FakeCloneRadio.jc8810(
                    magic=magic, fingerprint=bytes.fromhex(fp.replace(" ", "")))
                self.assertIsNone(self._run(rid, fake), (rid, fp))
                fake.assert_clean()

    def test_wrong_magic_silence_and_partial_reply(self):
        # radio expects a different magic -> never ACKs
        fake = self.mb.FakeCloneRadio.jc8810(magic=b"PROGRAMXXXXX")
        fake.allowed = fake.allowed | {b"PROGRAMJC81U"}
        self.assertIsNone(self._run("rt-470", fake))
        fake.assert_clean()
        # fully silent radio
        fake = self.mb.FakeCloneRadio.jc8810(silent=True)
        self.assertIsNone(self._run("rt-470", fake))
        fake.assert_clean()
        # truncated replies
        fake = self.mb.FakeCloneRadio.uv17pro(truncate_reply=3)
        self.assertIsNone(self._run("synthetic-block", fake))
        fake.assert_clean()

    def test_attempts_capped_at_three(self):
        fake = self.mb.FakeCloneRadio.jc8810(silent=True)
        self.assertIsNone(self._run("rt-470", fake))
        magics = [w for w in fake.writes if w == b"PROGRAMJC81U"]
        self.assertEqual(len(magics), self.rv.MAX_ATTEMPTS)
        self.assertEqual(fake.writes[-1], b"E")

    def test_time_budget_cap_still_sends_exit(self):
        fake = self.mb.FakeCloneRadio.jc8810(silent=True)
        # every clock() call burns 1.2 s: budget (3 s) is gone after ~2 calls
        res = self._run("rt-470", fake, clock=_FakeClock(step=1.2))
        self.assertIsNone(res)
        magics = [w for w in fake.writes if w == b"PROGRAMJC81U"]
        self.assertLess(len(magics), self.rv.MAX_ATTEMPTS)
        fake.assert_clean()

    def test_unverified_method_never_touches_port_by_default(self):
        fake = self.mb.FakeCloneRadio.uv17pro()
        radio = dict(_radio_entry("synthetic-block"))
        self.assertIsNone(self.rv.read_installed_version(
            radio, "/dev/fake", io=fake, sleep=self.nosleep))
        self.assertEqual(fake.writes, [])
        # even if serial.Serial would be opened: no io injected, no open
        import types as _t
        opened = []
        fake_serial = _t.ModuleType("serial")
        fake_serial.Serial = lambda *a, **k: opened.append(a)
        fake_serial.SerialException = Exception
        old = sys.modules.get("serial")
        sys.modules["serial"] = fake_serial
        try:
            self.assertIsNone(self.rv.read_installed_version(radio, "/dev/x"))
        finally:
            if old is None:
                del sys.modules["serial"]
            else:
                sys.modules["serial"] = old
        self.assertEqual(opened, [])

    def test_verified_flag_enables_default_path(self):
        fake = self.mb.FakeCloneRadio.uv17pro(version=b"V0.44")
        radio = dict(_radio_entry("synthetic-block"), version_read_verified=True)
        res = self.rv.read_installed_version(
            radio, "/dev/fake", io=fake, sleep=self.nosleep)
        self.assertEqual(res.version, "0.44")
        self.assertFalse(res.unconfirmed)
        fake.assert_clean()

    def test_radio_without_method_returns_none_untouched(self):
        fake = self.mb.FakeCloneRadio.jc8810()
        for rid in ("rt-490", "rt-950-pro", "generic"):
            self.assertIsNone(self.rv.read_installed_version(
                dict(_radio_entry(rid)), "/dev/fake", io=fake,
                experimental=True, sleep=self.nosleep))
        self.assertEqual(fake.writes, [])

    def test_closes_port_it_opened_but_not_injected(self):
        fake = self.mb.FakeCloneRadio.jc8810()
        self._run("rt-470", fake)
        self.assertFalse(fake.closed)  # injected io is the caller's

    def test_exception_mid_read_still_sends_exit(self):
        fake = self.mb.FakeCloneRadio.uv17pro()
        real_read = fake.read
        calls = {"n": 0}

        def boom(n=1):
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError("cable pulled")
            return real_read(n)
        fake.read = boom
        self.assertIsNone(self._run("synthetic-block", fake))
        fake.assert_clean()

    def test_permission_error_propagates_after_exit(self):
        fake = self.mb.FakeCloneRadio.jc8810()

        def deny(n=1):
            raise PermissionError("denied")
        fake.read = deny
        with self.assertRaises(PermissionError):
            self._run("rt-470", fake)
        self.assertEqual(fake.writes[-1], b"E")


class TestReadOnlyAllowList(unittest.TestCase):
    """Only allow-listed bytes may ever reach the port."""

    def setUp(self):
        import mock_bootloader as mb
        import radio_version as rv
        self.mb, self.rv = mb, rv

    def _guard(self, rid):
        spec = self.rv.CloneSpec.from_radio(_radio_entry(rid))
        fake = self.mb.FakeCloneRadio.uv17pro()
        return spec, fake, self.rv.GuardedPort(fake, spec.allowed_writes())

    def test_exact_allow_list_uv17pro(self):
        spec = self.rv.CloneSpec.from_radio(_radio_entry("synthetic-block"))
        self.assertEqual(spec.allowed_writes(), frozenset({
            b"PROGRAMBF5RTECHU", b"\x46", b"\x4d", b"E", b"\x06",
            b"S\x1e\xc0\x40", b"S\x1e\x80\x40"}))

    def test_exact_allow_list_jc8810(self):
        for rid, magic in (("rt-470", b"PROGRAMJC81U"),
                           ("a36plus", b"PROGRAMJC37U")):
            spec = self.rv.CloneSpec.from_radio(_radio_entry(rid))
            self.assertEqual(spec.allowed_writes(),
                             frozenset({magic, b"\x46", b"E"}))

    def test_write_commands_raise_before_reaching_port(self):
        _, fake, guard = self._guard("synthetic-block")
        bad = [b"W\x1e\xc0\x40" + bytes(64),      # write-block frame
               b"S\x00\x00\x40",                  # read of an unlisted address
               b"S\x1e\xc0\x41",                  # right address, wrong size
               b"\xaa\x01\x00\x00\x00\x00\x00\xef",  # KDH bootloader frame
               b"PROGRAMBF5RTECHU\x00", b"", b"EE", b"R", b"\x57"]
        for data in bad:
            with self.assertRaises(self.rv.ReadOnlyViolation, msg=data):
                guard.write(data)
        self.assertEqual(fake.writes, [])
        self.assertEqual(fake.violations, [])

    def test_bootloader_bytes_not_allowed_for_any_family(self):
        import flash_firmware as fwm
        frames = [fwm.build_packet(fwm.CMD_HANDSHAKE, 0, b"BOOTLOADER"),
                  fwm.build_packet(fwm.CMD_INTO_BOOT, 0)]
        for rid in ("synthetic-block", "rt-470", "a36plus"):
            allowed = self.rv.CloneSpec.from_radio(_radio_entry(rid)).allowed_writes()
            for fr in frames:
                self.assertNotIn(fr, allowed)

    def test_violation_mid_query_still_sends_exit(self):
        # Simulate a regression: a query that tries a forbidden write.
        spec = self.rv.CloneSpec.from_radio(_radio_entry("rt-470"))
        orig = self.rv._Query.handshake
        fake = self.mb.FakeCloneRadio.jc8810()

        def bad_handshake(self_q):
            self_q.port.write(b"W\x00\x00\x40")
        self.rv._Query.handshake = bad_handshake
        try:
            with self.assertRaises(self.rv.ReadOnlyViolation):
                self.rv.read_installed_version(
                    dict(_radio_entry("rt-470")), "/dev/fake", io=fake,
                    experimental=True, sleep=lambda s: None)
        finally:
            self.rv._Query.handshake = orig
        self.assertEqual(fake.violations, [])   # never reached the fake
        self.assertEqual(fake.writes[-1], b"E")
        self.assertIsNotNone(spec)

    def test_fake_itself_flags_missing_exit(self):
        fake = self.mb.FakeCloneRadio.jc8810()
        fake.write(b"PROGRAMJC81U")
        with self.assertRaises(AssertionError):
            fake.assert_clean()
        fake.write(b"E")
        fake.assert_clean()

    def test_fake_rejects_unlisted_bytes(self):
        fake = self.mb.FakeCloneRadio.jc8810()
        with self.assertRaises(AssertionError):
            fake.write(b"W")
        self.assertEqual(fake.violations, [b"W"])


class TestCleanUserVersion(unittest.TestCase):
    """User-typed installed versions are validated before use."""

    def test_valid_and_invalid(self):
        import radio_version as rv
        self.assertEqual(rv.clean_user_version("  0.53 "), "0.53")
        self.assertEqual(rv.clean_user_version("V2.13A"), "V2.13A")
        for bad in ("", "   ", "abc", "0.53{x}", "{0}", "1", "1.2.3.4",
                    None, 53, "0." + "1" * 40):
            self.assertIsNone(rv.clean_user_version(bad), bad)


class TestVersionPolicy(unittest.TestCase):
    """Comparison policy table (radio_version.decide)."""

    def setUp(self):
        import radio_version as rv
        self.rv = rv

    def test_policy_table(self):
        rv = self.rv
        table = [
            ("0.53", "0.44", rv.PROCEED),
            ("0.53", "0.53", rv.SAME),
            ("V0.53", "0.53", rv.SAME),
            ("0.44", "0.53", rv.OLDER),
            ("2.13C", "2.13A", rv.PROCEED),
            ("1.25a", "1.0.7", rv.INCOMPARABLE),
            ("1.0.7", "1.25a", rv.INCOMPARABLE),
            ("0.53", None, rv.UNKNOWN),
            ("0.53", "", rv.UNKNOWN),
            (None, "0.53", rv.UNKNOWN),
            ("0.53", "garbage", rv.INCOMPARABLE),
            ("garbage", "0.53", rv.INCOMPARABLE),
        ]
        for selected, installed, want in table:
            self.assertEqual(rv.decide(selected, installed), want,
                             (selected, installed))

    def test_accepts_installed_version_objects(self):
        rv = self.rv
        inst = rv.InstalledVersion("0.53", rv.SOURCE_USER, rv.CONF_ENTERED)
        self.assertEqual(rv.decide("0.53", inst), rv.SAME)
        self.assertEqual(rv.decide("0.44", inst), rv.OLDER)
        self.assertEqual(rv.decide("0.54", inst), rv.PROCEED)


class TestInstalledVersionState(unittest.TestCase):
    """User-entered version persistence and source priority."""

    def setUp(self):
        import firmware_manifest as fm_mod
        self.fm = fm_mod
        self._orig = (fm_mod.STATE_FILE, fm_mod.STATE_DIR)
        self._tmpdir = tempfile.mkdtemp()
        fm_mod.STATE_FILE = os.path.join(self._tmpdir, "state.json")
        fm_mod.STATE_DIR = self._tmpdir

    def tearDown(self):
        import shutil
        self.fm.STATE_FILE, self.fm.STATE_DIR = self._orig
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_user_version_roundtrip_per_radio(self):
        fm = self.fm
        self.assertIsNone(fm.get_user_version("rt-470"))
        fm.set_user_version("rt-470", " 2.11A ")
        fm.set_user_version("bf-f8hp-pro", "0.44")
        self.assertEqual(fm.get_user_version("rt-470"), "2.11A")
        self.assertEqual(fm.get_user_version("bf-f8hp-pro"), "0.44")
        fm.set_user_version("rt-470", "")
        self.assertIsNone(fm.get_user_version("rt-470"))
        self.assertEqual(fm.get_user_version("bf-f8hp-pro"), "0.44")

    def test_malformed_state_is_ignored(self):
        fm = self.fm
        fm._save_state({"installed_versions": ["nope"]})
        self.assertIsNone(fm.get_user_version("x"))
        fm.set_user_version("x", "1.0")
        self.assertEqual(fm.get_user_version("x"), "1.0")

    def test_successful_flash_replaces_user_version(self):
        fm = self.fm
        fm.set_user_version("bf-f8hp-pro", "0.44")
        fm.record_flash("bf-f8hp-pro", "0.53", "ab" * 32)
        self.assertIsNone(fm.get_user_version("bf-f8hp-pro"))
        self.assertEqual(fm.get_last_flashed("bf-f8hp-pro")["version"], "0.53")

    def test_resolve_priority(self):
        rv, fm = __import__("radio_version"), self.fm
        self.assertIsNone(rv.resolve_installed("bf-f8hp-pro"))
        fm.record_flash("bf-f8hp-pro", "0.44", "ab" * 32)
        got = rv.resolve_installed("bf-f8hp-pro")
        self.assertEqual((got.version, got.source), ("0.44", "last_flashed"))
        fm.set_user_version("bf-f8hp-pro", "0.50")
        got = rv.resolve_installed("bf-f8hp-pro")
        self.assertEqual((got.version, got.source), ("0.50", "user"))
        read = rv.InstalledVersion("0.53", rv.SOURCE_RADIO, rv.CONF_READ)
        self.assertEqual(rv.resolve_installed("bf-f8hp-pro", read), read)


class TestOlderVersionsManifest(unittest.TestCase):
    """firmware_manifest older_versions parsing and old-accessor compat."""

    GOOD = {"version": "0.44",
            "url": "https://baofengtech.com/wp-content/uploads/2025/04/x.zip",
            "sha256": "ab" * 32, "notes": "n", "date": "2025-04"}

    def _manifest(self, older):
        return {"bf-f8hp-pro": {
            "firmware_version": "0.53",
            "firmware_url": "https://baofengtech.com/wp-content/uploads/2026/01/F8HPPRO-V53-Update-Bundle.zip",
            "firmware_sha256": "cd" * 32,
            "release_notes": "latest",
            "older_versions": older}}

    def test_valid_entries_parse_and_sort_newest_first(self):
        import firmware_manifest as fm_mod
        e33 = dict(self.GOOD, version="0.33")
        e52 = dict(self.GOOD, version="V0.52", sha256="AB" * 32, extra="x")
        got = fm_mod.get_older_versions(
            "bf-f8hp-pro", self._manifest([e33, self.GOOD, e52]))
        self.assertEqual([g["version"] for g in got], ["V0.52", "0.44", "0.33"])
        self.assertEqual(got[0]["sha256"], "ab" * 32)
        self.assertNotIn("extra", got[0])

    def test_malformed_entries_dropped_rest_load(self):
        import firmware_manifest as fm_mod
        bad = [
            {k: v for k, v in self.GOOD.items() if k != "sha256"},
            dict(self.GOOD, sha256="xyz"),
            dict(self.GOOD, url="http://baofengtech.com/a.zip"),
            dict(self.GOOD, url="https://evil.example.com/a.zip"),
            dict(self.GOOD, url="https://baofengtech.com/../a.zip"),
            dict(self.GOOD, version=""),
            "not a dict", None, 7,
        ]
        got = fm_mod.get_older_versions(
            "bf-f8hp-pro", self._manifest(bad + [self.GOOD]))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["version"], "0.44")

    def test_missing_or_bad_key_is_empty_list(self):
        import firmware_manifest as fm_mod
        m = self._manifest([])
        self.assertEqual(fm_mod.get_older_versions("bf-f8hp-pro", m), [])
        m["bf-f8hp-pro"]["older_versions"] = "nope"
        self.assertEqual(fm_mod.get_older_versions("bf-f8hp-pro", m), [])
        del m["bf-f8hp-pro"]["older_versions"]
        self.assertEqual(fm_mod.get_older_versions("bf-f8hp-pro", m), [])
        self.assertEqual(fm_mod.get_older_versions("nope", m), [])

    def test_old_accessor_ignores_older_versions(self):
        import firmware_manifest as fm_mod
        m = self._manifest([self.GOOD, {"junk": True}])
        info = fm_mod.get_radio_firmware_info("bf-f8hp-pro", m)
        self.assertEqual(info["firmware_version"], "0.53")
        self.assertEqual(info["firmware_sha256"], "cd" * 32)
        self.assertEqual(info["firmware_url"], m["bf-f8hp-pro"]["firmware_url"])

    def test_shipped_manifest_older_entries_are_valid(self):
        import firmware_manifest as fm_mod
        path = os.path.join(os.path.dirname(__file__), "firmware_manifest.json")
        with open(path) as f:
            radios = json.load(f)["radios"]
        for rid, info in radios.items():
            raw = info.get("older_versions", [])
            self.assertIsInstance(raw, list, rid)
            self.assertEqual(len(fm_mod.get_older_versions(rid, radios)),
                             len(raw), f"{rid}: malformed older_versions entry")


class TestVersionDetectionTranslations(unittest.TestCase):
    """Every version-detection key used by the GUI exists in all catalogs
    with the same placeholders as English."""

    LANGS = ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    PREFIXES = ("version.", "dialog.version_", "dialog.rollback", "dialog.read_version",
                "log.version_", "button.read_version", "button.rollback",
                "button.cancel", "button.continue", "button.flash_anyway",
                "button.install_older")

    def _cat(self, code):
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "translations", code + ".json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_keys_present_everywhere_with_matching_placeholders(self):
        import re
        en = self._cat("en")
        keys = [k for k in en if k.startswith(self.PREFIXES)]
        self.assertGreaterEqual(len(keys), 33)
        for code in self.LANGS[1:]:
            cat = self._cat(code)
            for k in keys:
                self.assertIn(k, cat, (code, k))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", en[k])),
                                 sorted(re.findall(r"\{\w+\}", cat[k])), (code, k))

    def test_code_references_resolve_in_english(self):
        import re
        base = os.path.dirname(os.path.abspath(__file__))
        en = self._cat("en")
        used = set()
        for name in ("gui_flash.py", "gui_dialogs.py", "gui_download.py",
                     "gui_columns.py"):
            with open(os.path.join(base, name), encoding="utf-8") as fh:
                used.update(re.findall(r't\("((?:version|dialog\.(?:version_|rollback|read_version)|log\.version_|button\.(?:read_version|rollback|cancel|continue|flash_anyway|install_older))[\w.\-]*)"\)', fh.read()))
        self.assertTrue(used)
        for k in used:
            self.assertIn(k, en, k)

    def test_hint_keys_exist_for_every_declared_screen_hint(self):
        en = self._cat("en")
        self.assertIn("version.hint.generic", en)
        with open(os.path.join(os.path.dirname(__file__), "radios.json")) as f:
            for r in json.load(f)["radios"]:
                if r.get("version_screen_hint"):
                    self.assertIn("version.hint." + r["version_screen_hint"], en)


class TestFirmwareFileMatch(unittest.TestCase):
    """Fix 1: a file meant for another radio/variant is caught before flashing."""

    def setUp(self):
        import gui_workflow as gw
        import firmware_download as dl
        self.gw = gw
        self.dl = dl

    def test_nrf_file_on_nrfb_radio_blocked(self):
        radio = self.dl.get_radio_by_id("bf-f8hp-pro-nrfb")
        self.assertEqual(self.gw.check_firmware_file(
            "/tmp/NRF_ONLY_V0.52.kdhx", radio), self.gw.FILE_WRONG_PATTERN)

    def test_btf_file_on_kdh_radio_blocked(self):
        radio = self.dl.get_radio_by_id("rt-470")
        self.assertEqual(self.gw.check_firmware_file(
            "/tmp/RT950_V2.0.BTF", radio), self.gw.FILE_WRONG_EXTENSION)

    def test_kdhx_file_on_btf_radio_blocked(self):
        radio = self.dl.get_radio_by_id("rt-950-pro")
        self.assertEqual(self.gw.check_firmware_file(
            "/tmp/x.kdhx", radio), self.gw.FILE_WRONG_EXTENSION)

    def test_matching_files_ok(self):
        self.assertIsNone(self.gw.check_firmware_file(
            "/tmp/NRFB_ONLY_V0.52.kdhx",
            self.dl.get_radio_by_id("bf-f8hp-pro-nrfb")))
        self.assertIsNone(self.gw.check_firmware_file(
            "/tmp/RT950_V2.0.btf", self.dl.get_radio_by_id("rt-950-pro")))

    def test_generic_radio_accepts_any_kdhx(self):
        self.assertIsNone(self.gw.check_firmware_file(
            "/home/u/my_build.kdhx", self.dl.get_radio_by_id("generic")))

    def test_radio_change_clears_file(self):
        try:
            import gui_download
            import i18n
        except ImportError:
            self.skipTest("gui_download not importable")
        i18n.load_bundled_en()
        state = {"radio": {"id": "bf-f8hp-pro"}}
        f = types.SimpleNamespace()
        f.value = ""
        f.file_path = types.SimpleNamespace(
            GetValue=lambda: f.value, SetValue=lambda v: setattr(f, "value", v))
        f.logs = []
        f.log_msg = f.logs.append
        f._get_selected_radio = lambda: state["radio"]
        ctrl = gui_download.DownloadController(f)
        ctrl._set_file_for_radio("/d/NRF_ONLY_V0.52.kdhx", "bf-f8hp-pro")
        ctrl.sync_file_to_radio()           # same radio: kept
        self.assertEqual(f.value, "/d/NRF_ONLY_V0.52.kdhx")
        state["radio"] = {"id": "bf-f8hp-pro-nrfb"}
        ctrl.sync_file_to_radio()           # variant changed: cleared
        self.assertEqual(f.value, "")
        self.assertTrue(any("NRF_ONLY_V0.52.kdhx" in m for m in f.logs))
        # A file browsed before any radio is adopted, not cleared.
        state["radio"] = None
        ctrl._set_file_for_radio("/d/mine.kdhx", None)
        state["radio"] = {"id": "generic"}
        ctrl.sync_file_to_radio()
        self.assertEqual(f.value, "/d/mine.kdhx")


class TestCloseDuringFlash(unittest.TestCase):
    """Fix 3: the window refuses to close while a flash is writing."""

    def test_veto_only_while_flashing_and_vetoable(self):
        from gui_workflow import should_veto_close as v
        self.assertTrue(v(True, "flashing", True))
        self.assertFalse(v(True, "flashing", False))   # forced close
        self.assertFalse(v(False, "flashing", True))
        self.assertFalse(v(True, "downloading", True))
        self.assertFalse(v(False, None, True))

    def test_frame_on_close_vetoes(self):
        try:
            import wx
            import gui_main
        except ImportError:
            self.skipTest("wx not available")
        shown = []
        saved = gui_main.wx.MessageBox
        gui_main.wx.MessageBox = lambda *a, **k: shown.append(a)
        try:
            ev = types.SimpleNamespace(
                vetoed=False, skipped=False, CanVeto=lambda: True)
            ev.Veto = lambda: setattr(ev, "vetoed", True)
            ev.Skip = lambda: setattr(ev, "skipped", True)
            fake = types.SimpleNamespace(_busy=True, _busy_state="flashing",
                                         _closing=False)
            gui_main.FlasherFrame._on_close(fake, ev)
            self.assertTrue(ev.vetoed)
            self.assertFalse(ev.skipped)
            self.assertFalse(fake._closing)
            self.assertEqual(len(shown), 1)
            fake._busy = False
            gui_main.FlasherFrame._on_close(fake, ev)
            self.assertTrue(ev.skipped)
            self.assertTrue(fake._closing)
        finally:
            gui_main.wx.MessageBox = saved


class TestUpdateVerification(unittest.TestCase):
    """Fix 4 (superseded in 26.12.5 by the signed manifest, see the verified
    updates tests below): asset names are stable, no restart under work, and
    the release publishes SHA256SUMS."""

    def setUp(self):
        import updater
        self.up = updater
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_asset_names_unchanged(self):
        self.assertEqual(self.up.ASSET_PATTERNS, {
            "linux_appimage": "FlintWave-Flash-x86_64.AppImage",
            "windows_exe": "FlintWave-Flash.exe",
            "windows_setup": "FlintWave-Flash-Setup.exe",
            "macos_dmg": "FlintWave-Flash.dmg"})

    def _controller(self, busy=False):
        import gui_download
        f = types.SimpleNamespace(_closing=False, _busy=busy)
        f.file_path = types.SimpleNamespace(GetValue=lambda: "")
        ctrl = gui_download.DownloadController(f)
        ctrl.calls = []
        ctrl.notify_update = lambda *a: ctrl.calls.append("notify")
        ctrl._show_restart_button = lambda: ctrl.calls.append("button")
        ctrl._show_update_progress = lambda *a: None
        ctrl._do_restart_real = ctrl._do_restart
        return gui_download, ctrl

    def _patch(self, mod, **kw):
        saved = {k: getattr(mod, k) for k in kw}
        for k, v in kw.items():
            setattr(mod, k, v)
        self.addCleanup(lambda: [setattr(mod, k, v) for k, v in saved.items()])

    def test_restart_deferred_while_busy(self):
        gd, ctrl = self._controller(busy=True)
        restarted = []
        self._patch(self.up, apply_staged_update=lambda: restarted.append(1),
                    restart_app=lambda: restarted.append(1))
        ctrl._do_restart()
        self.assertEqual(restarted, [])
        self.assertEqual(ctrl.calls, ["button"])

    def test_release_workflow_publishes_sha256sums(self):
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, ".github", "workflows",
                               "build-release.yml")) as f:
            wf = f.read()
        # SHA256SUMS is written once, by tools/make_update_manifest.py in
        # the update-manifest job, next to the manifest it is checked with.
        self.assertIn("tools/make_update_manifest.py", wf)
        self.assertEqual(wf.count("> SHA256SUMS"), 0)
        self.assertIn("ASSETS=(release-assets/*)", wf)
        for name in list(self.up.ASSET_PATTERNS.values()) + [
                "FlintWave-Flash-x86_64.flatpak"]:
            self.assertIn(name, wf)
        self.assertIn("build-flatpak", wf.split("update-manifest:")[1]
                      .split("steps:")[0])
        for line in wf.splitlines():
            if line.strip().startswith(("- uses:", "uses:")):
                self.assertRegex(line, r"@[0-9a-f]{40} # v", line)


class TestRadtelScrapeNoticeOnly(unittest.TestCase):
    """Fix 5: a scraped radtels.com URL is never used for a download."""

    def setUp(self):
        import firmware_manifest as fm
        self.fm = fm
        self.saved = (dict(fm._scraped_hints), dict(fm._scrape_failed_at),
                      fm._scrape_radtel_firmware)
        fm._scraped_hints.clear()
        fm._scrape_failed_at.clear()

    def tearDown(self):
        fm = self.fm
        fm._scraped_hints.clear()
        fm._scraped_hints.update(self.saved[0])
        fm._scrape_failed_at.clear()
        fm._scrape_failed_at.update(self.saved[1])
        fm._scrape_radtel_firmware = self.saved[2]

    def _manifest(self):
        return {"rt-470": {"firmware_version": "1.25",
                           "firmware_url": "https://cdn.shopify.com/pinned.rar",
                           "firmware_sha256": "a" * 64}}

    def test_newer_scrape_keeps_pinned_entry(self):
        calls = []
        self.fm._scrape_radtel_firmware = lambda rid: (calls.append(rid), {
            "firmware_version": "1.30", "firmware_url": "https://cdn.shopify.com/new.rar",
            "firmware_sha256": None})[1]
        info = self.fm.get_radio_firmware_info("rt-470", self._manifest())
        self.assertEqual(calls, [])          # GUI lookup never scrapes
        self.fm.refresh_scraped_hints(now=1000)
        info = self.fm.get_radio_firmware_info("rt-470", self._manifest())
        self.assertEqual(info["firmware_url"], "https://cdn.shopify.com/pinned.rar")
        self.assertEqual(info["firmware_sha256"], "a" * 64)
        self.assertEqual(self.fm.get_scraped_hint("rt-470", self._manifest()), "1.30")

    def test_older_scrape_gives_no_hint(self):
        self.fm._scrape_radtel_firmware = lambda rid: {"firmware_version": "1.20"}
        self.fm.refresh_scraped_hints(now=1000)
        self.assertIsNone(self.fm.get_scraped_hint("rt-470", self._manifest()))

    def test_failures_are_cached(self):
        calls = []
        self.fm._scrape_radtel_firmware = lambda rid: calls.append(rid)
        self.fm.refresh_scraped_hints(now=1000)
        n = len(calls)
        self.assertGreater(n, 0)
        self.fm.refresh_scraped_hints(now=1000 + 60)
        self.assertEqual(len(calls), n)      # within TTL: not retried
        self.fm.refresh_scraped_hints(now=1000 + self.fm.SCRAPE_FAILURE_TTL + 1)
        self.assertEqual(len(calls), 2 * n)

    def test_no_manifest_is_pure(self):
        saved = self.fm.fetch_manifest
        self.fm.fetch_manifest = lambda *a, **k: self.fail("network on lookup")
        try:
            self.assertIsNone(self.fm.get_radio_firmware_info("rt-470", None))
            self.assertEqual(self.fm.get_older_versions("rt-470", None), [])
        finally:
            self.fm.fetch_manifest = saved

    def test_gui_logs_hint_once(self):
        try:
            import gui_download
            import i18n
        except ImportError:
            self.skipTest("gui_download not importable")
        i18n.load_bundled_en()
        self.fm._scraped_hints["rt-470"] = {"firmware_version": "1.30"}
        f = types.SimpleNamespace(logs=[])
        f.log_msg = f.logs.append
        ctrl = gui_download.DownloadController(f)
        ctrl.manifest = self._manifest()
        ctrl._log_scraped_hint({"id": "rt-470"})
        ctrl._log_scraped_hint({"id": "rt-470"})
        self.assertEqual(len(f.logs), 1)
        self.assertIn("1.30", f.logs[0])
        self.assertIn("radtels.com", f.logs[0])


class TestSerialPortGuard(unittest.TestCase):
    """Fix 6: probe and flash/diag/dry-run/read-version never overlap."""

    def setUp(self):
        import gui_handset
        self.gh = gui_handset

    def test_guard_is_exclusive_and_non_blocking(self):
        g = self.gh.PortGuard()
        self.assertTrue(g.try_acquire("probe"))
        self.assertFalse(g.try_acquire("operation"))
        self.assertEqual(g.owner, "probe")
        g.release()
        self.assertTrue(g.try_acquire("operation"))
        g.release()
        g.release()                       # extra release is harmless
        self.assertFalse(g.busy())

    def _handset(self, busy=False):
        f = types.SimpleNamespace(_busy=busy, port_guard=self.gh.PortGuard())
        hc = self.gh.HandsetController(f)
        return f, hc

    def test_poll_signature_committed_only_when_refresh_ran(self):
        f, hc = self._handset(busy=True)
        hc.poll_refresh(("/dev/ttyUSB0",))      # refresh skipped (busy)
        self.assertIsNone(hc._poll_signature)
        ran = []
        hc.refresh_ports = lambda probe=False, preserve=False: (ran.append(1), True)[1]
        hc.poll_refresh(("/dev/ttyUSB0",))
        self.assertEqual(hc._poll_signature, ("/dev/ttyUSB0",))

    def test_probe_skipped_while_operation_holds_ports(self):
        f, hc = self._handset()
        started = []
        saved_enum = self.gh.enumerate_serial_ports
        saved_wx, saved_thread = self.gh.wx, self.gh.threading.Thread
        self.gh.enumerate_serial_ports = lambda: [{
            "device": "/dev/ttyUSB0", "cable": "PC03", "status": "status.unknown",
            "progress": "", "is_pc03": False}]
        self.gh.wx = types.SimpleNamespace(CallAfter=lambda *a, **k: None)
        self.gh.threading.Thread = lambda target, daemon: types.SimpleNamespace(
            start=lambda: started.append(target))
        lst = types.SimpleNamespace(
            GetItemCount=lambda: 0, DeleteAllItems=lambda: None,
            InsertItem=lambda i, s: 0, SetItem=lambda *a: None)
        f.handset_list = lst
        f._handset_checkboxes_supported = True
        f.handset_summary = types.SimpleNamespace(SetLabel=lambda s: None)
        f.refresh_btn = types.SimpleNamespace(Disable=lambda: None)
        f._check_serial_permissions = lambda devs: None
        try:
            self.assertTrue(f.port_guard.try_acquire("operation"))
            self.assertTrue(hc.refresh_ports(probe=True))
            self.assertEqual(started, [])          # probe skipped
            self.assertFalse(hc._probing)
            f.port_guard.release()
            hc.refresh_ports(probe=True)
            self.assertEqual(len(started), 1)      # probe ran, holds the guard
            self.assertEqual(f.port_guard.owner, "probe")
        finally:
            self.gh.enumerate_serial_ports = saved_enum
            self.gh.wx, self.gh.threading.Thread = saved_wx, saved_thread
            f.port_guard.release()

    def test_operation_refused_while_probing(self):
        try:
            import gui_flash
            import i18n
        except ImportError:
            self.skipTest("gui_flash not importable (needs wx)")
        i18n.load_bundled_en()
        shown = []
        saved = gui_flash.wx
        gui_flash.wx = types.SimpleNamespace(
            MessageBox=lambda *a: shown.append(a), OK=1, ICON_INFORMATION=2)
        try:
            f = types.SimpleNamespace(port_guard=self.gh.PortGuard())
            ctrl = gui_flash.FlashController(f)
            f.port_guard.try_acquire("probe")
            self.assertFalse(ctrl.acquire_ports())
            self.assertEqual(len(shown), 1)
            f.port_guard.release()
            self.assertTrue(ctrl.acquire_ports())
            self.assertEqual(f.port_guard.owner, "operation")
            ctrl.release_ports()
            self.assertFalse(f.port_guard.busy())
        finally:
            gui_flash.wx = saved


class TestFlashReviewFixes(unittest.TestCase):
    """Review of flash-safety-fixes: guard not leaked, variant not guessed."""

    def setUp(self):
        try:
            import gui_flash
        except ImportError:
            self.skipTest("gui_flash not importable (needs wx)")
        import gui_handset
        self.gf, self.gh = gui_flash, gui_handset

    def test_unresolved_variant_detected(self):
        f = types.SimpleNamespace(_selected_row=lambda: {"kind": "group"})
        self.assertTrue(self.gf.unresolved_variant(f))
        f._selected_row = lambda: {"kind": "radio"}
        self.assertFalse(self.gf.unresolved_variant(f))
        f._selected_row = lambda: None
        self.assertFalse(self.gf.unresolved_variant(f))
        self.assertFalse(self.gf.unresolved_variant(types.SimpleNamespace()))

    def test_job_failure_does_not_leave_ports_guarded(self):
        f = types.SimpleNamespace(
            _busy=False, port_guard=self.gh.PortGuard(),
            file_path=types.SimpleNamespace(GetValue=lambda: "/tmp/x.kdhx"),
            log=types.SimpleNamespace(Clear=lambda: None),
            progress=types.SimpleNamespace(SetValue=lambda v: None))
        ctrl = self.gf.FlashController(f)

        def boom(*a, **k):
            raise RuntimeError("selection vanished")
        ctrl.make_job = boom
        with self.assertRaises(RuntimeError):
            ctrl.on_dry_run(None)
        self.assertFalse(f.port_guard.busy())
        self.assertFalse(f._busy)


class TestSafetyTranslations(unittest.TestCase):
    """Every safety.* key the code uses exists in all eight catalogs with the
    same placeholders as English."""

    LANGS = ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]

    def _cat(self, code):
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "translations", code + ".json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_keys_everywhere_with_matching_placeholders(self):
        import re
        base = os.path.dirname(os.path.abspath(__file__))
        en = self._cat("en")
        used = set()
        for name in ("gui_flash.py", "gui_download.py", "gui_main.py",
                     "gui_workflow.py"):
            with open(os.path.join(base, name), encoding="utf-8") as fh:
                used.update(re.findall(r'"(safety\.[a-z_]+)"', fh.read()))
        self.assertGreaterEqual(len(used), 11)
        for code in self.LANGS:
            cat = self._cat(code)
            for k in used:
                self.assertIn(k, cat, (code, k))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", en[k])),
                                 sorted(re.findall(r"\{\w+\}", cat[k])), (code, k))


# ---------------------------------------------------------------------------
# Verified updates (openspec/changes/verified-updates)
# ---------------------------------------------------------------------------

def _have_cryptography():
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


class _UpdKeys:
    """Throwaway minisign-format Ed25519 keys, made fresh for each test run."""

    @staticmethod
    def make():
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey)
        from cryptography.hazmat.primitives import serialization
        sk = Ed25519PrivateKey.generate()
        pk = sk.public_key().public_bytes(serialization.Encoding.Raw,
                                          serialization.PublicFormat.Raw)
        key_id = os.urandom(8)
        pub = base64.b64encode(b"Ed" + key_id + pk).decode()
        return sk, key_id, pub

    @staticmethod
    def sign(sk, key_id, data, comment="test manifest", alg=b"ED"):
        import base64
        import hashlib
        msg = hashlib.blake2b(data, digest_size=64).digest() if alg == b"ED" else data
        sig = sk.sign(msg)
        glob = sk.sign(sig + comment.encode())
        return ("untrusted comment: signature from a throwaway test key\n"
                + base64.b64encode(alg + key_id + sig).decode() + "\n"
                + "trusted comment: " + comment + "\n"
                + base64.b64encode(glob).decode() + "\n").encode()


def _upd_manifest(tag="v26.12.9", commit="a" * 40, assets=None, **over):
    m = {"schema": 1, "app": "flintwave-kdh-flasher", "tag": tag,
         "version": tag[1:], "commit": commit,
         "assets": assets or {"FlintWave-Flash-x86_64.AppImage":
                              {"size": 5, "sha256": "0" * 64}}}
    m.update(over)
    return json.dumps(m).encode()


class TestUpdaterVersions(unittest.TestCase):
    def setUp(self):
        import updater
        self.u = updater

    def test_parse(self):
        p = self.u.parse_version
        self.assertEqual(p("26.12.3"), (26, 12, 3))
        self.assertEqual(p("v26.12.3"), (26, 12, 3))
        self.assertEqual(p("v26.12.3", tag=True), (26, 12, 3))
        self.assertIsNone(p("26.12.3", tag=True))       # tags need the v
        for bad in ("v26.12.3-rc1", "v26.13.0", "v26.00.1", "26.12", "",
                    None, "v26.12.3 ", "latest", "v2026.12.3"):
            self.assertIsNone(p(bad, tag=True), bad)

    def test_numeric_ordering(self):
        p = self.u.parse_version
        self.assertGreater(p("26.12.10"), p("26.12.9"))
        self.assertGreater(p("27.01.0"), p("26.12.99"))
        self.assertGreater(p("26.12.3"), p("26.07.15"))

    def test_downgrade_and_same_version_refused(self):
        ok = self.u.is_acceptable
        p = self.u.parse_version
        self.assertTrue(ok(p("26.12.4"), p("26.12.3"), None))
        self.assertFalse(ok(p("26.12.3"), p("26.12.3"), None))
        self.assertFalse(ok(p("26.12.2"), p("26.12.3"), None))
        # Older than the highest version seen before: refused.
        self.assertFalse(ok(p("26.12.4"), p("26.12.3"), p("26.12.5")))
        # Equal to the highest seen (verified, not yet installed): retried.
        self.assertTrue(ok(p("26.12.5"), p("26.12.3"), p("26.12.5")))


class _UpdaterHarness(unittest.TestCase):
    """Patches the updater's state, network and environment hooks."""

    RUNNING = "26.12.3"

    def setUp(self):
        import updater
        self.u = updater
        self.state = {}
        self.calls = []
        self._saved = {}
        self._patch("_load_state", lambda: json.loads(json.dumps(self.state)))
        self._patch("_save_state", self._save)
        self._patch("get_local_version", lambda: self.RUNNING)
        self._patch("get_latest_release_full", self._release)
        self._patch("_fetch_bytes", self._fetch)
        self._patch("install_mode", lambda: "binary")
        self._patch("_staged", None)
        self.files = {}
        self.release = None

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(self.u, name, value)

    def _patch(self, name, value):
        if name not in self._saved:
            self._saved[name] = getattr(self.u, name)
        setattr(self.u, name, value)

    def _save(self, st):
        self.state = json.loads(json.dumps(st))

    def _release(self):
        self.calls.append("api")
        return self.release

    def _fetch(self, url, max_bytes, **kw):
        self.calls.append(url)
        data = self.files[url]
        if len(data) > max_bytes:
            raise self.u.UpdateVerifyError("too large")
        return data

    def make_release(self, tag="v26.12.9", manifest=None, signature=None,
                     extra_assets=()):
        base = self.u.DOWNLOAD_URL_PREFIX + tag + "/"
        assets = [{"name": n, "browser_download_url": base + n, "size": s}
                  for n, s in extra_assets]
        if manifest is not None:
            assets.append({"name": self.u.MANIFEST_NAME,
                           "browser_download_url": base + self.u.MANIFEST_NAME,
                           "size": len(manifest)})
            self.files[base + self.u.MANIFEST_NAME] = manifest
        if signature is not None:
            assets.append({"name": self.u.SIGNATURE_NAME,
                           "browser_download_url": base + self.u.SIGNATURE_NAME,
                           "size": len(signature)})
            self.files[base + self.u.SIGNATURE_NAME] = signature
        self.release = {"tag_name": tag, "draft": False, "prerelease": False,
                        "assets": assets}
        return self.release


class TestUpdaterThrottleAndSwitch(_UpdaterHarness):
    def test_check_due(self):
        due = self.u.check_due
        day = self.u.CHECK_INTERVAL_SECONDS
        s = {"auto_update": True, "last_check": 1000.0}
        self.assertFalse(due(s, 1000.0 + day - 1))
        self.assertTrue(due(s, 1000.0 + day))
        self.assertTrue(due(s, 1000.0 + 1, manual=True))
        self.assertTrue(due({"auto_update": True, "last_check": 0}, 5))
        # Clock moved backwards by a lot: check instead of stalling.
        self.assertTrue(due(s, 10.0))
        self.assertTrue(due(dict(s, pending="26.12.9"), 1001.0))

    def test_second_automatic_check_within_a_day_is_skipped(self):
        self.make_release(tag="v26.12.3")
        r1 = self.u.check_and_prepare(now=10_000.0)
        self.assertEqual(r1.status, "current")
        self.assertEqual(self.calls, ["api"])
        r2 = self.u.check_and_prepare(now=10_000.0 + 3600)
        self.assertEqual(r2.status, "throttled")
        self.assertEqual(self.calls, ["api"])   # no network at all
        r3 = self.u.check_and_prepare(manual=True, now=10_000.0 + 3601)
        self.assertEqual(r3.status, "current")
        self.assertEqual(self.calls, ["api", "api"])

    def test_off_switch(self):
        self.make_release(tag="v26.12.3")
        self.assertTrue(self.u.auto_update_enabled())
        self.u.set_auto_update(False)
        self.assertFalse(self.u.auto_update_enabled())
        self.assertFalse(self.state["updater"]["auto_update"])
        r = self.u.check_and_prepare(now=1e9)
        self.assertEqual(r.status, "disabled")
        self.assertEqual(self.calls, [])        # off means no request
        # Check Now still works with automatic updates off.
        self.assertEqual(self.u.check_and_prepare(manual=True, now=1e9).status,
                         "current")
        self.u.set_auto_update(True)
        self.assertTrue(self.u.auto_update_enabled())

    def test_corrupt_settings_fall_back_to_defaults(self):
        self.state = {"updater": {"auto_update": "no", "last_check": "x",
                                  "highest_seen": "bogus"}}
        s = self.u.get_settings()
        self.assertTrue(s["auto_update"])
        self.assertEqual(s["last_check"], 0.0)
        self.assertIsNone(s["highest_seen"])

    def test_drafts_prereleases_and_odd_tags_ignored(self):
        for rel in ({"tag_name": "v26.12.9", "prerelease": True},
                    {"tag_name": "v26.12.9", "draft": True},
                    {"tag_name": "v26.12.9-rc1"},
                    {"tag_name": "nightly"}):
            self.release = dict(rel, assets=[])
            r = self.u.check_and_prepare(manual=True, now=1e9)
            self.assertEqual(r.status, "current", rel)

    def test_downgrade_release_not_installed(self):
        self.make_release(tag="v26.12.2")
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual(r.status, "current")
        self.assertEqual(self.calls, ["api"])   # no manifest fetched

    def test_older_than_highest_seen_not_installed(self):
        self.state = {"updater": {"highest_seen": "26.12.8"}}
        self.make_release(tag="v26.12.5")
        self.assertEqual(self.u.check_and_prepare(manual=True, now=1e9).status,
                         "current")

    def test_record_seen_never_lowers(self):
        self.u.record_seen_version("26.12.5")
        self.u.record_seen_version("26.12.4")
        self.assertEqual(self.state["updater"]["highest_seen"], "26.12.5")

    def test_network_failure_is_an_error_not_a_link(self):
        self.release = None
        self.assertEqual(self.u.check_and_prepare(manual=True, now=1e9).status,
                         "error")


@unittest.skipUnless(_have_cryptography(), "cryptography not installed")
class TestUpdaterSignature(_UpdaterHarness):
    def setUp(self):
        super().setUp()
        self.sk, self.kid, self.pub = _UpdKeys.make()
        self.bk_sk, self.bk_kid, self.bk_pub = _UpdKeys.make()
        self._patch("UPDATE_PUBLIC_KEYS", (self.pub, self.bk_pub))
        self.staged = []
        self._patch("_prepare_binary",
                    lambda m, a, v, p: (self.staged.append(m),
                                        self.u.UpdateResult("ready", v,
                                                            kind="binary"))[1])

    def test_placeholder_keys_are_not_keys(self):
        self.assertEqual(self.u.load_trusted_keys(self._saved.get(
            "UPDATE_PUBLIC_KEYS", ("REPLACE_WITH_MAIN_PUBLIC_KEY",))), {})

    def test_shipped_placeholders_give_link(self):
        self._patch("UPDATE_PUBLIC_KEYS", ("REPLACE_WITH_MAIN_PUBLIC_KEY",
                                           "REPLACE_WITH_BACKUP_PUBLIC_KEY"))
        m = _upd_manifest()
        self.make_release(manifest=m, signature=_UpdKeys.sign(self.sk, self.kid, m))
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "no_keys"))

    def test_good_signature_main_and_backup_key(self):
        for sk, kid in ((self.sk, self.kid), (self.bk_sk, self.bk_kid)):
            m = _upd_manifest()
            self.make_release(manifest=m, signature=_UpdKeys.sign(sk, kid, m))
            r = self.u.check_and_prepare(manual=True, now=1e9)
            self.assertEqual(r.status, "ready")
            self.assertEqual(r.version, "26.12.9")
        self.assertEqual(self.state["updater"]["highest_seen"], "26.12.9")

    def test_no_manifest_release_gets_link(self):
        self.make_release(extra_assets=[("FlintWave-Flash-x86_64.AppImage", 5)])
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "no_manifest"))
        self.assertEqual(self.staged, [])
        # An unsigned release must not raise the high-water mark.
        self.assertNotIn("highest_seen", self.state.get("updater", {}))

    def test_bad_signature_rejected(self):
        m = _upd_manifest()
        sig = _UpdKeys.sign(self.sk, self.kid, m)
        tampered = m.replace(b"0" * 64, b"1" * 64)
        self.make_release(manifest=tampered, signature=sig)
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "verify"))
        self.assertEqual(self.staged, [])
        self.assertNotIn("highest_seen", self.state.get("updater", {}))

    def test_wrong_key_rejected(self):
        other_sk, other_kid, _ = _UpdKeys.make()
        m = _upd_manifest()
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u.verify_minisign(m, _UpdKeys.sign(other_sk, other_kid, m),
                                   self.u.load_trusted_keys())
        # Same key id as the trusted key, but a different secret key.
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u.verify_minisign(m, _UpdKeys.sign(other_sk, self.kid, m),
                                   self.u.load_trusted_keys())
        self.make_release(manifest=m, signature=_UpdKeys.sign(other_sk, other_kid, m))
        self.assertEqual(self.u.check_and_prepare(manual=True, now=1e9).reason,
                         "verify")

    def test_trusted_comment_is_signed(self):
        m = _upd_manifest()
        sig = _UpdKeys.sign(self.sk, self.kid, m, comment="original").decode()
        forged = sig.replace("trusted comment: original",
                             "trusted comment: changed")
        trusted = self.u.load_trusted_keys()
        self.assertEqual(self.u.verify_minisign(m, sig, trusted), "original")
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u.verify_minisign(m, forged, trusted)

    def test_legacy_and_malformed_signatures_rejected(self):
        m = _upd_manifest()
        trusted = self.u.load_trusted_keys()
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u.verify_minisign(m, _UpdKeys.sign(self.sk, self.kid, m, alg=b"Ed"),
                                   trusted)
        for junk in (b"", b"untrusted comment: x\n", b"\xff\xfe",
                     b"untrusted comment: x\nAAAA\ntrusted comment: y\nAAAA\n"):
            with self.assertRaises(self.u.UpdateVerifyError):
                self.u.verify_minisign(m, junk, trusted)

    def test_manifest_must_match_tag(self):
        for bad in (_upd_manifest(version="26.12.8"),
                    _upd_manifest(tag="v26.12.8"),
                    _upd_manifest(app="something-else"),
                    _upd_manifest(schema=2),
                    _upd_manifest(commit="abc"),
                    _upd_manifest(assets={"../x": {"size": 1, "sha256": "0" * 64}}),
                    _upd_manifest(assets={"a": {"size": 0, "sha256": "0" * 64}}),
                    _upd_manifest(assets={"a": {"size": True, "sha256": "0" * 64}}),
                    _upd_manifest(assets={"a": {"size": 10 ** 12, "sha256": "0" * 64}}),
                    _upd_manifest(assets={"a": {"size": 1, "sha256": "XYZ"}})):
            self.make_release(manifest=bad,
                              signature=_UpdKeys.sign(self.sk, self.kid, bad))
            r = self.u.check_and_prepare(manual=True, now=1e9)
            self.assertEqual((r.status, r.reason), ("link", "verify"), bad)
        self.assertEqual(self.staged, [])

    def test_oversized_manifest_refused(self):
        big = _upd_manifest() + b" " * (self.u.MAX_MANIFEST_BYTES + 1)
        self.make_release(manifest=big, signature=_UpdKeys.sign(self.sk, self.kid, big))
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "download"))

    def test_foreign_asset_urls_ignored(self):
        m = _upd_manifest()
        rel = self.make_release(manifest=m, signature=_UpdKeys.sign(self.sk, self.kid, m))
        for a in rel["assets"]:
            a["browser_download_url"] = a["browser_download_url"].replace(
                "github.com/FlintWave", "github.com/SomeoneElse")
        r = self.u.check_and_prepare(manual=True, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "no_manifest"))

    def test_flatpak_and_manual_installs_get_link(self):
        m = _upd_manifest()
        for mode, reason in (("flatpak", "flatpak"), (None, "manual")):
            self._patch("install_mode", lambda mode=mode: mode)
            self.make_release(manifest=m, signature=_UpdKeys.sign(self.sk, self.kid, m))
            r = self.u.check_and_prepare(manual=True, now=1e9)
            self.assertEqual((r.status, r.reason), ("link", reason))

    def test_real_minisign_interop(self):
        import shutil as _sh
        import subprocess as _sp
        exe = _sh.which("minisign")
        if not exe:
            if os.environ.get("FLINTWAVE_REQUIRE_MINISIGN") == "1":
                self.fail("FLINTWAVE_REQUIRE_MINISIGN=1 but minisign is not on PATH")
            self.skipTest("minisign not installed")
        help_text = _sp.run([exe, "-h"], capture_output=True, text=True)
        ed = ["-E"] if " -E" in (help_text.stdout + help_text.stderr) else []
        with tempfile.TemporaryDirectory() as d:
            pub, key = os.path.join(d, "k.pub"), os.path.join(d, "k.key")
            _sp.run([exe, "-G", *ed, "-W", "-p", pub, "-s", key], check=True,
                    stdin=_sp.DEVNULL, capture_output=True)
            data_path = os.path.join(d, "update-manifest.json")
            with open(data_path, "wb") as f:
                f.write(_upd_manifest())
            # Same flags as the release workflow's signing step.
            _sp.run([exe, "-S", "-s", key, "-m", data_path,
                     "-x", data_path + ".minisig", "-t", "interop"],
                    check=True, stdin=_sp.DEVNULL, capture_output=True)
            with open(pub) as f:
                pub_line = f.read().splitlines()[1]
            with open(data_path + ".minisig", "rb") as f:
                sig = f.read()
            with open(data_path, "rb") as f:
                data = f.read()
        trusted = self.u.load_trusted_keys((pub_line,))
        self.assertEqual(self.u.verify_minisign(data, sig, trusted), "interop")
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u.verify_minisign(data + b" ", sig, trusted)


class _FakeResp:
    def __init__(self, status=200, chunks=(), headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._chunks = list(chunks)
        self.closed = False

    def iter_content(self, n):
        return iter(self._chunks)

    def close(self):
        self.closed = True


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def get(self, url, **kw):
        self.requests.append((url, kw))
        return self.responses.pop(0)


class TestUpdaterDownloads(unittest.TestCase):
    def setUp(self):
        import updater
        self.u = updater
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil as _sh
        _sh.rmtree(self.dir, ignore_errors=True)

    def _sha(self, data):
        import hashlib
        return hashlib.sha256(data).hexdigest()

    def test_fixed_generic_request(self):
        s = _FakeSession([_FakeResp(chunks=[b"{}"])])
        self.assertEqual(self.u._fetch_bytes("https://api.github.com/x", 10,
                                             session=s), b"{}")
        url, kw = s.requests[0]
        self.assertEqual(kw["headers"], {"User-Agent": "flintwave-kdh-flasher-updater",
                                         "Accept": "application/octet-stream"})
        self.assertFalse(kw["allow_redirects"])
        self.assertNotIn("params", kw)
        self.assertNotIn("cookies", kw)

    def test_redirect_to_http_refused(self):
        s = _FakeSession([_FakeResp(302, headers={"Location": "http://evil.example/x"})])
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u._fetch_bytes("https://github.com/x", 10, session=s)
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u._fetch_bytes("http://github.com/x", 10, session=_FakeSession([]))

    def test_https_redirect_followed(self):
        s = _FakeSession([_FakeResp(302, headers={"Location": "https://objects.example/y"}),
                          _FakeResp(chunks=[b"ok"])])
        self.assertEqual(self.u._fetch_bytes("https://github.com/x", 10, session=s), b"ok")
        self.assertEqual(s.requests[1][0], "https://objects.example/y")

    def test_download_size_cap_and_hash(self):
        data = b"hello"
        dest = os.path.join(self.dir, "a")
        ok = _FakeSession([_FakeResp(chunks=[data])])
        self.u._download_verified("https://x/a", dest, 5, self._sha(data), session=ok)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), data)
        if os.name == "posix":
            self.assertEqual(os.stat(dest).st_mode & 0o777, 0o600)
        cases = [
            ([b"hello", b"!"], 5, self._sha(data)),   # more than the manifest says
            ([b"hell"], 5, self._sha(data)),          # less
            ([b"jello"], 5, self._sha(data)),         # wrong hash
        ]
        for i, (chunks, size, sha) in enumerate(cases):
            dest = os.path.join(self.dir, f"bad{i}")
            with self.assertRaises(self.u.UpdateVerifyError):
                self.u._download_verified("https://x/a", dest, size, sha,
                                          session=_FakeSession([_FakeResp(chunks=chunks)]))
            self.assertFalse(os.path.exists(dest), "partial file left behind")
        with self.assertRaises(self.u.UpdateVerifyError):
            self.u._download_verified("https://x/a", os.path.join(self.dir, "c"),
                                      self.u.MAX_ASSET_BYTES + 1, self._sha(data))

    def test_download_never_reuses_an_existing_path(self):
        dest = os.path.join(self.dir, "exists")
        with open(dest, "wb") as f:
            f.write(b"planted")
        with self.assertRaises(FileExistsError):
            self.u._download_verified("https://x/a", dest, 5, "0" * 64,
                                      session=_FakeSession([]))
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), b"planted")


class TestUpdaterBinaryInstall(unittest.TestCase):
    """Private temp dir, staging, swap, health check and rollback."""

    def setUp(self):
        import updater
        self.u = updater
        self.dir = tempfile.mkdtemp()
        self.target = os.path.join(self.dir, "FlintWave-Flash-x86_64.AppImage")
        with open(self.target, "wb") as f:
            f.write(b"old version")
        self._saved = {n: getattr(updater, n) for n in
                       ("install_target", "platform_asset_name",
                        "_download_verified", "_update_settings", "_staged",
                        "is_flatpak")}
        updater.install_target = lambda: self.target
        updater.platform_asset_name = lambda: "FlintWave-Flash-x86_64.AppImage"
        updater._update_settings = lambda **kw: None
        updater.is_flatpak = lambda: False

    def tearDown(self):
        import shutil as _sh
        for n, v in self._saved.items():
            setattr(self.u, n, v)
        _sh.rmtree(self.dir, ignore_errors=True)

    def _prepare(self, new=b"new version"):
        import hashlib
        seen = {}

        def fake_download(url, dest, size, sha, progress=None):
            d = os.path.dirname(dest)
            seen["dir"] = d
            seen["mode"] = os.stat(d).st_mode & 0o777
            self.assertTrue(os.path.basename(d).startswith("flintwave-update-"))
            self.assertNotEqual(d, tempfile.gettempdir())
            with open(dest, "wb") as f:
                f.write(new)

        self.u._download_verified = fake_download
        name = "FlintWave-Flash-x86_64.AppImage"
        sha = hashlib.sha256(new).hexdigest()
        manifest = {"assets": {name: {"size": len(new), "sha256": sha}}}
        assets = {name: {"url": "https://x/" + name, "size": len(new)}}
        return self.u._prepare_binary(manifest, assets, "26.12.9", None), seen

    def test_private_temp_dir_removed_and_file_staged(self):
        r, seen = self._prepare()
        self.assertEqual(r.status, "ready")
        if os.name == "posix":
            self.assertEqual(seen["mode"], 0o700)
        self.assertFalse(os.path.exists(seen["dir"]))
        with open(self.target + ".update", "rb") as f:
            self.assertEqual(f.read(), b"new version")

    def test_api_size_must_match_manifest(self):
        name = "FlintWave-Flash-x86_64.AppImage"
        manifest = {"assets": {name: {"size": 10, "sha256": "0" * 64}}}
        assets = {name: {"url": "https://x/" + name, "size": 11}}
        r = self.u._prepare_binary(manifest, assets, "26.12.9", None)
        self.assertEqual((r.status, r.reason), ("link", "verify"))

    class _Proc:
        def __init__(self, code):
            self.code = code

        def poll(self):
            return self.code

    def test_swap_starts_new_version_and_keeps_old(self):
        self._prepare()

        def launcher(args, env, close_fds):
            self.assertEqual(args[0], self.target)
            with open(env[self.u.HEALTH_ENV], "w"):
                pass
            return self._Proc(None)

        self.assertTrue(self.u.apply_staged_update(launcher=launcher,
                                                   sleep=lambda s: None))
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"new version")
        with open(self.target + ".old", "rb") as f:
            self.assertEqual(f.read(), b"old version")

    def test_rollback_when_new_version_exits_early(self):
        self._prepare()
        launched = []

        def launcher(args, env, close_fds):
            launched.append(args)
            return self._Proc(1)

        self.assertFalse(self.u.apply_staged_update(launcher=launcher,
                                                    sleep=lambda s: None))
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"old version")
        self.assertEqual(len(launched), 1)

    def test_tampered_staged_file_not_applied(self):
        self._prepare()
        with open(self.target + ".update", "wb") as f:
            f.write(b"evil version")
        self.assertFalse(self.u.apply_staged_update(launcher=lambda *a, **k: 1 / 0))
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"old version")
        self.assertFalse(os.path.exists(self.target + ".update"))

    def test_verified_staged_file_reused_after_restart_of_app(self):
        self._prepare()
        self.u._staged = None
        self.u._download_verified = lambda *a, **k: self.fail("downloaded again")
        import hashlib
        name = "FlintWave-Flash-x86_64.AppImage"
        new = b"new version"
        manifest = {"assets": {name: {"size": len(new),
                                      "sha256": hashlib.sha256(new).hexdigest()}}}
        assets = {name: {"url": "https://x/" + name, "size": len(new)}}
        r = self.u._prepare_binary(manifest, assets, "26.12.9", None)
        self.assertEqual(r.status, "ready")

    def test_note_started_writes_only_a_valid_health_file(self):
        hdir = tempfile.mkdtemp(prefix="flintwave-update-")
        good = os.path.join(hdir, "started")
        saved = (self.u.record_seen_version, self.u.get_settings)
        self.u.record_seen_version = lambda v: None
        self.u.get_settings = lambda: {"pending": None}
        try:
            for bad in ("relative/started", os.path.join(self.dir, "started"),
                        os.path.join(hdir, "other")):
                os.environ[self.u.HEALTH_ENV] = bad
                self.u.note_started(cleanup=False)
                self.assertFalse(os.path.exists(bad))
            os.environ[self.u.HEALTH_ENV] = good
            self.u.note_started(cleanup=False)
            self.assertTrue(os.path.exists(good))
            self.assertNotIn(self.u.HEALTH_ENV, os.environ)
        finally:
            os.environ.pop(self.u.HEALTH_ENV, None)
            self.u.record_seen_version, self.u.get_settings = saved
            import shutil as _sh
            _sh.rmtree(hdir, ignore_errors=True)


class TestUpdaterInstallTarget(unittest.TestCase):
    def setUp(self):
        import updater
        self.u = updater
        self.saved = (updater.is_flatpak, updater.is_frozen, sys.platform,
                      sys.executable, os.environ.get("APPIMAGE"),
                      os.environ.get("APPDIR"))

    def tearDown(self):
        (self.u.is_flatpak, self.u.is_frozen, sys.platform, sys.executable,
         appimage, appdir) = self.saved
        for key, value in (("APPIMAGE", appimage), ("APPDIR", appdir)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _appimage_env(self, d, name="FlintWave-Flash-x86_64.AppImage"):
        """A fake AppImage file plus a fake mount this process 'runs' from."""
        app = os.path.join(d, name)
        with open(app, "wb") as f:
            f.write(b"x")
        mount = os.path.join(d, ".mount_FlintW")
        os.makedirs(os.path.join(mount, "usr", "bin"), exist_ok=True)
        sys.executable = os.path.join(mount, "usr", "bin", "FlintWave-Flash")
        os.environ["APPIMAGE"] = app
        os.environ["APPDIR"] = mount
        return app, mount

    @unittest.skipUnless(os.name == "posix", "AppImage paths are POSIX")
    def test_only_writable_appimage_is_a_target(self):
        self.u.is_flatpak = lambda: False
        self.u.is_frozen = lambda: True
        sys.platform = "linux"
        os.environ.pop("APPIMAGE", None)
        os.environ.pop("APPDIR", None)
        self.assertIsNone(self.u.install_target())   # deb/rpm: no $APPIMAGE
        with tempfile.TemporaryDirectory() as d:
            app, _mount = self._appimage_env(d)
            self.assertEqual(self.u.install_target(), os.path.realpath(app))
            os.environ["APPIMAGE"] = os.path.join(d, "missing.AppImage")
            self.assertIsNone(self.u.install_target())
            os.environ["APPIMAGE"] = "relative.AppImage"
            self.assertIsNone(self.u.install_target())

    @unittest.skipUnless(os.name == "posix", "AppImage paths are POSIX")
    def test_inherited_appimage_of_another_app_is_not_a_target(self):
        """Reviewer probe: a deb/rpm copy started from another AppImage
        (terminal, launcher) inherits that AppImage's $APPIMAGE/$APPDIR."""
        self.u.is_flatpak = lambda: False
        self.u.is_frozen = lambda: True
        sys.platform = "linux"
        with tempfile.TemporaryDirectory() as d:
            _app, _mount = self._appimage_env(d, "SomeOtherEditor-x86_64.AppImage")
            sys.executable = "/usr/bin/FlintWave-Flash"     # not in the mount
            self.assertIsNone(self.u.install_target())
            sys.executable = os.path.join(_mount, "usr", "bin", "FlintWave-Flash")
            # Running from the mount, but the file is another app's.
            self.assertIsNone(self.u.install_target())
        with tempfile.TemporaryDirectory() as d:
            app, _mount = self._appimage_env(d)
            os.environ.pop("APPDIR")
            self.assertIsNone(self.u.install_target())      # no $APPDIR
            os.environ["APPDIR"] = "/"
            self.assertIsNone(self.u.install_target())      # "/" is no mount
            os.environ["APPDIR"] = _mount
            sys.executable = "/usr/bin/FlintWave-Flash"
            self.assertIsNone(self.u.install_target())      # deb copy

    def test_macos_never_self_installs(self):
        self.u.is_flatpak = lambda: False
        self.u.is_frozen = lambda: True
        sys.platform = "darwin"
        self.assertIsNone(self.u.install_target())


class TestUpdaterGit(unittest.TestCase):
    """Git installs move only to the signed tag's commit."""

    def _run(self, *args, cwd):
        import subprocess as _sp
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return _sp.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                       text=True, env=env).stdout.strip()

    def setUp(self):
        import shutil as _sh
        if not _sh.which("git"):
            self.skipTest("git not installed")
        import updater
        self.u = updater
        self.tmp = tempfile.mkdtemp()
        up = os.path.join(self.tmp, "upstream")
        os.makedirs(up)
        self._run("init", "-q", "-b", "master", cwd=up)
        for i in range(2):
            with open(os.path.join(up, "f.txt"), "w") as f:
                f.write(str(i))
            self._run("add", "f.txt", cwd=up)
            self._run("commit", "-q", "-m", f"c{i}", cwd=up)
        self.old = self._run("rev-parse", "HEAD", cwd=up)
        self.clone = os.path.join(self.tmp, "clone")
        self._run("clone", "-q", up, self.clone, cwd=self.tmp)
        with open(os.path.join(up, "f.txt"), "w") as f:
            f.write("release")
        self._run("commit", "-q", "-am", "release", cwd=up)
        self._run("tag", "v26.12.9", cwd=up)
        self.tag_commit = self._run("rev-parse", "HEAD", cwd=up)
        with open(os.path.join(up, "f.txt"), "w") as f:
            f.write("unreleased")
        self._run("commit", "-q", "-am", "unreleased", cwd=up)
        self.branch_head = self._run("rev-parse", "HEAD", cwd=up)
        self.saved = (updater.REPO_DIR, updater.EXPECTED_ORIGINS)
        updater.REPO_DIR = self.clone
        updater.EXPECTED_ORIGINS = {up}

    def tearDown(self):
        import shutil as _sh
        if hasattr(self, "saved"):
            self.u.REPO_DIR, self.u.EXPECTED_ORIGINS = self.saved
        _sh.rmtree(getattr(self, "tmp", ""), ignore_errors=True)

    def _head(self):
        return self._run("rev-parse", "HEAD", cwd=self.clone)

    def test_moves_to_signed_tag_commit_not_branch_head(self):
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.kind), ("ready", "git"))
        # The check only fetches; the checkout moves at restart.
        self.assertEqual(self._head(), self.old)
        self.assertTrue(self.u.apply_git_update())
        self.assertEqual(self._head(), self.tag_commit)
        self.assertNotEqual(self._head(), self.branch_head)
        self.assertEqual(self._run("symbolic-ref", "--short", "HEAD", cwd=self.clone),
                         "master")
        # The user's own tags are untouched.
        self.assertEqual(self._run("tag", "--list", cwd=self.clone), "")

    def test_tag_commit_must_match_manifest(self):
        r = self.u._prepare_git({"commit": self.branch_head}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.reason), ("link", "git_commit"))
        self.assertEqual(self._head(), self.old)

    def test_local_changes_left_alone(self):
        with open(os.path.join(self.clone, "f.txt"), "w") as f:
            f.write("my edit")
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.reason), ("link", "git_dirty"))
        self.assertEqual(self._head(), self.old)

    def test_other_branch_left_alone(self):
        self._run("checkout", "-q", "-b", "mywork", cwd=self.clone)
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.reason), ("link", "git_branch"))
        self._run("checkout", "-q", "--detach", cwd=self.clone)
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.reason), ("link", "git_branch"))

    def test_foreign_origin_left_alone(self):
        self.u.EXPECTED_ORIGINS = {"https://github.com/FlintWave/flintwave-kdh-flasher.git"}
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual((r.status, r.reason), ("link", "git_origin"))

    def test_edit_after_check_blocks_the_fast_forward(self):
        r = self.u._prepare_git({"commit": self.tag_commit}, "v26.12.9", "26.12.9")
        self.assertEqual(r.status, "ready")
        with open(os.path.join(self.clone, "f.txt"), "w") as f:
            f.write("edited after the check")
        self.assertFalse(self.u.apply_git_update())
        self.assertEqual(self._head(), self.old)

    def test_apply_without_prepare_does_nothing(self):
        self.u._staged_git = None
        self.assertFalse(self.u.apply_git_update())
        self.assertEqual(self._head(), self.old)


@unittest.skipUnless(_have_cryptography(), "cryptography not installed")
class TestUpdateReleaseTools(unittest.TestCase):
    """tools/make_update_manifest.py output verifies with the app's code."""

    def test_manifest_roundtrip_and_release_check(self):
        import importlib.util
        import updater
        base = os.path.dirname(os.path.abspath(__file__))

        def load(name):
            spec = importlib.util.spec_from_file_location(
                name, os.path.join(base, "tools", name + ".py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        make, check = load("make_update_manifest"), load("verify_update_release")
        sk, kid, pub = _UpdKeys.make()
        with tempfile.TemporaryDirectory() as d:
            files = []
            for name, body in (("FlintWave-Flash-x86_64.AppImage", b"appimage"),
                               ("FlintWave-Flash.exe", b"exe")):
                path = os.path.join(d, name)
                with open(path, "wb") as f:
                    f.write(body)
                files.append(path)
            make.main(["--tag", "v26.12.9", "--commit", "b" * 40, "--out", d] + files)
            with open(os.path.join(d, "SHA256SUMS")) as f:
                sums = f.read()
            self.assertIn("  FlintWave-Flash.exe\n", sums)
            with open(os.path.join(d, updater.MANIFEST_NAME), "rb") as f:
                data = f.read()
            parsed = updater.parse_manifest(data, "v26.12.9")
            self.assertEqual(parsed["assets"]["FlintWave-Flash.exe"]["size"], 3)
            with open(os.path.join(d, updater.SIGNATURE_NAME), "wb") as f:
                f.write(_UpdKeys.sign(sk, kid, data))
            check.verify_folder(d, "v26.12.9", keys=(pub,))
            with self.assertRaises(updater.UpdateVerifyError):
                check.verify_folder(d, "v26.12.9")      # placeholder keys
            with self.assertRaises(updater.UpdateVerifyError):
                check.verify_folder(d, "v26.12.8", keys=(pub,))
            with open(files[1], "ab") as f:
                f.write(b"!")
            with self.assertRaises(updater.UpdateVerifyError):
                check.verify_folder(d, "v26.12.9", keys=(pub,))
        with self.assertRaises(ValueError):
            make.build_manifest("v26.12.9-rc1", "b" * 40, files)


class TestUpdaterTranslations(unittest.TestCase):
    LANGS = ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    KEYS = ["dialog.about.auto_update", "dialog.about.check_now",
            "dialog.about.update_checking", "dialog.about.update_current",
            "dialog.about.update_ready", "dialog.about.update_link",
            "dialog.about.update_failed", "dialog.about.update_busy",
            "statusbar.update_checking", "statusbar.update_downloading",
            "statusbar.update_downloading_pct", "statusbar.restart_to_update",
            "statusbar.restart_tooltip", "statusbar.update_busy_warning"]

    def _cat(self, code):
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "translations", code + ".json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_keys_everywhere_with_placeholders_and_no_echo(self):
        import re
        en = self._cat("en")
        for code in self.LANGS[1:]:
            cat = self._cat(code)
            for k in self.KEYS:
                self.assertIn(k, cat, (code, k))
                self.assertNotEqual(cat[k], en[k], (code, k))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", en[k])),
                                 sorted(re.findall(r"\{\w+\}", cat[k])), (code, k))

    def test_code_references_resolve(self):
        import re
        en = self._cat("en")
        base = os.path.dirname(os.path.abspath(__file__))
        used = set()
        for name in ("gui_dialogs.py", "gui_download.py", "gui_statusbar.py",
                     "gui_main.py"):
            with open(os.path.join(base, name), encoding="utf-8") as fh:
                used.update(re.findall(
                    r't\("((?:dialog\.about\.(?:auto_update|check_now|update_)|statusbar\.(?:update|restart))[\w.]*)"\)',
                    fh.read()))
        self.assertTrue(used)
        for k in used:
            self.assertIn(k, en, k)


class TestDownloadControllerUpdates(unittest.TestCase):
    """check_update maps updater results to restart / button / link."""

    class _Wx:
        @staticmethod
        def CallAfter(func, *args, **kwargs):
            func(*args, **kwargs)

    def setUp(self):
        try:
            import gui_download
        except ImportError:
            self.skipTest("gui_download not importable")
        import updater
        self.gd, self.u = gui_download, updater
        self.saved = (gui_download.wx, updater.check_and_prepare,
                      updater.get_local_version)
        gui_download.wx = self._Wx
        updater.get_local_version = lambda: "26.12.3"

    def tearDown(self):
        (self.gd.wx, self.u.check_and_prepare,
         self.u.get_local_version) = self.saved

    def _run(self, result, manual=False, started=False):
        events = []
        frame = types.SimpleNamespace(_closing=False, _busy=False)
        dc = self.gd.DownloadController(frame)
        dc._user_has_started_work = lambda: started
        dc._do_restart = lambda: events.append("restart")
        dc._show_restart_button = lambda: events.append("button")
        dc.notify_update = lambda local, remote: events.append(("link", local, remote))
        dc._hide_update_progress = lambda: events.append("hide")
        seen = []
        self.u.check_and_prepare = lambda manual, progress: (seen.append(manual), result)[1]
        got = []
        dc.check_update(manual=manual, on_result=got.append)
        self.assertEqual(seen, [manual])
        self.assertEqual(got, [result])
        return events

    def test_ready_restarts_only_before_work_and_only_automatically(self):
        ready = self.u.UpdateResult("ready", "26.12.9", kind="binary")
        import time as _time
        saved_sleep = _time.sleep
        _time.sleep = lambda s: None
        try:
            self.assertEqual(self._run(ready), ["restart"])
            self.assertEqual(self._run(ready, started=True), ["button"])
        finally:
            _time.sleep = saved_sleep
        self.assertEqual(self._run(ready, manual=True), ["button"])

    def test_link_and_quiet_outcomes(self):
        link = self.u.UpdateResult("link", "26.12.9", reason="no_manifest")
        self.assertEqual(self._run(link, manual=True), [("link", "26.12.3", "26.12.9")])
        for status in ("current", "disabled", "throttled", "error", "busy"):
            self.assertEqual(self._run(self.u.UpdateResult(status), manual=True),
                             ["hide"], status)


class TestAboutUpdateStatusText(unittest.TestCase):
    def test_every_outcome_has_text(self):
        try:
            import gui_dialogs
            import i18n
        except ImportError:
            self.skipTest("gui_dialogs not importable in this environment")
        import updater
        i18n.load_bundled_en()
        for status in ("ready", "link", "current", "busy", "error", "throttled"):
            text = gui_dialogs.update_status_text(updater.UpdateResult(status, "26.12.9"))
            self.assertTrue(text and "{" not in text, status)
        self.assertIn("26.12.9", gui_dialogs.update_status_text(
            updater.UpdateResult("ready", "26.12.9")))


# ---------------------------------------------------------------------------
# Review round 1 (verified-updates): child environment, AppImage trust,
# failed releases, netrc, regexes, cleanup, deadlines, release tag gate,
# key script.
# ---------------------------------------------------------------------------

class TestUpdaterChildEnv(unittest.TestCase):
    def setUp(self):
        import updater
        self.u = updater
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved)

    def test_new_version_starts_as_a_fresh_pyinstaller_app(self):
        os.environ["_MEIPASS2"] = "/tmp/_MEI123"
        os.environ["_PYI_APPLICATION_HOME_DIR"] = "/tmp/_MEI123"
        os.environ["_PYI_PARENT_PROCESS_LEVEL"] = "1"
        os.environ["_PYI_ARCHIVE_FILE"] = "/x/FlintWave-Flash.exe"
        os.environ["LD_LIBRARY_PATH_ORIG"] = "/usr/local/lib"
        os.environ["LD_LIBRARY_PATH"] = "/tmp/_MEI123"
        os.environ["KEEP_ME"] = "yes"
        env = self.u._child_env("/tmp/flintwave-update-x/started")
        self.assertEqual(env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertFalse([k for k in env if k == "_MEIPASS2" or k.startswith("_PYI_")])
        self.assertEqual(env["LD_LIBRARY_PATH"], "/usr/local/lib")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
        self.assertEqual(env[self.u.HEALTH_ENV], "/tmp/flintwave-update-x/started")
        self.assertEqual(env["KEEP_ME"], "yes")
        # The parent's own environment is not changed.
        self.assertEqual(os.environ["_PYI_PARENT_PROCESS_LEVEL"], "1")

    def test_launcher_gets_the_reset_environment(self):
        import hashlib
        d = tempfile.mkdtemp()
        try:
            target = os.path.join(d, "FlintWave-Flash.exe")
            with open(target, "wb") as f:
                f.write(b"old")
            with open(target + ".update", "wb") as f:
                f.write(b"new")
            saved = (self.u._staged, self.u.is_flatpak, self.u._update_settings)
            self.u.is_flatpak = lambda: False
            self.u._update_settings = lambda **kw: None
            self.u._staged = {"target": target, "staged": target + ".update",
                              "sha256": hashlib.sha256(b"new").hexdigest(),
                              "version": "26.12.9"}
            os.environ["_PYI_PARENT_PROCESS_LEVEL"] = "1"
            seen = {}

            class P:
                def poll(self):
                    return None

            def launcher(args, env, close_fds):
                seen.update(env)
                open(env[self.u.HEALTH_ENV], "w").close()
                return P()
            try:
                self.assertTrue(self.u.apply_staged_update(launcher=launcher,
                                                           sleep=lambda s: None))
            finally:
                self.u._staged, self.u.is_flatpak, self.u._update_settings = saved
            self.assertEqual(seen.get("PYINSTALLER_RESET_ENVIRONMENT"), "1")
            self.assertNotIn("_PYI_PARENT_PROCESS_LEVEL", seen)
        finally:
            import shutil as _sh
            _sh.rmtree(d, ignore_errors=True)


class TestUpdaterStrictPatterns(unittest.TestCase):
    """Reviewer probe ver.py: trailing newline, non-ASCII digits, padding."""

    def test_versions_and_tags(self):
        import updater
        bad = ["v26.12.9\n", "v\u0662\u0666.\u0661\u0662.\u0669", "v26.12.0010",
               "v26.12.09", " v26.12.9", "v26.12.9 ", "v26.12.9\r\n"]
        for text in bad:
            self.assertIsNone(updater.parse_version(text, tag=True), repr(text))
            self.assertIsNone(updater.parse_version(text.lstrip("v")), repr(text))
        self.assertEqual(updater.parse_version("v26.12.0", tag=True), (26, 12, 0))
        self.assertEqual(updater.parse_version("v26.12.10", tag=True), (26, 12, 10))

    def test_manifest_tool_and_parser_agree(self):
        import updater
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        try:
            import make_update_manifest as mum
        finally:
            sys.path.pop(0)
        for text in ["v26.12.9\n", "v\u0662\u0666.\u0661\u0662.\u0669", "v26.12.0010",
                     "v26.13.1", "v26.00.1"]:
            self.assertFalse(mum.TAG_RE.fullmatch(text), repr(text))
            with self.assertRaises(ValueError):
                mum.build_manifest(text, "a" * 40, [])
        self.assertTrue(mum.TAG_RE.fullmatch("v26.12.9"))
        self.assertIsNone(updater._SHA256_RE.fullmatch("a" * 64 + "\n"))
        self.assertIsNone(updater._COMMIT_RE.fullmatch("a" * 40 + "\n"))
        self.assertIsNone(updater._ASSET_NAME_RE.fullmatch("x.AppImage\n"))


class TestUpdaterNoNetrc(unittest.TestCase):
    """requests must not attach ~/.netrc credentials (reviewer probe)."""

    def setUp(self):
        try:
            import requests  # noqa: F401
            from requests.adapters import HTTPAdapter  # noqa: F401
        except ImportError:
            self.skipTest("requests not installed")
        import updater
        self.u = updater
        self.saved = {k: os.environ.get(k) for k in ("HOME", "NETRC", "USERPROFILE")}
        self.home = tempfile.mkdtemp()
        netrc = os.path.join(self.home, ".netrc")
        with open(netrc, "w") as f:
            f.write("machine api.github.com login someone password ghp_secret\n"
                    "machine github.com login someone password ghp_secret\n")
        if os.name == "posix":
            os.chmod(netrc, 0o600)
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.home
        os.environ["NETRC"] = netrc

    def tearDown(self):
        import shutil as _sh
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _sh.rmtree(self.home, ignore_errors=True)

    def _capturing(self, session):
        import requests
        from requests.adapters import HTTPAdapter
        sent = []

        class Capture(HTTPAdapter):
            def send(self, request, **kw):
                sent.append(dict(request.headers))
                resp = requests.Response()
                resp.status_code = 200
                resp.raw = __import__("io").BytesIO(b"{}")
                resp.url = request.url
                resp.request = request
                return resp

        session.mount("https://", Capture())
        return sent

    def test_no_authorization_header(self):
        import requests
        # Sanity: a default session would send the netrc credentials.
        plain = requests.Session()
        leaked = self._capturing(plain)
        plain.get(self.u.API_URL, timeout=5)
        self.assertIn("Authorization", leaked[0])

        session = self.u._new_session()
        sent = self._capturing(session)
        self.assertEqual(self.u._fetch_bytes(self.u.API_URL, 100, session=session), b"{}")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("Authorization", sent[0])
        self.assertEqual(sent[0]["User-Agent"], "flintwave-kdh-flasher-updater")
        self.assertNotIn("Cookie", sent[0])


class TestUpdaterDeadlines(unittest.TestCase):
    def test_download_stops_at_the_overall_deadline(self):
        import updater
        import hashlib
        d = tempfile.mkdtemp()
        try:
            ticks = iter([0, 10, 4000, 4000])
            data = b"ab"
            dest = os.path.join(d, "a")
            with self.assertRaises(updater.UpdateVerifyError):
                updater._download_verified(
                    "https://x/a", dest, 2, hashlib.sha256(data).hexdigest(),
                    session=_FakeSession([_FakeResp(chunks=[b"a", b"b"])]),
                    deadline=60, clock=lambda: next(ticks))
            self.assertFalse(os.path.exists(dest))
            ticks = iter([0, 100])
            with self.assertRaises(updater.UpdateVerifyError):
                updater._fetch_bytes("https://x/m", 100,
                                     session=_FakeSession([_FakeResp(chunks=[b"x"])]),
                                     deadline=60, clock=lambda: next(ticks))
        finally:
            import shutil as _sh
            _sh.rmtree(d, ignore_errors=True)


@unittest.skipUnless(_have_cryptography(), "cryptography not installed")
class TestUpdaterFailedAndPending(_UpdaterHarness):
    def setUp(self):
        super().setUp()
        self.sk, self.kid, self.pub = _UpdKeys.make()
        self._patch("UPDATE_PUBLIC_KEYS", (self.pub,))
        self.prepared = []
        self._patch("_prepare_binary",
                    lambda m, a, v, p: (self.prepared.append(v),
                                        self.u.UpdateResult("ready", v, kind="binary"))[1])
        self._patch("_discard_staged_file", lambda: self.calls.append("discard"))

    def _signed(self, tag):
        m = _upd_manifest(tag=tag)
        self.make_release(tag=tag, manifest=m, signature=_UpdKeys.sign(self.sk, self.kid, m))

    def test_rolled_back_version_is_never_auto_installed_again(self):
        self.state = {"updater": {"failed_version": "26.12.9", "pending": "26.12.9"}}
        self._signed("v26.12.9")
        r = self.u.check_and_prepare(manual=False, now=1e9)
        self.assertEqual((r.status, r.reason), ("link", "failed_before"))
        self.assertEqual(self.prepared, [])
        self.assertIsNone(self.state["updater"]["pending"])
        self.assertIn("discard", self.calls)
        # Manual checks too: the link, not another install.
        r = self.u.check_and_prepare(manual=True, now=2e9)
        self.assertEqual((r.status, r.reason), ("link", "failed_before"))
        # A newer release installs normally.
        self._signed("v26.12.10")
        r = self.u.check_and_prepare(manual=True, now=3e9)
        self.assertEqual(r.status, "ready")
        self.assertEqual(self.prepared, ["26.12.10"])

    def test_pending_survives_a_failed_request(self):
        self.state = {"updater": {"pending": "26.12.9", "last_check": 1e9 - 10}}
        self.release = None   # network failure
        r = self.u.check_and_prepare(manual=False, now=1e9)
        self.assertEqual(r.status, "error")
        self.assertEqual(self.state["updater"]["pending"], "26.12.9")
        self.assertEqual(self.state["updater"]["last_check"], 1e9)
        # Pending skips the daily throttle, so the next start retries.
        self.assertTrue(self.u.check_due(self.u.get_settings(), 1e9 + 60))

    def test_mark_failed_on_rollback(self):
        self.u._mark_failed("26.12.9")
        self.assertEqual(self.u.get_settings()["failed"], "26.12.9")
        self.assertIsNone(self.u.get_settings()["pending"])


class TestUpdaterStagedFiles(unittest.TestCase):
    """Reuse, symlinks, rollback bookkeeping and cleanup next to the binary."""

    NAME = "FlintWave-Flash-x86_64.AppImage"

    def setUp(self):
        import updater
        import hashlib
        self.u = updater
        self.dir = tempfile.mkdtemp()
        self.target = os.path.join(self.dir, self.NAME)
        with open(self.target, "wb") as f:
            f.write(b"old version")
        self.settings_calls = []
        self.settings = {"pending": None}
        self._saved = {n: getattr(updater, n) for n in
                       ("install_target", "platform_asset_name", "_download_verified",
                        "_update_settings", "_staged", "is_flatpak", "get_settings")}
        updater.install_target = lambda: self.target
        updater.platform_asset_name = lambda: self.NAME
        updater._update_settings = lambda **kw: self.settings_calls.append(kw)
        updater.get_settings = lambda: dict(self.settings)
        updater.is_flatpak = lambda: False
        self.new = b"new version"
        self.sha = hashlib.sha256(self.new).hexdigest()
        self.downloads = []

        def fake_download(url, dest, size, sha, progress=None):
            self.downloads.append(dest)
            with open(dest, "wb") as f:
                f.write(self.new)
        updater._download_verified = fake_download

    def tearDown(self):
        import shutil as _sh
        for n, v in self._saved.items():
            setattr(self.u, n, v)
        _sh.rmtree(self.dir, ignore_errors=True)

    def _prepare(self):
        manifest = {"assets": {self.NAME: {"size": len(self.new), "sha256": self.sha}}}
        assets = {self.NAME: {"url": "https://x/" + self.NAME, "size": len(self.new)}}
        return self.u._prepare_binary(manifest, assets, "26.12.9", None)

    def test_reuse_sets_pending_again(self):
        with open(self.target + ".update", "wb") as f:
            f.write(self.new)
        r = self._prepare()
        self.assertEqual(r.status, "ready")
        self.assertEqual(self.downloads, [])
        self.assertIn({"pending": "26.12.9"}, self.settings_calls)

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs symlinks")
    def test_symlinked_staged_file_is_not_reused_or_applied(self):
        real = os.path.join(self.dir, "elsewhere")
        with open(real, "wb") as f:
            f.write(self.new)              # right hash, wrong kind of file
        os.symlink(real, self.target + ".update")
        r = self._prepare()
        self.assertEqual(r.status, "ready")
        self.assertEqual(len(self.downloads), 1, "symlink was reused")
        self.assertFalse(os.path.islink(self.target + ".update"))
        # And apply refuses a symlink swapped in after the check.
        os.remove(self.target + ".update")
        os.symlink(real, self.target + ".update")
        self.assertFalse(self.u.apply_staged_update(launcher=lambda *a, **k: 1 / 0))
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"old version")

    def test_stale_staged_file_replaced(self):
        with open(self.target + ".update", "wb") as f:
            f.write(b"an older staged release")
        r = self._prepare()
        self.assertEqual(r.status, "ready")
        with open(self.target + ".update", "rb") as f:
            self.assertEqual(f.read(), self.new)

    def test_rollback_marks_version_failed(self):
        self._prepare()

        class P:
            def poll(self):
                return 1
        self.assertFalse(self.u.apply_staged_update(launcher=lambda *a, **k: P(),
                                                    sleep=lambda s: None))
        self.assertIn({"failed_version": "26.12.9", "pending": None}, self.settings_calls)
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"old version")

    def test_cleanup_after_successful_start(self):
        import time as _time
        tmp_root = os.path.join(self.dir, "tmp")
        os.makedirs(tmp_root)
        old_dir = os.path.join(tmp_root, "flintwave-update-old")
        new_dir = os.path.join(tmp_root, "flintwave-update-new")
        other = os.path.join(tmp_root, "something-else")
        for d in (old_dir, new_dir, other):
            os.makedirs(d)
        stale = os.path.join(self.dir, ".flintwave-update-abc")
        fresh = os.path.join(self.dir, ".flintwave-update-def")
        for p in (self.target + ".old", self.target + ".update", stale, fresh):
            with open(p, "wb") as f:
                f.write(b"x")
        now = _time.time()
        day = self.u._STALE_TEMP_SECONDS
        for p in (stale, old_dir, other):
            os.utime(p, (now - day - 60, now - day - 60))
        self.u.cleanup_leftovers(now=now, tempdir=tmp_root)
        self.assertFalse(os.path.exists(self.target + ".old"))
        self.assertFalse(os.path.exists(self.target + ".update"))   # nothing pending
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))
        self.assertFalse(os.path.exists(old_dir))
        self.assertTrue(os.path.exists(new_dir))
        self.assertTrue(os.path.exists(other))
        self.assertTrue(os.path.exists(self.target))

    def test_cleanup_keeps_a_pending_staged_file(self):
        self.settings = {"pending": "26.12.9"}
        with open(self.target + ".update", "wb") as f:
            f.write(self.new)
        self.u.cleanup_leftovers(tempdir=self.dir)
        self.assertTrue(os.path.exists(self.target + ".update"))


class TestDownloadControllerRestartTiming(unittest.TestCase):
    """The work check runs on the GUI thread, right before restarting."""

    def test_work_started_after_check_shows_button(self):
        try:
            import gui_download
        except ImportError:
            self.skipTest("gui_download not importable")
        import updater
        queued = []

        class QueueWx:
            @staticmethod
            def CallAfter(func, *a, **k):
                queued.append((func, a, k))

        saved = (gui_download.wx, updater.check_and_prepare)
        gui_download.wx = QueueWx
        updater.check_and_prepare = lambda manual, progress: updater.UpdateResult(
            "ready", "26.12.9", kind="binary")
        try:
            import time as _time
            saved_sleep, _time.sleep = _time.sleep, lambda s: None
            try:
                frame = types.SimpleNamespace(_closing=False, _busy=False)
                dc = gui_download.DownloadController(frame)
                started = {"v": False}
                events = []
                dc._user_has_started_work = lambda: started["v"]
                dc._do_restart = lambda: events.append("restart")
                dc._show_restart_button = lambda: events.append("button")
                dc.check_update(manual=False)
                started["v"] = True        # user picks firmware meanwhile
                for func, a, k in queued:
                    func(*a, **k)
                self.assertEqual(events, ["button"])
            finally:
                _time.sleep = saved_sleep
        finally:
            gui_download.wx, updater.check_and_prepare = saved


class TestVersionSingleSource(unittest.TestCase):
    def test_one_version_literal(self):
        import re
        import version
        here = os.path.dirname(os.path.abspath(__file__))
        self.assertIsNotNone(re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.(0|[1-9][0-9]*)",
                                          version.VERSION))
        for name in os.listdir(here):
            if not name.endswith(".py") or name in ("version.py", "tests.py"):
                continue
            with open(os.path.join(here, name), encoding="utf-8") as f:
                for line in f:
                    self.assertIsNone(re.match(r'\s*VERSION\s*=\s*["\']', line),
                                      f"{name} defines its own VERSION")
        import updater
        self.assertEqual(updater.get_local_version(), version.VERSION)


class TestCheckReleaseTag(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        try:
            import check_release_tag
        finally:
            sys.path.pop(0)
        self.c = check_release_tag
        self.repo = tempfile.mkdtemp()
        with open(os.path.join(self.repo, "version.py"), "w") as f:
            f.write('"""v"""\n\nVERSION = "26.12.4"\n')
        with open(os.path.join(self.repo, "gui_main.py"), "w") as f:
            f.write("from version import VERSION\n")

    def tearDown(self):
        import shutil as _sh
        _sh.rmtree(self.repo, ignore_errors=True)

    def test_rules(self):
        import datetime
        today = datetime.date(2026, 12, 24)
        self.assertEqual(self.c.check("v26.12.4", today, self.repo), [])
        self.assertEqual(self.c.check("v26.12.4", datetime.date(2027, 1, 5), self.repo), [])
        self.assertTrue(self.c.check("v26.12.5", today, self.repo))      # not VERSION
        self.assertTrue(self.c.check("v26.12.4", datetime.date(2027, 3, 1), self.repo))
        self.assertTrue(self.c.check("v26.12.4\n", today, self.repo))
        self.assertTrue(self.c.check("26.12.4", today, self.repo))
        with open(os.path.join(self.repo, "gui_dialogs.py"), "w") as f:
            f.write('def f():\n    VERSION = "26.12.4"\n')
        problems = self.c.check("v26.12.4", today, self.repo)
        self.assertTrue(any("gui_dialogs.py" in p for p in problems))

    def test_real_repo_matches_version_py(self):
        import datetime
        import version
        yy, mm, _n = (int(x) for x in version.VERSION.split("."))
        problems = self.c.check("v" + version.VERSION,
                                datetime.date(2000 + yy, mm, 15))
        self.assertEqual(problems, [])


@unittest.skipUnless(os.name == "posix" and _have_cryptography(),
                     "needs bash and cryptography")
class TestMakeUpdateKeysScript(unittest.TestCase):
    """tools/make_update_keys.sh against a minisign stand-in (no real keys)."""

    FAKE = r"""
import base64, hashlib, os, sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey)
from cryptography.hazmat.primitives import serialization as ser
mode = os.environ.get("FAKE_MINISIGN_MODE", "0.11")
args = sys.argv[1:]
def opt(flag):
    return args[args.index(flag) + 1] if flag in args else None
if "-v" in args:
    print("minisign 2.0.1" if mode == "2" else "minisign 0.11"); sys.exit(0)
if "-h" in args:
    print("Usage:\n minisign -G [-f] [-p pubkey_file] [-s seckey_file] [-W]"
          + (" [-E]" if mode == "2" else "")); sys.exit(2)
if "-G" in args:
    if "-E" in args and mode != "2":
        sys.exit(2)
    sk = Ed25519PrivateKey.generate()
    raw = sk.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
    pk = sk.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    kid = os.urandom(8)
    alg = b"SL" if (mode == "2" and "-E" not in args) else b"Ed"
    with open(opt("-p"), "w") as f:
        f.write("untrusted comment: fake\n" + base64.b64encode(alg + kid + pk).decode() + "\n")
    with open(opt("-s"), "w") as f:
        f.write("untrusted comment: fake secret\n" + (kid + raw).hex() + "\n")
    sys.exit(0)
if "-S" in args:
    blob = bytes.fromhex(open(opt("-s")).read().splitlines()[1])
    kid, raw = blob[:8], blob[8:]
    sk = Ed25519PrivateKey.from_private_bytes(raw)
    data = open(opt("-m"), "rb").read()
    alg = b"Ed" if mode == "legacy" else b"ED"
    msg = data if alg == b"Ed" else hashlib.blake2b(data, digest_size=64).digest()
    sig = sk.sign(msg); tc = opt("-t") or ""
    gsig = sk.sign(sig + tc.encode())
    with open(opt("-x") or opt("-m") + ".minisig", "w") as f:
        f.write("untrusted comment: fake\n" + base64.b64encode(alg + kid + sig).decode()
                + "\ntrusted comment: " + tc + "\n" + base64.b64encode(gsig).decode() + "\n")
    sys.exit(0)
if "-V" in args:
    pub = base64.b64decode(open(opt("-p")).read().splitlines()[1])
    sb = base64.b64decode(open(opt("-x")).read().splitlines()[1])
    data = open(opt("-m"), "rb").read()
    msg = data if sb[:2] == b"Ed" else hashlib.blake2b(data, digest_size=64).digest()
    try:
        Ed25519PublicKey.from_public_bytes(pub[10:]).verify(sb[10:], msg)
    except Exception:
        sys.exit(1)
    sys.exit(0)
sys.exit(2)
"""

    def setUp(self):
        import shutil as _sh
        if not _sh.which("bash") or not _sh.which("base64"):
            self.skipTest("bash/base64 not available")
        self.here = os.path.dirname(os.path.abspath(__file__))
        self.script = os.path.join(self.here, "tools", "make_update_keys.sh")
        self.tmp = tempfile.mkdtemp()
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "minisign")
        with open(fake, "w") as f:
            f.write("#!" + sys.executable + "\n" + self.FAKE)
        os.chmod(fake, 0o755)
        self.env = dict(os.environ, PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def tearDown(self):
        import shutil as _sh
        _sh.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _line2(path):
        with open(path) as f:
            return f.read().splitlines()[1]

    def _run(self, dest, mode="0.11"):
        import subprocess as _sp
        env = dict(self.env, FAKE_MINISIGN_MODE=mode)
        return _sp.run(["bash", self.script, dest], capture_output=True, text=True,
                       env=env, stdin=_sp.DEVNULL, timeout=60)

    def test_keys_for_old_and_new_minisign(self):
        import updater
        for mode in ("0.11", "2"):
            dest = os.path.join(self.tmp, "keys-" + mode)
            r = self._run(dest, mode)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(sorted(os.listdir(dest)),
                             ["backup.key", "backup.pub", "main.key", "main.pub"])
            if os.name == "posix":
                self.assertEqual(os.stat(dest).st_mode & 0o777, 0o700)
            pubs = [self._line2(os.path.join(dest, n)) for n in ("main.pub", "backup.pub")]
            self.assertEqual(len(updater.load_trusted_keys(pubs)), 2)
            secret = self._line2(os.path.join(dest, "main.key"))
            self.assertNotIn(secret, r.stdout + r.stderr)
            for pub in pubs:
                self.assertIn(pub, r.stdout)
            self.assertIn("gh secret set UPDATE_SIGNING_KEY --env release", r.stdout)

    def test_refuses_signatures_the_app_rejects(self):
        dest = os.path.join(self.tmp, "keys-legacy")
        r = self._run(dest, "legacy")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ED", r.stderr)
        self.assertEqual(os.listdir(dest), [])    # unusable keys removed

    def test_refuses_repository_git_tree_and_synced_folders(self):
        import shutil as _sh
        import subprocess as _sp
        if _sh.which("git") is None:
            self.skipTest("git not installed")
        inside = os.path.join(self.here, "tmp-keys-test")
        r = self._run(inside)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(inside))
        repo = os.path.join(self.tmp, "somerepo")
        _sp.run(["git", "init", "-q", repo], check=True, env=self.env,
                capture_output=True)
        r = self._run(os.path.join(repo, "keys"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("git work tree", r.stderr)
        for synced in ("Dropbox", "OneDrive - Work", "Nextcloud"):
            r = self._run(os.path.join(self.tmp, synced, "keys"))
            self.assertNotEqual(r.returncode, 0, synced)
        os.makedirs(os.path.join(self.tmp, "st", "k"))
        open(os.path.join(self.tmp, "st", ".stfolder"), "w").close()
        r = self._run(os.path.join(self.tmp, "st", "k"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".stfolder", r.stderr)


# ---------------------------------------------------------------------------
# Remaining flash safety gaps (openspec/changes/flash-safety-gaps)
# ---------------------------------------------------------------------------

class TestFlashSafetyGaps(unittest.TestCase):

    def _patch(self, mod, **kw):
        saved = {k: getattr(mod, k) for k in kw}
        for k, v in kw.items():
            setattr(mod, k, v)
        self.addCleanup(lambda: [setattr(mod, k, v) for k, v in saved.items()])

    def _gui_flash(self):
        try:
            import gui_flash
        except ImportError:
            self.skipTest("gui_flash not importable (needs wx)")
        return gui_flash

    # 1. A radio must be selected before Flash.
    def test_selection_problem(self):
        import gui_workflow as gw
        self.assertEqual(gw.flash_selection_problem(None, False),
                         "safety.no_radio_body")
        self.assertEqual(gw.flash_selection_problem(None, True),
                         "safety.variant_unresolved_body")
        self.assertIsNone(gw.flash_selection_problem({"id": "generic"}, False))

    def test_flash_without_radio_refuses(self):
        gf = self._gui_flash()
        shown = []
        f = types.SimpleNamespace(
            _busy=False,
            file_path=types.SimpleNamespace(GetValue=lambda: "/tmp/fw.kdhx"),
            _selected_handset_indices=lambda: [0],
            _get_selected_radio=lambda: None,
            _selected_row=lambda: None)
        ctrl = gf.FlashController(f)
        ctrl.make_job = lambda *a, **k: self.fail("flash must not start")
        ctrl.acquire_ports = lambda: self.fail("flash must not start")
        self._patch(gf.wx, MessageBox=lambda *a, **k: shown.append(a[0]))
        ctrl.on_flash(None)
        self.assertEqual(len(shown), 1)
        self.assertIn("Other KDH Radio", shown[0])
        self.assertFalse(f._busy)

    # 2. Downloads always have a pin; the app ships the manifest.
    def test_bundled_manifest_pins_every_direct_download(self):
        import firmware_manifest as fm
        bundled = fm.load_bundled_manifest()
        self.assertTrue(bundled)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "radios.json")) as fh:
            radios = json.load(fh)["radios"]
        for r in radios:
            if r.get("firmware_url"):
                self.assertRegex(bundled[r["id"]]["firmware_sha256"],
                                 r"^[0-9a-f]{64}$", r["id"])
        self.assertIsNone(fm.load_bundled_manifest("/nonexistent/x.json"))
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "build.spec")) as fh:
            self.assertIn("('firmware_manifest.json', '.')", fh.read())

    def test_fetch_falls_back_to_bundled_offline_without_cache(self):
        import firmware_manifest as fm

        def offline(*a, **k):
            raise OSError("offline")
        self._patch(fm, _load_state=lambda: {},
                    requests=types.SimpleNamespace(get=offline))
        self.assertEqual(fm.fetch_manifest(), fm.load_bundled_manifest())
        # A cached copy still wins over the bundled one.
        self._patch(fm, _load_state=lambda: {"manifest_cache": {
            "data": {"x": {}}, "last_fetched": 1}})
        self.assertEqual(fm.fetch_manifest(), {"x": {}})

    def test_download_without_pin_is_refused(self):
        import gui_download
        logs, calls = [], []
        f = types.SimpleNamespace(
            _busy=True, _terminal_state=None, log_msg=logs.append,
            set_progress=lambda p: None, set_buttons=lambda e: None)
        ctrl = gui_download.DownloadController(f)
        ctrl.manifest = {}          # fetched, but without this radio
        self._patch(gui_download.dl, download_and_extract=lambda *a, **k:
                    calls.append(a))
        ctrl.download_thread({"id": "rt-470", "name": "RT-470",
                              "firmware_page": "https://example/page"},
                             "https://cdn.shopify.com/x.rar", None)
        self.assertEqual(calls, [])
        self.assertEqual(f._terminal_state, "failed")
        self.assertFalse(f._busy)
        self.assertIn("https://example/page", logs[0])

    # 3. flash_thread never leaves the guard held.
    def test_flash_thread_early_failure_releases_guard(self):
        gf = self._gui_flash()
        import gui_handset
        f = types.SimpleNamespace(_busy=True, _terminal_state=None,
                                  port_guard=gui_handset.PortGuard())
        f.port_guard.try_acquire("operation")
        ctrl = gf.FlashController(f)
        ctrl.log_msg = lambda m: None
        ctrl.set_buttons = lambda e: None
        job = gf.FlashJob({"id": "x", "name": "X"}, None, "/tmp/x.kdhx",
                          (), None)          # no port: IndexError up front
        ctrl.flash_thread(job)
        self.assertFalse(f.port_guard.busy())
        self.assertFalse(f._busy)
        self.assertEqual(f._terminal_state, "failed")

    # 4. A chunk resent after a timeout is logged; behaviour unchanged.
    def test_chunk_timeout_resend_logged(self):
        import contextlib, io
        import flash_firmware as fw
        replies = [None, (fw.CMD_UPDATE, fw.ACK, b"")]
        writes = []
        ser = types.SimpleNamespace(reset_input_buffer=lambda: None,
                                    write=writes.append, flush=lambda: None)
        self._patch(fw, read_response_polling=lambda s, timeout_s: replies.pop(0))
        self._patch(fw, time=types.SimpleNamespace(sleep=lambda s: None))
        logs = []
        with contextlib.redirect_stdout(io.StringIO()):
            fw.send_command(ser, fw.CMD_UPDATE, 7, b"x" * 1024,
                            log=logs.append, chunk_index=263)
        self.assertEqual(len(writes), 2)            # resent, as before
        self.assertEqual(writes[0], writes[1])
        self.assertEqual(len(logs), 1)
        self.assertIn("Chunk 263 resent after a timeout", logs[0])

    def test_new_strings_in_all_catalogs(self):
        import re
        base = os.path.dirname(os.path.abspath(__file__))
        cats = {}
        for code in ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]:
            with open(os.path.join(base, "translations", code + ".json"),
                      encoding="utf-8") as fh:
                cats[code] = json.load(fh)
        for k in ("safety.no_radio_title", "safety.no_radio_body",
                  "safety.download_no_pin"):
            for code, cat in cats.items():
                self.assertIn(k, cat, (code, k))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", cats["en"][k])),
                                 sorted(re.findall(r"\{\w+\}", cat[k])), (code, k))



# ---------------------------------------------------------------------------
# Interface redesign (openspec/changes/interface-redesign)
# ---------------------------------------------------------------------------

class TestUiPreferencesPersistence(unittest.TestCase):
    """Preferences live in the existing state file (firmware_manifest)."""

    def setUp(self):
        import firmware_manifest as fm_mod
        self.fm = fm_mod
        self.saved = (fm_mod.STATE_FILE, fm_mod.STATE_DIR)
        self.tmp = tempfile.mkdtemp()
        fm_mod.STATE_DIR = self.tmp
        fm_mod.STATE_FILE = os.path.join(self.tmp, "state.json")

    def tearDown(self):
        import shutil
        self.fm.STATE_FILE, self.fm.STATE_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_then_roundtrip(self):
        self.assertEqual(self.fm.get_ui_pref("text_scale"), 100)
        self.assertEqual(self.fm.get_ui_pref("appearance"), "system")
        self.assertEqual(self.fm.get_ui_pref("font_family"), "sans")
        self.assertTrue(self.fm.get_ui_pref("details_shown"))
        self.fm.set_ui_pref("text_scale", 175)
        self.fm.set_ui_pref("appearance", "dark")
        self.fm.set_ui_pref("font_family", "dyslexic")
        self.fm.set_ui_pref("details_shown", False)
        self.fm.set_language("de")
        self.assertEqual(self.fm.get_ui_pref("text_scale"), 175)
        self.assertEqual(self.fm.get_ui_pref("appearance"), "dark")
        self.assertEqual(self.fm.get_ui_pref("font_family"), "dyslexic")
        self.assertFalse(self.fm.get_ui_pref("details_shown"))
        # One state file: other keys are untouched.
        self.assertEqual(self.fm.get_language(), "de")
        with open(self.fm.STATE_FILE) as fh:
            self.assertIn("ui_prefs", json.load(fh))

    def test_malformed_block_falls_back(self):
        self.fm._save_state({"ui_prefs": "garbage"})
        self.assertEqual(self.fm.get_ui_pref("text_scale"), 100)
        self.fm.set_ui_pref("text_scale", 125)
        self.assertEqual(self.fm.get_ui_pref("text_scale"), 125)

    def test_preferences_result_normalises(self):
        import gui_preferences as gp
        r = gp.preferences_result(160, "comic", "mocha", "fr", 1)
        self.assertEqual(r, {"text_scale": 150, "font_family": "sans",
                             "appearance": "dark", "language": "fr",
                             "auto_update": True})


class TestTextScale(unittest.TestCase):
    def test_scales_and_points(self):
        import gui_workflow as gw
        self.assertEqual(gw.TEXT_SCALES, (100, 125, 150, 175, 200))
        self.assertEqual(gw.normalize_text_scale("x"), 100)
        self.assertEqual(gw.normalize_text_scale(999), 200)
        self.assertEqual(gw.normalize_text_scale(112), 100)
        self.assertEqual(gw.text_points(100), gw.BASE_POINT_SIZE)
        self.assertEqual(gw.text_points(200), 2 * gw.BASE_POINT_SIZE)
        sizes = [gw.text_points(s) for s in gw.TEXT_SCALES]
        self.assertEqual(sizes, sorted(set(sizes)))


class TestStepStateMachine(unittest.TestCase):
    def setUp(self):
        import gui_workflow as gw
        self.gw = gw
        self.f = gw.compute_step_state

    def test_progression(self):
        s = self.f(False, False, False)
        self.assertEqual((s.active, s.finished), (1, frozenset()))
        s = self.f(True, False, False)          # radio, no file
        self.assertEqual(s.active, 1)
        s = self.f(False, True, True)           # file but no radio resolved
        self.assertEqual(s.active, 1)
        s = self.f(True, True, False)
        self.assertEqual((s.active, s.finished), (2, frozenset({1})))
        s = self.f(True, True, True)
        self.assertEqual((s.active, s.finished), (3, frozenset({1, 2})))

    def test_reopen_only_backwards(self):
        self.assertEqual(self.f(True, True, True, reopen=1).active, 1)
        self.assertEqual(self.f(True, True, True, reopen=2).active, 2)
        self.assertEqual(self.f(True, True, False, reopen=2).active, 2)
        self.assertEqual(self.f(True, False, False, reopen=2).active, 1)

    def test_busy_and_terminal(self):
        s = self.f(True, True, True, busy=True, busy_state="flashing")
        self.assertEqual(s.active, 3)
        s = self.f(True, False, False, busy=True, busy_state="downloading")
        self.assertEqual(s.active, 1)
        s = self.f(True, True, True, terminal_state="complete")
        self.assertEqual(s.active, 3)
        s = self.f(True, True, True, terminal_state="complete", reopen=1)
        self.assertEqual(s.active, 1)

    def test_hint_steps(self):
        self.assertEqual(self.gw.hint_step("no_firmware"), 1)
        self.assertEqual(self.gw.hint_step("downloading"), 1)
        self.assertEqual(self.gw.hint_step("no_handset"), 2)
        for state in ("ready_flash", "batch_ready", "flashing", "complete",
                      "failed", "dryrun_complete", "diag_complete"):
            self.assertEqual(self.gw.hint_step(state), 3, state)

    def test_progress_text_parts(self):
        p = self.gw.progress_text_parts
        self.assertEqual(p(54.1, 85), (46, 85, 54))
        self.assertEqual(p(100, 85), (85, 85, 100))
        self.assertEqual(p(30, None), (None, None, 30))
        self.assertEqual(p("bad", 10), (0, 10, 0))


class TestBootloaderSteps(unittest.TestCase):
    def test_numbered_list_from_radio(self):
        import i18n
        import gui_hints
        i18n.load_bundled_en()
        text = gui_hints.format_bootloader_steps(
            {"id": "x-test", "bootloader_keys": "SK1 + SK2", "notes": "Keep pressure."})
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("1. "))
        self.assertTrue(lines[1].startswith("2. ") and "SK1 + SK2" in lines[1])
        self.assertTrue(lines[2].startswith("3. "))
        self.assertIn("Keep pressure.", text)
        self.assertNotIn("{", text)
        self.assertEqual(gui_hints.format_bootloader_steps(None),
                         i18n.t("step.connect.no_radio"))


class TestInterfaceRedesignTranslations(unittest.TestCase):
    """Every string added or changed by the interface redesign exists in all
    eight catalogs with the same placeholders; menu labels keep one mnemonic."""

    LANGS = ["en", "zh-CN", "fr", "de", "it", "es", "ar", "ru"]
    PREFIXES = ("menu.", "prefs.", "step.", "details.")
    EXTRA = ("statusbar.line", "button.ok", "button.flash_firmware",
             "hint.no_firmware.body", "hint.no_handset.body",
             "hint.ready_flash.body", "hint.complete.body", "hint.failed.body",
             "info.variant_pointer", "dialog.error_no_handset_flash")

    def _cat(self, code):
        base = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "translations", code + ".json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_keys_placeholders_mnemonics(self):
        import re
        en = self._cat("en")
        keys = [k for k in en if k.startswith(self.PREFIXES)] + list(self.EXTRA)
        self.assertGreaterEqual(len(keys), 80)
        for code in self.LANGS:
            cat = self._cat(code)
            for k in keys:
                self.assertIn(k, cat, (code, k))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", en[k])),
                                 sorted(re.findall(r"\{\w+\}", cat[k])), (code, k))
                if k.startswith("menu."):
                    self.assertEqual(cat[k].count("&"), 1, (code, k))
                    self.assertFalse(cat[k].endswith("&"), (code, k))

    def test_code_references_resolve_in_english(self):
        import re
        base = os.path.dirname(os.path.abspath(__file__))
        en = self._cat("en")
        used = set()
        for name in ("gui_main.py", "gui_columns.py", "gui_menus.py",
                     "gui_preferences.py", "gui_statusbar.py", "gui_hints.py"):
            with open(os.path.join(base, name), encoding="utf-8") as fh:
                used.update(re.findall(
                    r'"((?:menu|prefs|step|details)\.[\w.]+)"', fh.read()))
        self.assertTrue(used)
        for k in used:
            if k.endswith((".", "_")):
                continue  # prefix completed at run time
            self.assertIn(k, en, k)


class TestMenuGating(unittest.TestCase):
    def test_gates(self):
        import gui_workflow as gw
        g = gw.compute_menu_gates(False, False, False, False)
        self.assertEqual((g.dry_run, g.diagnostics, g.read_version,
                          g.enter_version, g.rollback, g.open_file),
                         (False, False, False, False, False, True))
        g = gw.compute_menu_gates(True, False, False, False)
        self.assertTrue(g.dry_run)          # dry run needs only a file
        self.assertFalse(g.diagnostics)
        g = gw.compute_menu_gates(False, True, False, False)
        self.assertTrue(g.diagnostics)      # diagnostics only a ticked port
        self.assertFalse(g.read_version)
        g = gw.compute_menu_gates(False, True, True, False)
        self.assertTrue(g.read_version and g.enter_version and g.rollback)
        g = gw.compute_menu_gates(True, True, True, True)
        self.assertFalse(any((g.dry_run, g.diagnostics, g.read_version,
                              g.enter_version, g.rollback, g.open_file)))


class TestRoundedCardGeometry(unittest.TestCase):
    def setUp(self):
        import gui_cards
        self.c = gui_cards

    def test_outline_complete_and_inside(self):
        for active in (False, True):
            for scale in (1.0, 1.5, 2.0):
                g = self.c.card_geometry(400, 200, scale, active)
                bx, by, bw, bh = g["body"]
                ox, oy, ow, oh = g["outline"]
                half = g["pen"] / 2.0
                # The stroke (outline rect +/- half pen) stays in the body on
                # all four sides: the outline is complete, never clipped.
                self.assertGreaterEqual(ox - half, bx)
                self.assertGreaterEqual(oy - half, by)
                self.assertLessEqual(ox + ow + half, bx + bw + 1e-9)
                self.assertLessEqual(oy + oh + half, by + bh + 1e-9)
                self.assertLessEqual(g["radius"] * 2, min(bw, bh))
        self.assertEqual(self.c.card_geometry(400, 200, 1, True)["pen"], 2)
        self.assertEqual(self.c.card_geometry(400, 200, 1, False)["pen"], 1)
        self.assertEqual(self.c.card_geometry(400, 200, 2, False)["pen"], 2)

    def test_tiny_sizes_do_not_go_negative(self):
        g = self.c.card_geometry(5, 5, 1.0)
        self.assertTrue(all(v >= 0 for v in g["body"]))
        self.assertGreaterEqual(g["radius"], 0)

    def test_shadow_cache_key(self):
        k = self.c.shadow_cache_key
        self.assertEqual(k(10, 20, "light", True, 1.0),
                         k(10.0, 20.0, "light", 1, 1.0004))
        self.assertNotEqual(k(10, 20, "light", True, 1.0),
                            k(10, 20, "dark", True, 1.0))
        self.assertNotEqual(k(10, 20, "light", True, 1.0),
                            k(10, 21, "light", True, 1.0))
        self.assertNotEqual(k(10, 20, "light", True, 1.0),
                            k(10, 20, "light", False, 1.0))

if __name__ == "__main__":
    unittest.main(verbosity=2)
