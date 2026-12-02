"""The PDX loader on a synthetic workbook: finds the sheet by name, drops and counts unusable rows, averages same-day values."""
import zipfile

from backend.python.compute.clinical_validation.calibration import pdx_loader as P

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def _workbook(path, rows):
    strings = []

    def cell(col, r, v):
        if isinstance(v, str):
            strings.append(v)
            return f'<c r="{col}{r}" t="s"><v>{len(strings) - 1}</v></c>'
        return "" if v is None else f'<c r="{col}{r}"><v>{v}</v></c>'

    body = "".join(f'<row r="{r}">' + "".join(cell(col, r, v) for col, v in zip("ABCDEFGH", row)) + "</row>"
                   for r, row in enumerate([list(P.COLUMNS)] + rows, start=1))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {NS} {REL}><sheets><sheet name="other" r:id="rId1"/>'
                                      f'<sheet name="{P.SHEET}" r:id="rId2"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {NS}><sheetData/></worksheet>")
        z.writestr("xl/worksheets/sheet2.xml", f"<worksheet {NS}><sheetData>{body}</sheetData></worksheet>")
        z.writestr("xl/sharedStrings.xml", f"<sst {NS}>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
    return path


def test_loader_reads_the_named_sheet_and_counts_what_it_drops(tmp_path):
    rows = [["X-1", "BRCA", "untreated", 100, 20, 0, 0, 0], ["X-1", "BRCA", "untreated", 150, 20, 3, 50, 0],
            ["X-1", "BRCA", "untreated", 170, 20, 3, 70, 0], ["X-1", None, "untreated", 300, 20, 7, 0, 0],
            ["X-2", "CRC", "BYL719 + binimetinib", 90, 21, 0, 0, 0]]
    series, report = P.load_pdx_series(_workbook(tmp_path / "w.xlsx", rows), verify_hash=False)
    assert report["missing_tumor_type_rows"] == 1 and report["same_day_duplicates"] == 1
    assert report["series"] == 2 and report["models"] == 2
    first = next(s for s in series if s.model == "X-1")
    assert first.days == [0.0, 3.0] and first.volumes_mm3 == [100.0, 160.0]
    assert first.key == "X-1@untreated"
    assert (tmp_path / "w.pct_raw.csv").exists()
