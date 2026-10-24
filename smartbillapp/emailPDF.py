from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, HRFlowable, Frame, PageTemplate
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from io import BytesIO
from reportlab.lib.enums import TA_RIGHT, TA_CENTER
from reportlab.lib.styles import ParagraphStyle

def generate_pdf(company_name, current_date, co_code, publish_month, publish_year, address_line_1, address_line_2, transactions, total_charged, logo_path):
    buffer = BytesIO()

    # Define document layout
    doc = SimpleDocTemplate(buffer, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40)

    styles = getSampleStyleSheet()
    elements = []

    # Add Logo
    logo = Image(logo_path, width=50, height=25)
    logo.hAlign = 'LEFT'
    elements.append(logo)
    elements.append(Spacer(1, 12))

    # Right-aligned style
    right_aligned_style = ParagraphStyle(
        name='RightAligned',
        parent=styles['Normal'],
        alignment=TA_RIGHT
    )

    # Header Section
    elements.append(Paragraph(f"<b>Date:</b> {current_date}", right_aligned_style))
    elements.append(Paragraph(f"<b>Ref:</b> AT/{co_code}/{publish_month}/{publish_year}", right_aligned_style))
    elements.append(Spacer(1, 12))

    # Address Section
    elements.append(Paragraph("To,", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph("The Manager,", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph(f"{company_name}", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph(f"Address Line 1: {address_line_1}", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph(f"Address Line 2: {address_line_2}", styles['Normal']))
    elements.append(Spacer(1, 12))

    # Subject
    elements.append(Paragraph(f"<b>Subject:</b> AT Commission Charges Invoice for The Month of '{publish_month}'", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph(f"Following are the details of Commission Charges for the Services Rendered during the month of '{publish_month}/{publish_year}'.", styles['Normal']))
    elements.append(Spacer(1, 12))

    # Define table headers
    header_style = ParagraphStyle(
        'HeaderStyle',
        parent=styles['Normal'],
        fontSize=9,
        textColor=colors.whitesmoke,
        alignment=TA_CENTER,
        spaceAfter=4,
    )

    headers = [
        Paragraph("S.No", header_style),
        Paragraph("Transaction Type", header_style),
        Paragraph("Total Transactions", header_style),
        Paragraph("AT Commission Charged", header_style),
        Paragraph("FED Charged", header_style),
        Paragraph("Total Charged", header_style)
    ]

    # Transactions Table
    data = [headers]

    for index, row in enumerate(transactions, start=1):
        data.append([
            str(index),
            row["payment_mode"],
            str(row["total_transactions"]),
            f"{row['commission_charged']:.2f}",
            f"{row['fed_charged']:.2f}",
            f"{row['total_charged']:.2f}"
        ])
    data.append(["", "", "", "", "Total", f"{total_charged:.2f}"])

    # Define column widths
    col_widths = [40, 100, 80, 90, 80, 80]
    table = Table(data, colWidths=col_widths, repeatRows=1)

    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.black),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, 0), 6),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        ('TOPPADDING', (0, 1), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))

    elements.append(table)
    elements.append(Spacer(1, 12))

    # Footer Section
    elements.append(Paragraph("You are requested to please arrange payment within three working days. In case of no response, the amount will be recovered from your account.", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph("An early response is highly appreciated!", styles['Normal']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph("<b>This is a computer-generated invoice and does not require signature.</b>", styles['Normal']))
    elements.append(Spacer(1, 12))

    # Move the footer to the very bottom
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.grey)
        canvas.setLineWidth(0.5)
        canvas.line(40, 50, 570, 50)  # Draw a line at the bottom

        footer_text = """Smart Bill, England, United Kingdom
        P: +92 (310) 2270679   Email: inimrasyed@gmail.com"""

        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.grey)
        text_object = canvas.beginText(40, 35)
        for line in footer_text.split("\n"):
            text_object.textLine(line.strip())

        canvas.drawText(text_object)
        canvas.restoreState()

    # Apply footer to the document
    doc.build(elements, onFirstPage=footer, onLaterPages=footer)

    pdf = buffer.getvalue()
    buffer.close()
    return pdf