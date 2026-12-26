"""Pinned extraction and calibration values for the routed program-current bench."""

COEFFICIENTS_OHM = {
    "nom": {"sheet_m1_m4": 0.090, "sheet_m5": 0.040, "via": 4.5,
            "pdiff": 5.2, "ndiff": 6.3, "poly": 8.0},
    "high": {"sheet_m1_m4": 0.104, "sheet_m5": 0.049, "via": 15.0,
             "pdiff": 15.0, "ndiff": 15.0, "poly": 15.0},
}

# The one address (row, physical column) whose fixed controls may support a
# published A2 result. Controls run elsewhere are diagnostics only.
REFERENCE_ADDRESS = (31, 7)
TARGET_MA = 10.0
SCHEMATIC_RECORD_MA = 10.8722  # sim/corner-verification 20261123T205019Z-f6eeac7
SCHEMATIC_TOLERANCE_MA = 0.01


def calibration_errors(schematic, undersized_currents):
    """Check available observations. Coverage checks handle absent cases."""
    errors = []
    lower = SCHEMATIC_RECORD_MA - SCHEMATIC_TOLERANCE_MA
    upper = SCHEMATIC_RECORD_MA + SCHEMATIC_TOLERANCE_MA
    if schematic is not None and not lower <= schematic <= upper:
        errors.append(f"schematic20/20 Ω route {schematic} mA outside "
                      f"{SCHEMATIC_RECORD_MA} ± {SCHEMATIC_TOLERANCE_MA} mA")
    for pair, current in undersized_currents.items():
        if current >= TARGET_MA:
            errors.append(f"controls/{pair}_local_w4: 4 µm select must draw less than {TARGET_MA} mA")
    return errors


if __name__ == "__main__":
    print(*REFERENCE_ADDRESS)  # read by run.sh
