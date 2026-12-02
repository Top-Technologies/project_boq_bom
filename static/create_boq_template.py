import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter
from pathlib import Path

OUT_PATHS = [
    Path(__file__).resolve().parent / 'Sample_BOQ_Import_Template.xlsx',
    Path(r'C:\Users\top tech\Desktop\Sample_BOQ_Import_Template.xlsx'),
]

header_font = Font(name='Calibri', bold=True, size=11)
title_font = Font(name='Calibri', bold=True, size=14)
thin = Border(
    left=Side(style='thin'),
    right=Side(style='thin'),
    top=Side(style='thin'),
    bottom=Side(style='thin'),
)
header_fill = PatternFill('solid', fgColor='D9E2F3')
section_fill = PatternFill('solid', fgColor='FFF2CC')
wrap = Alignment(wrap_text=True, vertical='center')


def style_header(ws, row, cols):
    for col in range(1, cols + 1):
        cell = ws.cell(row, col)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = thin
        cell.alignment = Alignment(
            wrap_text=True, vertical='center', horizontal='center'
        )


wb = openpyxl.Workbook()

# ---- Summary of Bills ----
ws = wb.active
ws.title = 'Summary of Bills'
ws['A1'] = 'BILL NO'
ws['B1'] = 'DESCRIPTION'
ws['C1'] = 'Total Amount (Foreign)'
ws['D1'] = 'Total Amount (ETB)'
style_header(ws, 1, 4)

summaries = [
    (1, 'Well Field Mechanical Equipment BH'),
    (2, 'Power and control cables'),
    (3, 'Diesel Generating Plants'),
    (4, 'Disinfection Equipment at Reservoirs'),
    (5, 'Lifting Equipment'),
    (6, 'Tools, Workshop and Laboratory Equipment'),
    (7, 'Erection, Testing, Commissioning and other incidental services'),
]
for row_idx, (bill, desc) in enumerate(summaries, start=2):
    for col, value in enumerate((bill, desc, None, None), start=1):
        cell = ws.cell(row_idx, col, value)
        cell.border = thin

ws.column_dimensions['A'].width = 12
ws.column_dimensions['B'].width = 55
ws.column_dimensions['C'].width = 22
ws.column_dimensions['D'].width = 20

# ---- Tender BOQ ----
boq = wb.create_sheet('Tender BOQ')
headers = [
    'Item',
    'Item Description',
    'Unit',
    'Contract Qty',
    'Unit Rate (Foreign)',
    'Total Amount (Foreign)',
    'Unit Rate (ETB)',
    'Total Amount (ETB)',
    'Executed Qty',
    'Executed Amount (Foreign)',
    'Executed Amount (ETB)',
]
for col, header in enumerate(headers, start=1):
    boq.cell(1, col, header)
style_header(boq, 1, 11)
boq.row_dimensions[1].height = 35

boq.cell(2, 2, 'BILL 1-SUPPLY OF PLANT, WELL FIELD')
boq.cell(2, 2).fill = section_fill
boq.cell(2, 2).font = Font(bold=True)

sample_rows = [
    (
        '1.1',
        'Electric submersible pump complete with accessories',
        'Set',
        1,
        1000,
        '=D3*E3',
        50000,
        '=D3*G3',
        0,
        None,
        None,
    ),
    (
        '1.2',
        'GS Flange 8", PN25',
        'Pcs',
        1,
        50,
        '=D4*E4',
        2500,
        '=D4*G4',
        0,
        None,
        None,
    ),
    (
        '1.3',
        'GS Wellhead with flanges and accessories',
        'Pcs',
        1,
        200,
        '=D5*E5',
        10000,
        '=D5*G5',
        0,
        None,
        None,
    ),
]
for row_idx, row in enumerate(sample_rows, start=3):
    for col, value in enumerate(row, start=1):
        cell = boq.cell(row_idx, col, value)
        cell.border = thin
        cell.alignment = wrap

boq.cell(6, 2, 'Total Cost Carried to Summary')
boq.cell(6, 6, '=SUM(F3:F5)')
boq.cell(6, 8, '=SUM(H3:H5)')

boq.cell(7, 1, 'BILL 2-SUPPLY OF PLANT, POWER CABLE')
boq.cell(7, 1).fill = section_fill
boq.cell(7, 1).font = Font(bold=True)

row8 = (
    '2.1',
    'PVC insulated cable 3x70+35mm2',
    'm',
    20,
    15,
    '=D8*E8',
    800,
    '=D8*G8',
    0,
    None,
    None,
)
for col, value in enumerate(row8, start=1):
    cell = boq.cell(8, col, value)
    cell.border = thin

widths = [12, 55, 10, 14, 18, 22, 16, 20, 14, 24, 22]
for idx, width in enumerate(widths, start=1):
    boq.column_dimensions[get_column_letter(idx)].width = width

# ---- README ----
note = wb.create_sheet('README')
note['A1'] = 'BOQ Import Template - How to use'
note['A1'].font = title_font
notes = [
    '',
    'Required sheets:',
    '1) Summary of Bills - one row per bill (Bill No + Description). Amounts can be blank; Odoo calculates from BOQ lines.',
    '2) Tender BOQ - line items under each bill.',
    '',
    'Accepted sheet name aliases: summary, Summary Sheet, BOQ, Tender BOQ, etc.',
    '',
    'Tender BOQ columns (in order):',
    'A Item - e.g. 1.1, 1.2, 2.1 (enter as TEXT to keep 1.10 different from 1.1)',
    'B Item Description',
    'C Unit - e.g. Pcs, m, Set',
    'D Contract Qty',
    'E Unit Rate (Foreign)',
    'F Total Amount (Foreign) = Qty x Unit Rate Foreign',
    'G Unit Rate (ETB) - optional in Excel; Odoo usually computes ETB from BOM',
    'H Total Amount (ETB) - optional',
    'I Executed Qty - imported; executed amounts are calculated in Odoo',
    'J Executed Amount (Foreign) - ignored on import (computed in Odoo)',
    'K Executed Amount (ETB) - ignored on import (computed in Odoo)',
    '',
    'Bill section headers:',
    '- Put a row starting with BILL (e.g. BILL 1-...) in column A or B before that bill items.',
    '- Skip total rows like Total Cost Carried to Summary.',
    '',
    'In Odoo: open Project -> Import BOQ Excel -> upload this file.',
]
for idx, line in enumerate(notes, start=2):
    note.cell(idx, 1, line)
note.column_dimensions['A'].width = 110

for path in OUT_PATHS:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    print(path)
