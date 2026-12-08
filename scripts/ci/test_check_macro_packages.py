import hashlib
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import check_macro_packages as cmpkg


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckMacroPackagesTest(unittest.TestCase):
    def make_pkg_tree(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for pkg in cmpkg.PACKAGES:
            src_gds = root / pkg["source_gds"]
            src_sp = root / pkg["source_spice"]
            src_gds.parent.mkdir(parents=True, exist_ok=True)
            src_sp.parent.mkdir(parents=True, exist_ok=True)
            src_gds.write_bytes(b"RAW_GDS_" + str(pkg["rows"]).encode())
            src_sp.write_bytes(b"RAW_SPICE_" + str(pkg["rows"]).encode())

            pdir = root / pkg["dir"]
            pdir.mkdir(parents=True, exist_ok=True)
            gds_bytes = b"MACRO_GDS"
            lef_bytes = b"MACRO efuse_otp_array\n  SIZE 1131.200 BY 321.440 ;\nEND efuse_otp_array\n"
            lib_bytes = b"library (efuse_otp_array) {}\n"
            v_bytes = b"module efuse_otp_array; endmodule\n"
            sp_bytes = b".subckt efuse_otp_array\n.ends\n"

            (pdir / "efuse_otp_array.gds").write_bytes(gds_bytes)
            (pdir / "efuse_otp_array.gds.sha256").write_text(f"{sha(gds_bytes)}  efuse_otp_array.gds\n")
            (pdir / "efuse_otp_array.lef").write_bytes(lef_bytes)
            (pdir / "efuse_otp_array.lib").write_bytes(lib_bytes)
            (pdir / "efuse_otp_array.v").write_bytes(v_bytes)
            (pdir / "efuse_otp_array.spice").write_bytes(sp_bytes)
            for cv in ("efuse_otp_ctrl.lef", "efuse_otp_ctrl.lib", "efuse_otp_ctrl.v"):
                (pdir / cv).write_text("ok\n")

            manifest = {
                "macro": "efuse_otp_array",
                "rows": pkg["rows"],
                "cols": pkg["cols"],
                "width_um": 1131.2,
                "height_um": 321.44,
                "origin_um": [0.0, 0.0],
                "dbu_um": 0.001,
                "source_gds_sha256": sha(src_gds.read_bytes()),
                "source_spice_sha256": sha(src_sp.read_bytes()),
                "views": {
                    "gds": {"file": "efuse_otp_array.gds", "sha256": sha(gds_bytes)},
                    "lef": {"file": "efuse_otp_array.lef", "sha256": sha(lef_bytes)},
                    "lib": {"file": "efuse_otp_array.lib", "sha256": sha(lib_bytes)},
                    "verilog": {"file": "efuse_otp_array.v", "sha256": sha(v_bytes)},
                    "spice": {"file": "efuse_otp_array.spice", "sha256": sha(sp_bytes)},
                },
                "signoff_verification": {
                    "foundry_drc_gf180mcuD_11K": {"status": "clean", "violations": 0},
                    "foundry_lvs_gf180mcu": {"status": "match"},
                    "klt_anchored_pin_lvs": {"status": "match"},
                },
            }
            (pdir / "manifest.json").write_text(json.dumps(manifest))
        return root

    def test_clean_packages_pass(self):
        root = self.make_pkg_tree()
        buf = StringIO()
        with redirect_stdout(buf):
            rc = cmpkg.main(["--root", str(root)])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("OK: 20 hard-macro package view bindings verified", buf.getvalue())

    def test_mutated_view_or_size_fails(self):
        root = self.make_pkg_tree()
        (root / "layout/variant-8x8/macro/efuse_otp_array.v").write_text("tampered\n")
        buf = StringIO()
        with redirect_stdout(buf):
            rc = cmpkg.main(["--root", str(root)])
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: layout/variant-8x8/macro/efuse_otp_array.v", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
