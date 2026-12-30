"""Typed Excel reports from the same rows used for CSV exports."""

from decimal import Decimal
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


NUMBERS = {'price', 'previous_price', 'price_change', 'price_change_pct'}
INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
WIDTHS = {'shop': 18, 'product_id': 22, 'name': 34, 'captured_at': 32,
          'comparison_at': 32, 'price': 14, 'currency': 12, 'stock_status': 19,
          'previous_price': 17, 'price_change': 17, 'price_change_pct': 20,
          'listing_status': 19, 'stock_change': 32, 'reason': 44, 'raw_text': 62}


def excel_text(value):
    text = INVALID_XML.sub('\ufffd', str(value))
    encoded = text.encode('utf-16-le')
    if len(encoded) > 32767 * 2:
        suffix = ' [truncated; see CSV]'
        text = encoded[:(32767-len(suffix))*2].decode('utf-16-le', errors='ignore') + suffix
    return text


def _sheet(ws, rows, fields, price_format='0.00'):
    ws.append(fields)
    for cell in ws[1]:
        cell.font = Font(name='Calibri', bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='24435C')
        cell.alignment = Alignment(vertical='center')
    ws.row_dimensions[1].height = 23
    for row_number, row in enumerate(rows, 2):
        for column, key in enumerate(fields, 1):
            value = row.get(key)
            cell = ws.cell(row_number, column)
            if value is None or value == '':
                continue
            if key in NUMBERS:
                number = Decimal(str(value))
                cell.value = number / 100 if key == 'price_change_pct' else number
                cell.number_format = '0.00%' if key == 'price_change_pct' else price_format
            else:
                # Never turn scraped strings, IDs, or raw HTML into formulas.
                cell.value = excel_text(value)
                cell.data_type = 's'
                cell.number_format = '@'
    for idx, field in enumerate(fields, 1):
        ws.column_dimensions[get_column_letter(idx)].width = WIDTHS.get(field, 20)
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions


def write_excel(path, rows, fields, rejects, reject_fields,
                sheet_titles=('Price changes', 'Rejected records'), price_format='0.00'):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    changes = wb.active
    changes.title = sheet_titles[0]
    _sheet(changes, rows, fields, price_format)
    _sheet(wb.create_sheet(sheet_titles[1]), rejects, reject_fields, price_format)
    # A failed save must not overwrite an existing valid workbook.
    with NamedTemporaryFile(dir=path.parent, suffix='.xlsx', delete=False) as handle:
        temp = Path(handle.name)
    try:
        wb.save(temp)
        os.replace(temp, path)
    finally:
        wb.close()
        temp.unlink(missing_ok=True)
