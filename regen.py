import json
import re
from datetime import time
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "timetable1.xlsx"
OUTPUT = ROOT / "data.json"

EXCLUDED_SHEETS = {
    "2ND ECE",
    "2ND YEAR ECE ENC",
    "3RD ECE",
    "4TH ECE",
    "4TH YEAR B",
    "DLIT",
    "PG TIME TABLE",
    "PG TIME TABLE 1",
    "PG TIME TABLE1",
}

TIME_VALUES = [
    "8:00am",
    "8:50am",
    "9:40am",
    "10:30am",
    "11:20am",
    "12:10pm",
    "1:00pm",
    "1:50pm",
    "2:40pm",
    "3:30pm",
    "4:20pm",
    "5:10pm",
    "6:00pm",
    "6:50pm",
]

DAY_NAMES = ["Timings", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
TIME_RE = re.compile(r"(?i)\b\d{1,2}:\d{2}\s*(?:AM|PM)?")
COURSE_RE = re.compile(r"[A-Z]{2,4}\d{2,4}|[A-Z]{5,7}\d{1,3}")
SUFFIX_RE = re.compile(r"(?<![A-Z])([A-Z]{2,4}\d{2,4}|[A-Z]{5,7}\d{1,3})\s?([LTP])(?:\s|$)")


def flat_grid(ws):
    grid = [[None] * ws.max_column for _ in range(ws.max_row)]
    for row in ws.iter_rows():
        for cell in row:
            grid[cell.row - 1][cell.column - 1] = cell.value

    for merged in ws.merged_cells.ranges:
        value = ws.cell(merged.min_row, merged.min_col).value
        for row in range(merged.min_row, merged.max_row + 1):
            for col in range(merged.min_col, merged.max_col + 1):
                grid[row - 1][col - 1] = value
    return grid


def normalize_time(value):
    if isinstance(value, time):
        if value.hour >= 12:
            return f"{value.hour}:{value.minute:02d}pm"
        return f"{value.hour}:{value.minute:02d}am"
    if not isinstance(value, str):
        return None
    match = TIME_RE.search(value)
    if not match:
        return None
    text = match.group(0).replace(" ", "").lower()
    match = re.match(r"(\d{1,2}):(\d{2})(am|pm)?", text)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    suffix = match.group(3)
    if suffix:
        return f"{hour}:{minute:02d}{suffix}"
    if hour < 8:
        return f"{hour}:{minute:02d}pm"
    return f"{hour}:{minute:02d}am"


def extract(raw, subject_map):
    if not raw or not raw.strip():
        return {"course": "", "color": "success"}

    trimmed = " ".join(raw.split())
    codes = COURSE_RE.findall(trimmed)
    suffix_match = SUFFIX_RE.search(trimmed)
    is_elective = "/" in trimmed and len(codes) > 1

    if is_elective:
        color = "info"
    elif suffix_match:
        color = {"L": "danger", "T": "primary", "P": "warning"}[suffix_match.group(2)]
    elif "LAB" in trimmed.upper():
        color = "warning"
    else:
        color = ""

    if not codes:
        return {"course": trimmed, "color": color}

    parts = []
    first_idx = trimmed.find(codes[0])
    if first_idx > 0:
        before = trimmed[:first_idx].strip()
        if before:
            parts.append(before)

    for code in codes:
        parts.append(subject_map.get(code, code))

    if suffix_match:
        parts.append(suffix_match.group(2))

    code_positions = list(COURSE_RE.finditer(trimmed))
    if code_positions:
        rest = trimmed[code_positions[-1].end():]
        if rest.startswith(" "):
            rest = rest[1:]
        if rest and rest[0] in "LTP":
            if len(rest) == 1 or rest[1].isspace():
                rest = rest[1:].strip()
        rest = rest.strip()
        if rest:
            parts.append(rest)

    return {"course": " ".join(parts), "color": color}


def is_class_name(value):
    if not isinstance(value, str):
        return False
    value = value.strip()
    if not value:
        return False
    if value.lower() in {"day", "days", "hours", "hour", "sr no", "sr.no", "practical", "tutorial", "lecture", "timings", "time"}:
        return False
    return bool(re.match(r"^\d[A-Z0-9](?:[A-Z0-9][A-Z0-9 -]*)?$", value)) and bool(re.search(r"[A-Z]\d*$", value))


with open(ROOT / "subjects.json", "r", encoding="utf-8") as f:
    subject_entries = json.load(f)
subject_map = {
    code: entry.get("name", code)
    for code, entry in subject_entries.items()
}

workbook = load_workbook(SOURCE, data_only=True)
data = {}

for sheet_name in workbook.sheetnames:
    if sheet_name in EXCLUDED_SHEETS:
        continue

    ws = workbook[sheet_name]
    grid = flat_grid(ws)
    header_row = None
    day_col = None
    time_col = None

    candidates = []
    for r in range(len(grid)):
        row_day_cols = [
            c for c, value in enumerate(grid[r])
            if isinstance(value, str) and value.strip().lower() in {"day", "days"}
        ]
        row_time_cols = [
            c for c, value in enumerate(grid[r])
            if isinstance(value, str) and value.strip().lower() in {"hours", "hour", "timings", "timing", "time"}
        ]
        for dc in row_day_cols:
            for tc in row_time_cols:
                if dc < 20 and tc < 20:
                    candidates.append((r, dc, tc))

    if candidates:
        header_row, day_col, time_col = candidates[0]

    if header_row is None:
        continue
    if time_col is None:
        time_col = (day_col or 0) + 1
    if day_col is None:
        day_col = 0

    class_columns = {}
    for c, value in enumerate(grid[header_row]):
        if is_class_name(value):
            class_columns[c] = value.strip()

    time_rows = []
    for r in range(header_row + 1, len(grid)):
        if time_col < len(grid[r]):
            normalized = normalize_time(grid[r][time_col])
            if normalized:
                time_rows.append(r)

    if not class_columns or not time_rows:
        print("DEBUG NO DATA", sheet_name, "header", header_row, "day", day_col, "time", time_col, "classes", len(class_columns), "times", len(time_rows))
        continue

    slot_rows = time_rows[:]
    class_data = {}

    for class_col, class_name in class_columns.items():
        day_data = [[{"course": "", "color": "success"} for _ in range(14)] for _ in range(5)]

        for slot_index, row_index in enumerate(slot_rows):
            day_index = slot_index // 14
            slot_index_in_day = slot_index % 14
            if day_index >= 5:
                break

            combined = []
            for sub_row in (row_index, row_index + 1):
                if sub_row < len(grid) and class_col < len(grid[sub_row]):
                    value = grid[sub_row][class_col]
                    if isinstance(value, str) and value.strip():
                        text = " ".join(value.split())
                        if text not in combined:
                            combined.append(text)
            day_data[day_index][slot_index_in_day] = extract(" ".join(combined), subject_map)

        result = [{"course": name, "color": "dark"} for name in DAY_NAMES]
        table = [result]
        for slot_index, time_value in enumerate(TIME_VALUES):
            row = [{"course": time_value, "color": "dark"}]
            for day_index in range(5):
                row.append(day_data[day_index][slot_index])
            table.append(row)
        class_data[class_name] = table

    if class_data:
        data[sheet_name.strip()] = class_data

with open(OUTPUT, "w", encoding="utf-8") as f:
    json.dump(data, f, indent="\t", ensure_ascii=False)
