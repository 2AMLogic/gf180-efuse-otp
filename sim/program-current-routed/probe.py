"""Execute standalone controls and bind their outputs to the executed inputs.

The portable deck is expanded in memory and those exact bytes are sent to
ngspice. The manifest records the input and output digests at execution time,
so the record can subsequently be checked without ngspice or the PDK.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench

NAMES = ("controls", "schematic20")
MANIFEST = "probes/provenance.json"
COMMAND = ["ngspice", "-n", "-b"]
# This immutable manifest predates the -n pin. Only archival replay accepts it.
PRE_PIN_RECORD = "20261226T064100Z-f6eeac7"
PRE_PIN_MANIFEST_SHA = "2c3b016d21e3018540bc3d0b5e71a9498a88cc0b57118b6f60eee989a503322d"

# The first delivered probe predates execution manifests. Preserve read-only
# access to those exact archived bytes; this is an archive integrity check,
# not a retroactively asserted execution manifest.
LEGACY_RECORD = "20261226T044339Z-f6eeac7"
LEGACY_HASHES = {
    "record.json": "c9ef34988134b41e2178511edf5fbf91b1a3db864cb052e8117dec11c668edc6",
    "networks/worst.json": "fa2393e0a27ee5e61d72e6afdf51941167ae7e5dd693b0494d1f07997339e0fa",
    "controls/controls.spice": "e76392f5d0091bce92b67753bcdcf79b0997a7726da42cb14adda8bc58baac18",
    "controls/schematic20.spice": "dfe75a003585d3dd8974d34ad1ba92750776aed4ef95dd3cec5269e740fe56ee",
    "probes/controls.stdout": "d8604ba7a5603765930f3d6bb7782b028cdfba466b7e24e2f59f269070ce8f76",
    "probes/schematic20.stdout": "cbdb84a52174c585410c045e21793b170bbf9ebb0dcef80fd4b75bc209d66d25",
    "probes/controls.stderr": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "probes/schematic20.stderr": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def expand(deck, root):
    return deck.replace(b"$PDK_ROOT", str(root).encode())


def execute(rec, gds, pdk_root, revision):
    """Run both controls once, including recording nonzero engine exits."""
    source = bench.Extraction.read(rec / "networks/worst.json")
    network = source.data
    stream = digest(gds.read_bytes())
    if network["sha256"] != stream or network["mode"] != "address":
        raise ValueError("probe network does not match the supplied stream")
    if revision != bench.PDK_REVISION:
        raise ValueError("probe requires the pinned PDK revision")
    for variant in (bench.PDK_CONFIG["variant"], bench.PDK):
        if (pdk_root / variant / "SOURCES").read_text().strip() != f"open_pdks {revision}":
            raise ValueError(f"{variant} SOURCES does not match the pinned PDK")
    for name in bench.PDK_CONFIG["fleet_checked_model_files"]:
        pinned = pdk_root / bench.PDK_CONFIG["variant"] / "libs.tech/ngspice" / name
        simulated = pdk_root / bench.PDK / "libs.tech/ngspice" / name
        if pinned.read_bytes() != simulated.read_bytes():
            raise ValueError(f"probe model {name} differs from the pinned variant")

    address = ",".join(map(str, network["address"]))
    expected = dict(bench.build_controls(source, address, False) + bench.build_schematic(False, source))
    decks = {name: (rec / "controls" / f"{name}.spice").read_bytes() for name in NAMES}
    for name, deck in decks.items():
        if deck != expected[name].encode():
            raise ValueError(f"{name}: probe deck does not match its extracted network and bench")
    version = subprocess.run(["ngspice", "--version"], check=True, capture_output=True, text=True)
    match = re.search(r"ngspice-([^\s]+)", version.stdout)
    if not match:
        raise ValueError("cannot identify the standalone ngspice version")
    engine = match.group(1)
    manifest = {"schema_version": 2, "ngspice_argv": COMMAND,
                "stream_sha256": stream, "network_sha256": source.sha256,
                "pdk_revision": revision, "pdk_root": str(pdk_root), "ngspice_version": engine, "units": {}}
    (rec / "probes").mkdir()
    for name, deck in decks.items():
        executed = expand(deck, pdk_root)
        run = subprocess.run(COMMAND, input=executed, capture_output=True)
        (rec / "probes" / f"{name}.stdout").write_bytes(run.stdout)
        (rec / "probes" / f"{name}.stderr").write_bytes(run.stderr)
        manifest["units"][name] = {"deck_sha256": digest(deck), "executed_deck_sha256": digest(executed),
                                   "stdout_sha256": digest(run.stdout), "stderr_sha256": digest(run.stderr),
                                   "exit_code": run.returncode}
    (rec / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")


def read(rec, network, revision, missing, *, archive=False):
    """Check every input/output identity before exposing any measurements."""
    path = rec / MANIFEST
    if not path.is_file():
        if not archive or rec.name != LEGACY_RECORD:
            raise ValueError("standalone probes require execution provenance")
        for filename, expected in LEGACY_HASHES.items():
            if digest((rec / filename).read_bytes()) != expected:
                raise ValueError(f"legacy probe archive identity mismatch: {filename}")
        print("Reading the original probe archive without an execution manifest.", file=sys.stderr)
        logs = {name: (0, (rec / "probes" / f"{name}.stdout").read_text(),
                       (rec / "probes" / f"{name}.stderr").read_text(), None) for name in NAMES}
        return "47", logs, None
    manifest_bytes = path.read_bytes()
    manifest = json.loads(manifest_bytes)
    pinned = manifest.get("schema_version") == 2 and manifest.get("ngspice_argv") == COMMAND
    if not pinned and not (archive and rec.name == PRE_PIN_RECORD and digest(manifest_bytes) == PRE_PIN_MANIFEST_SHA):
        raise ValueError("standalone probes require pinned ngspice startup in the execution manifest")
    if (manifest["stream_sha256"] != network["sha256"]
            or manifest["network_sha256"] != digest((rec / "networks/worst.json").read_bytes())
            or manifest["pdk_revision"] != revision or set(manifest["units"]) != set(NAMES)):
        raise ValueError("standalone probe provenance disagrees with the stream, network or PDK")
    logs = {}
    for name in NAMES:
        unit = manifest["units"][name]
        deck = (rec / "controls" / f"{name}.spice").read_bytes()
        for field, content in (("deck_sha256", deck), ("executed_deck_sha256", expand(deck, manifest["pdk_root"]))):
            if unit[field] != digest(content):
                raise ValueError(f"{name}: probe {field} disagrees with executed record")
        try:
            streams = []
            for channel in ("stdout", "stderr"):
                raw = (rec / "probes" / f"{name}.{channel}").read_bytes()
                if unit.get(f"{channel}_sha256") != digest(raw):
                    raise ValueError(f"probe {channel}_sha256 disagrees with executed record")
                streams.append(raw.decode())
            if type(unit.get("exit_code")) is not int:
                raise ValueError("invalid probe exit code")
            stdout, stderr = streams
            logs[name] = (unit["exit_code"], stdout, stderr, deck if pinned else None)
        except OSError as exc:
            missing.append(f"{name}/cannot read {Path(exc.filename).name}: {exc.strerror}")
        except ValueError as exc:
            missing.append(f"{name}/{exc}")
    return manifest["ngspice_version"], logs, digest(manifest_bytes)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record", type=Path)
    ap.add_argument("--gds", required=True, type=Path)
    ap.add_argument("--pdk-root", required=True, type=Path)
    ap.add_argument("--pdk-rev", required=True)
    args = ap.parse_args()
    execute(args.record, args.gds, args.pdk_root.resolve(), args.pdk_rev)


if __name__ == "__main__":
    main()
