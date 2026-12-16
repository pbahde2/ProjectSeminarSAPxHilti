"""Write the 20 synthetic v2 cases (deterministic, no randomness).

Same case IDs, packaging values and order types as the first version, so both versions stay
balanced over the four gateway combinations. Standard orders contain one tool. Component
orders contain two to four components of one tool system that are sent in together.

Run from the repository root:  python cases/generate_cases.py
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

CUSTOMERS = {
    "werkstatt": ("C-100231", "Werkstatt Huber GmbH", "Industriestr. 12, 86899 Landsberg"),
    "betrieb": ("C-100458", "Betriebstechnik Maier KG", "Am Hafen 3, 28217 Bremen"),
    "technik": ("C-100577", "Technik Schulz AG", "Ringstr. 40, 70173 Stuttgart"),
    "lager": ("C-100692", "Lagerlogistik Wolf GmbH", "Gewerbepark 7, 90411 Nuernberg"),
    "service": ("C-100803", "Service Becker OHG", "Bahnhofstr. 21, 50667 Koeln"),
    "disposition": ("C-100915", "Bau Disposition Klein GmbH", "Kanalweg 5, 04109 Leipzig"),
    "buero": ("C-101024", "Ingenieurbuero Fischer", "Marktplatz 2, 79098 Freiburg"),
}

# (case number, mailbox, packaging, order type, items as (material, serial, fault))
CASES = [
    (1, "werkstatt", "none", "standard", [("dust extractor", "DE-41027", "intermittent shutdown")]),
    (
        2,
        "betrieb",
        "long_box",
        "standard",
        [("tower light", "TL-20981", "power loss at extension")],
    ),
    (
        3,
        "technik",
        "none",
        "component",
        [
            ("led head", "LH-55102", "flicker"),
            ("tower light mast", "TM-55103", "no fault reported, part of the set"),
        ],
    ),
    (
        4,
        "lager",
        "standard_box",
        "component",
        [
            ("suction motor", "SM-61840", "bearing noise"),
            ("filter housing", "FH-61841", "cracked latch"),
            ("hose set", "HS-61842", "no fault reported, part of the set"),
        ],
    ),
    (
        5,
        "service",
        "none",
        "component",
        [
            ("suction motor", "SM-62011", "no start"),
            ("control board", "CB-62012", "burnt connector"),
        ],
    ),
    (6, "lager", "none", "standard", [("tower light", "TL-21455", "mast jammed")]),
    (
        7,
        "disposition",
        "padded_box",
        "component",
        [
            ("led head", "LH-56230", "output dim"),
            ("battery pack", "BP-56231", "does not charge"),
            ("charger", "CH-56232", "no fault reported, part of the set"),
        ],
    ),
    (8, "werkstatt", "large_box", "standard", [("dust extractor", "DE-41388", "low suction")]),
    (9, "buero", "padded_box", "standard", [("rotating laser", "RL-73009", "leveling timeout")]),
    (
        10,
        "technik",
        "none",
        "component",
        [
            ("rotary head", "RH-74450", "rotation stall"),
            ("laser receiver", "LR-74451", "no signal"),
        ],
    ),
    (
        11,
        "service",
        "padded_box",
        "component",
        [
            ("rotary head", "RH-74702", "speed unstable"),
            ("laser receiver", "LR-74703", "display blank"),
            ("tripod adapter", "TA-74704", "bent thread"),
            ("remote control", "RC-74705", "no fault reported, part of the set"),
        ],
    ),
    (12, "lager", "none", "standard", [("rotating laser", "RL-73150", "calibration drift")]),
    (
        13,
        "technik",
        "large_box",
        "component",
        [
            ("fan module", "FM-80310", "vibration"),
            ("air cleaner housing", "AH-80311", "broken hinge"),
        ],
    ),
    (14, "disposition", "none", "standard", [("air cleaner", "AC-81020", "filter sensor error")]),
    (15, "service", "large_box", "standard", [("air cleaner", "AC-81277", "airflow reduced")]),
    (
        16,
        "werkstatt",
        "none",
        "component",
        [
            ("fan module", "FM-80544", "bearing noise"),
            ("filter cassette", "FC-80545", "seal damaged"),
            ("power cord", "PC-80546", "insulation damaged"),
        ],
    ),
    (17, "technik", "none", "standard", [("concrete scanner", "CS-90118", "scan interrupted")]),
    (
        18,
        "lager",
        "padded_box",
        "component",
        [
            ("display module", "DM-91403", "touch unresponsive"),
            ("scanner sensor unit", "SU-91404", "no fault reported, part of the set"),
        ],
    ),
    (
        19,
        "buero",
        "none",
        "component",
        [
            ("display module", "DM-91620", "backlight failure"),
            ("scanner sensor unit", "SU-91621", "intermittent readings"),
            ("battery pack", "BP-91622", "swollen cell"),
        ],
    ),
    (
        20,
        "disposition",
        "standard_box",
        "standard",
        [("concrete scanner", "CS-90377", "position error")],
    ),
]


def build(number, mailbox, packaging, order_type, items) -> dict:
    customer_number, name, ship_to = CUSTOMERS[mailbox]
    return {
        "case_id": f"REPAIR-{number:03d}",
        "customer": {
            "customer_number": customer_number,
            "name": name,
            "email": f"{mailbox}@example.org",
            "ship_to": ship_to,
        },
        "packaging": packaging,
        "order_type": order_type,
        "items": [
            {"material": material, "serial_number": serial, "fault": fault}
            for material, serial, fault in items
        ],
    }


if __name__ == "__main__":
    for spec in CASES:
        case = build(*spec)
        path = HERE / f"{case['case_id'][-3:]}.json"
        path.write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(CASES)} cases to {HERE}")
