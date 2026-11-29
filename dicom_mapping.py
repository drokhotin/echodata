"""Validated, deterministic DICOM SR mapping with traceable source values."""
import math
import re
import pandas as pd


class MappingError(ValueError):
    pass


def warn_or_raise(error, warnings):
    if warnings is None:
        raise error
    message = str(error)
    if message not in warnings:
        warnings.append(message)


def validate_mapping_row(row, code, number, columns, aliases):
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
    if any(f not in columns for f in fields) or ("measurement" not in fields and not wall_motion):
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


def load_mapping(path, *, warnings=None):
    df = pd.read_excel(path, engine="openpyxl").fillna("")
    df.columns = [str(c).replace(".", " ") for c in df.columns]
    required = {"code", "coefficient", "precision", "fields", "Finding Site", "measurement", "Units"}
    missing = required - set(df.columns)
    if missing:
        raise MappingError("Missing mapping columns: " + ", ".join(sorted(missing)))
    aliases = {"".join(w[0] for w in c.split()).upper(): c for c in df.columns if c}
    rows = []
    has_active_rows = False
    for index, raw in df.iterrows():
        row = raw.to_dict()
        code = str(row["code"]).strip().upper()
        if not code or code == "NO":
            continue
        has_active_rows = True
        number = index + 2
        try:
            validate_mapping_row(row, code, number, df.columns, aliases)
        except MappingError as error:
            warn_or_raise(error, warnings)
            continue
        rows.append(row)
    if not has_active_rows:
        raise MappingError("The workbook has no active mapping rows")
    return rows


def convert_observation(row, observation):
    source_units = observation.get("Units", "")
    expected_units = row["Units"]
    if expected_units and source_units != expected_units:
        raise MappingError(
            f"observation units do not match the conversion table "
            f"(SR: {source_units or 'not specified'}, expected: {expected_units})"
        )

    raw = observation.get("Value", "")
    if raw == "" or raw is None:
        if str(row.get("Finding Site", "")).casefold() != "myocardial wall":
            return None
        value = observation.get("Cardiac Wall Motion", "")
        if not value:
            return None
        raw = value
    else:
        try:
            raw = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise MappingError("nonnumeric measurement") from None
        if not math.isfinite(raw):
            raise MappingError("nonfinite measurement")
        value = raw * row["coefficient"]
        if not math.isfinite(value):
            raise MappingError("conversion overflow")
        precision = row["precision"]
        if precision is None:
            precision = 2 - math.trunc(math.log10(abs(value))) if value else 0
        try:
            value = round(value, precision)
        except OverflowError:
            raise MappingError("conversion overflow while rounding") from None
        if precision <= 0:
            value = int(value)

    units = row.get("Output Units")
    if not units:
        units = "cm2" if row["code"] == "RA_AREA" else expected_units if row["coefficient"] == 1 else ""
    candidate = {
        "value": value, "priority": row["priority"], "coefficient": row["coefficient"],
        "source_value": raw, "source_units": source_units, "source_measurement": observation.get("measurement", ""),
        "mapping_row": row["mapping_row"], "units": units,
    }
    if observation.get("Associated Morphology"):
        candidate["morphology"] = observation["Associated Morphology"]
    return candidate


def dicom_to_echo(observations, metadata, file_path, *, warnings=None):
    """Map an SR. When warnings are collected, skip individual invalid rows or measurements."""
    candidates = {}
    for row in load_mapping(file_path, warnings=warnings):
        for observation in observations:
            if not all(observation.get(f, "") == row[f] for f in row["match_fields"]):
                continue
            try:
                candidate = convert_observation(row, observation)
            except MappingError as error:
                warn_or_raise(MappingError(f"Row {row['mapping_row']} ({row['code']}): {error}"), warnings)
                continue
            if candidate is not None:
                candidates.setdefault(row["code"], []).append(candidate)
    values = {}
    for code, options in candidates.items():
        best = max(o["priority"] for o in options)
        winners = [o for o in options if o["priority"] == best]
        first = winners[0]
        if any((o["value"], o["units"]) != (first["value"], first["units"]) for o in winners[1:]):
            warn_or_raise(MappingError(
                f"{code}: conflicting measurements at priority {best}; set explicit priorities or narrow the matching fields"
            ), warnings)
            continue
        values[code] = first
    echo = {"_" + str(k).upper(): str(v) for k, v in metadata.items()}
    echo.update({k: v["value"] for k, v in values.items()})
    return echo, values
