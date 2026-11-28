"""Validated, deterministic DICOM SR mapping with traceable source values."""
import math
import re
import pandas as pd


class MappingError(ValueError):
    pass


def load_mapping(path):
    df = pd.read_excel(path, engine="openpyxl").fillna("")
    df.columns = [str(c).replace(".", " ") for c in df.columns]
    required = {"code", "coefficient", "precision", "fields", "Finding Site", "measurement", "Units"}
    missing = required - set(df.columns)
    if missing:
        raise MappingError("Missing mapping columns: " + ", ".join(sorted(missing)))
    aliases = {"".join(w[0] for w in c.split()).upper(): c for c in df.columns if c}
    rows = []
    for index, raw in df.iterrows():
        row = raw.to_dict()
        code = str(row["code"]).strip().upper()
        if not code or code == "NO":
            continue
        number = index + 2
        def fail(message):
            raise MappingError(f"Row {number} ({code}): {message}")
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", code):
            fail("invalid field code")
        try:
            coefficient = float(row["coefficient"]) if row["coefficient"] != "" else 1.0
            precision = float(row["precision"]) if row["precision"] != "" else None
            priority = float(row.get("priority", "")) if row.get("priority", "") != "" else 0.0
        except (TypeError, ValueError):
            fail("coefficient, precision and priority must be numbers")
        if not math.isfinite(coefficient) or coefficient <= 0:
            fail("coefficient must be positive and finite")
        if precision is not None and (not math.isfinite(precision) or not precision.is_integer() or not 0 <= precision <= 8):
            fail("precision must be an integer between 0 and 8 decimal places")
        if not math.isfinite(priority) or not priority.is_integer():
            fail("priority must be a finite integer")
        fields = [aliases.get(f.strip().upper(), f.strip()) for f in str(row["fields"] or "FS, M").split(",")]
        wall_motion = str(row.get('Finding Site', '')).casefold() == 'myocardial wall'
        if any(f not in df.columns for f in fields) or ("measurement" not in fields and not wall_motion):
            fail("matching fields must exist and include measurement (M), or identify a myocardial wall segment")
        if wall_motion and ('Wall Segment' not in fields or not row.get('Wall Segment')):
            fail('wall motion mappings must identify a wall segment')
        if row.get('measurement', '') == '' and not wall_motion:
            fail("measurement must not be empty")
        # The RA area form uses cm². Prevent the observed 41.78 × 3 regression.
        if code == "RA_AREA":
            expected = {"cm2": 1.0, "cm²": 1.0, "mm2": 0.01, "mm²": 0.01, "m2": 10000.0}.get(str(row["Units"]))
            if expected is None or not math.isclose(coefficient, expected):
                fail("RA_AREA must convert to cm²: cm2 × 1, mm2 × 0.01, or m2 × 10000. Put selection order in priority, not coefficient.")
        row.update(code=code, coefficient=coefficient, precision=None if precision is None else int(precision),
                   priority=int(priority), match_fields=fields, mapping_row=number)
        rows.append(row)
    if not rows:
        raise MappingError("The workbook has no active mapping rows")
    return rows


def dicom_to_echo(observations, metadata, file_path):
    candidates = {}
    for row in load_mapping(file_path):
        for observation in observations:
            if not all(observation.get(f, "") == row[f] for f in row["match_fields"]):
                continue
            # Units must match as well, even when omitted from the legacy fields column.
            if row["Units"] and observation.get("Units", "") != row["Units"]:
                raise MappingError(f"Row {row['mapping_row']} ({row['code']}): observation units do not match the conversion table")
            raw = observation.get("Value", "")
            if raw == "" or raw is None:
                if str(row.get("Finding Site", '')).casefold() != "myocardial wall":
                    continue
                value = observation.get("Cardiac Wall Motion", "")
                if not value:
                    continue
                raw = value
            else:
                try:
                    raw = float(raw)
                except (TypeError, ValueError):
                    raise MappingError(f"{row['code']}: nonnumeric measurement") from None
                if not math.isfinite(raw):
                    raise MappingError(f"{row['code']}: nonfinite measurement")
                value = raw * row["coefficient"]
                if not math.isfinite(value):
                    raise MappingError(f"{row['code']}: conversion overflow")
                precision = row["precision"]
                if precision is None:
                    precision = 2 - math.trunc(math.log10(abs(value))) if value else 0
                value = round(value, precision)
                if precision <= 0:
                    value = int(value)
            candidate = {
                "value": value, "priority": row["priority"], "coefficient": row["coefficient"],
                "source_value": raw, "source_units": observation.get("Units", ""),
                "source_measurement": observation.get("measurement", ""), "mapping_row": row["mapping_row"],
                "units": row.get("Output Units") or ("cm2" if row["code"] == "RA_AREA" else row["Units"] if row["coefficient"] == 1 else ""),
            }
            if observation.get("Associated Morphology"):
                candidate["morphology"] = observation["Associated Morphology"]
            candidates.setdefault(row["code"], []).append(candidate)
    values = {}
    for code, options in candidates.items():
        best = max(o["priority"] for o in options)
        winners = [o for o in options if o["priority"] == best]
        first = winners[0]
        if any((o["value"], o["units"]) != (first["value"], first["units"]) for o in winners[1:]):
            raise MappingError(f"{code}: conflicting measurements at priority {best}; set explicit priorities or narrow the matching fields")
        values[code] = first
    echo = {"_" + str(k).upper(): str(v) for k, v in metadata.items()}
    echo.update({k: v["value"] for k, v in values.items()})
    return echo, values
