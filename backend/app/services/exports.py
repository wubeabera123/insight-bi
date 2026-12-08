"""Exports: an answer or the whole dashboard as Excel, PDF or PowerPoint.

Data is re-read when exporting (rows are never stored), with the person's column
permissions, like everywhere else. Charts are chosen by the same rules as the web app
(frontend/src/components/result-chart.tsx -> chart_spec here), so a file looks like the
screen: native, editable charts in Excel and PowerPoint, drawn charts in PDF.
"""

import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.executor import QueryExecutionError, execute_readonly
from app.ai.language import ETHIOPIC
from app.ai.sql_guard import UnsafeSQLError, validate_sql
from app.core.config import get_settings
from app.models import Dataset, Membership, QueryLog
from app.services.access import org_restrictions
from app.services.dashboard import TileError, list_tiles, run_tile

FORMATS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
SERIES_COLORS = ["2A78D6", "EB6834", "1BAF7A"]  # the app's chart palette (light theme)
PDF_MAX_ROWS = 100
PPT_MAX_ROWS = 12
PPT_MAX_COLUMNS = 8
MAX_BARS, MAX_POINTS = 30, 400
TIME_NAME = re.compile(r"(date|month|year|week|day|quarter|period|time)", re.IGNORECASE)
ISO_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")


class ExportError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Section:
    """One answer or tile: a sheet in Excel, a part of the PDF, slides in PowerPoint."""

    title: str
    question: str | None = None
    explanation: str | None = None
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    truncated: bool = False
    error: str | None = None


@dataclass
class Chart:
    kind: str  # "stat" | "bar" | "line"
    labels: list[str] = field(default_factory=list)  # x-axis (bar/line) or stat labels
    series: list[tuple[str, list[float]]] = field(default_factory=list)  # (name, values)
    label_column: int | None = None
    series_columns: list[int] = field(default_factory=list)
    context: str | None = None  # stat: the row's text, e.g. "Bole"


# ---------- values ----------

def clean(value: Any) -> Any:
    """Database values -> plain Python values every writer accepts."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() and abs(value) < 2**53 else float(value)
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)  # Excel has no time zones
    return value


def is_number(value: Any) -> bool:
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def fmt(value: Any) -> str:
    """Display text: 11,044 / 8,330,254.45 / 2026-10-01."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float | Decimal):
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def compact(value: float) -> str:
    """Axis labels: 1.2M, 850K."""
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def humanize(name: str) -> str:
    """total_revenue_etb -> Total revenue etb (as the web app shows column names)."""
    text = name.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _axis_label(value: Any) -> str:
    if isinstance(value, datetime | date):
        value = value.isoformat()
    if isinstance(value, str) and ISO_DATE.match(value):
        day = value[:10]
        return day[:7] if day.endswith("-01") else day  # month buckets -> "2026-10"
    return fmt(value)


# ---------- which chart (same rules as the web app) ----------

def chart_spec(columns: list[str], rows: list[list[Any]]) -> Chart | None:
    if not rows or not columns:
        return None

    def numeric(i: int) -> bool:
        values = [r[i] for r in rows if r[i] is not None]
        return bool(values) and all(is_number(v) for v in values)

    nums = [i for i in range(len(columns)) if numeric(i)]
    if not nums:
        return None
    if len(rows) == 1:
        text = next((i for i in range(len(columns)) if i not in nums), None)
        items = nums[:4]
        return Chart("stat", labels=[humanize(columns[i]) for i in items],
                     series=[("value", [float(rows[0][i]) for i in items])], series_columns=items,
                     context=fmt(rows[0][text]) if text is not None else None)

    label = next((i for i in range(len(columns)) if i not in nums), None)
    if label is None:  # all numeric, e.g. (month, revenue): the first column is the x-axis if it names a period
        if len(columns) < 2 or not TIME_NAME.search(columns[0]):
            return None
        label, nums = 0, [i for i in nums if i != 0]
    series = nums[:3]
    if not series:
        return None
    first = next((r[label] for r in rows if r[label] is not None), None)
    time_like = bool(TIME_NAME.search(columns[label])) or isinstance(first, date) or (
        isinstance(first, str) and bool(ISO_DATE.match(first)))
    kind = "line" if time_like else "bar"
    if len(rows) > (MAX_BARS if kind == "bar" else MAX_POINTS):
        return None
    return Chart(
        kind, labels=[_axis_label(r[label]) for r in rows],
        series=[(humanize(columns[i]), [float(r[i]) if r[i] is not None else 0.0 for r in rows]) for i in series],
        label_column=label, series_columns=series,
    )


# ---------- collecting the data ----------

def answer_section(db: Session, membership: Membership, log_id: uuid.UUID) -> Section:
    """A saved answer, re-run now with this person's column permissions."""
    log = db.scalar(select(QueryLog).where(QueryLog.id == log_id,
                                           QueryLog.organization_id == membership.organization_id))
    if log is None or log.status != "success" or not log.sql:
        raise ExportError("Answer not found", 404)
    restrictions = org_restrictions(db, membership)
    if restrictions.blocks(log.sql):
        raise ExportError("Answer not found", 404)  # it reads columns this person can't see
    settings = get_settings()
    allowed = set(db.scalars(select(Dataset.table_name).where(Dataset.organization_id == membership.organization_id)))
    try:
        sql = restrictions.apply(validate_sql(log.sql, allowed, settings.query_max_rows))
        data = execute_readonly(membership.organization_id, sql, settings.query_max_rows, settings.query_timeout_ms)
    except UnsafeSQLError:
        raise ExportError("This answer's data is no longer available (was a dataset deleted?)", 409)
    except QueryExecutionError as exc:
        raise ExportError(f"Could not re-run the answer: {exc}", 409)
    return Section(title=log.full_question, question=log.full_question, explanation=log.explanation, sql=log.sql,
                   columns=data.columns, rows=[[clean(v) for v in r] for r in data.rows], truncated=data.truncated)


def dashboard_sections(db: Session, membership: Membership) -> list[Section]:
    tiles = list_tiles(db, membership)
    if not tiles:
        raise ExportError("The dashboard is empty: save an answer to it first", 404)
    sections = []
    for tile in tiles:
        section = Section(title=tile.title, question=tile.question, sql=tile.sql)
        try:
            data = run_tile(db, membership, tile)
            section.columns, section.rows, section.truncated = data.columns, data.rows, data.truncated
        except TileError as exc:
            section.error = str(exc)
        sections.append(section)
    return sections


# ---------- Excel ----------

def _sheet_name(title: str, used: set[str]) -> str:
    name = re.sub(r"[\[\]:*?/\\]", " ", title).strip()[:28] or "Sheet"
    candidate, n = name, 2
    while candidate.lower() in used:
        candidate, n = f"{name[:25]} ({n})", n + 1
    used.add(candidate.lower())
    return candidate


def to_xlsx(title: str, subtitle: str, sections: list[Section]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    header_fill = PatternFill("solid", fgColor="ECEDF0")

    for s in sections:
        ws = wb.create_sheet(_sheet_name(s.title, used))
        ws["A1"] = s.title
        ws["A1"].font = Font(bold=True, size=14)
        row = 2
        if s.question and s.question != s.title:
            ws.cell(row, 1, s.question).font = Font(italic=True, color="5C6170")
            row += 1
        if s.explanation:
            ws.cell(row, 1, s.explanation).alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=max(len(s.columns), 6))
            ws.row_dimensions[row].height = 15 * (1 + len(s.explanation) // 110)
            row += 1
        if s.error:
            ws.cell(row + 1, 1, s.error).font = Font(color="C62828")
            continue

        header = row + 1
        for j, name in enumerate(s.columns, start=1):
            cell = ws.cell(header, j, humanize(name))
            cell.font, cell.fill = Font(bold=True), header_fill
        for i, values in enumerate(s.rows, start=header + 1):
            for j, value in enumerate(values, start=1):
                cell = ws.cell(i, j, value)
                if isinstance(value, str) and value.startswith("="):
                    cell.data_type = "s"  # text from the data, never a formula
                elif isinstance(value, float):
                    cell.number_format = "#,##0.00"
                elif isinstance(value, int) and not isinstance(value, bool):
                    cell.number_format = "#,##0"
                elif isinstance(value, datetime):
                    cell.number_format = "yyyy-mm-dd hh:mm"
                elif isinstance(value, date):
                    cell.number_format = "yyyy-mm-dd"
        last = header + len(s.rows)
        if s.columns:
            ws.freeze_panes = ws.cell(header + 1, 1)
            ws.auto_filter.ref = f"A{header}:{get_column_letter(len(s.columns))}{max(last, header)}"
        for j, name in enumerate(s.columns, start=1):
            longest = max([len(humanize(name))] + [len(fmt(r[j - 1])) for r in s.rows[:200]])
            ws.column_dimensions[get_column_letter(j)].width = min(max(longest + 2, 8), 50)
        if s.truncated:
            ws.cell(last + 2, 1, f"Only the first {len(s.rows):,} rows are included.").font = Font(italic=True)

        chart = chart_spec(s.columns, s.rows)
        if chart and chart.kind in ("bar", "line"):
            xl = BarChart() if chart.kind == "bar" else LineChart()
            xl.title, xl.height, xl.width = s.title[:80], 8, 16
            xl.legend = xl.legend if len(chart.series_columns) > 1 else None
            for k, col in enumerate(chart.series_columns):
                ref = Reference(ws, min_col=col + 1, min_row=header, max_row=last)
                xl.add_data(ref, titles_from_data=True)
                series = xl.series[k]
                series.graphicalProperties.line.solidFill = SERIES_COLORS[k]
                if chart.kind == "bar":
                    series.graphicalProperties.solidFill = SERIES_COLORS[k]
            xl.set_categories(Reference(ws, min_col=chart.label_column + 1, min_row=header + 1, max_row=last))
            ws.add_chart(xl, f"{get_column_letter(len(s.columns) + 2)}{header}")

    about = wb.create_sheet("About")
    about["A1"], about["A1"].font = title, Font(bold=True, size=14)
    about["A2"] = subtitle
    about["A4"], about["A4"].font = "Sheet", Font(bold=True)
    about["B4"], about["B4"].font = "SQL used (read-only)", Font(bold=True)
    for i, s in enumerate(sections, start=5):
        about.cell(i, 1, s.title)
        about.cell(i, 2, s.sql or "").alignment = Alignment(wrap_text=True, vertical="top")
    about.column_dimensions["A"].width, about.column_dimensions["B"].width = 40, 100

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------- PDF ----------

# Fonts with Ge'ez letters (Amharic); Helvetica has none. Installed in the Docker image.
ETHIOPIC_FONTS = ["/usr/share/fonts/truetype/abyssinica/AbyssinicaSIL-Regular.ttf",
                  "/usr/share/fonts/truetype/noto/NotoSansEthiopic-Regular.ttf"]


def _pdf_font(title: str, subtitle: str, sections: list[Section]) -> tuple[str, str]:
    """(regular, bold) font names: Helvetica, or an Ethiopic font when the text has Amharic."""
    texts = [title, subtitle] + [t for s in sections for t in (s.title, s.question, s.explanation, s.error, *s.columns)
                                 if t] + [v for s in sections for r in s.rows for v in r if isinstance(v, str)]
    if not any(ETHIOPIC.search(t) for t in texts):
        return "Helvetica", "Helvetica-Bold"
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path = next((p for p in ETHIOPIC_FONTS if Path(p).exists()), None)
    if path is None:
        return "Helvetica", "Helvetica-Bold"  # no font installed: Amharic shows as boxes, the rest is fine
    if "Ethiopic" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Ethiopic", path))
        pdfmetrics.registerFontFamily("Ethiopic", normal="Ethiopic", bold="Ethiopic", italic="Ethiopic",
                                      boldItalic="Ethiopic")
    return "Ethiopic", "Ethiopic"  # it has no bold: headings stay regular


def to_pdf(title: str, subtitle: str, sections: list[Section]) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.legends import Legend
    from reportlab.graphics.charts.linecharts import HorizontalLineChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    wide = any(len(s.columns) > 6 for s in sections)
    page = landscape(A4) if wide else A4
    width = page[0] - 3 * cm
    styles = getSampleStyleSheet()
    regular, bold = _pdf_font(title, subtitle, sections)
    if regular != "Helvetica":
        for name in ("BodyText", "Title", "Heading2"):
            styles[name].fontName = regular
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=8, leading=10)
    head = ParagraphStyle("head", parent=cell, fontName=bold)
    muted = ParagraphStyle("muted", parent=styles["BodyText"], textColor=colors.HexColor("#5C6170"))
    palette = [colors.HexColor(f"#{c}") for c in SERIES_COLORS]

    def text(value: str, style=styles["BodyText"]) -> Paragraph:
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    def drawing(chart: Chart) -> Drawing | Table:
        if chart.kind == "stat":
            values = chart.series[0][1]
            cells = [[text(label, muted) for label in chart.labels],
                     [Paragraph(f"<font size=20><b>{escape(fmt(v))}</b></font>", cell) for v in values]]
            table = Table(cells, hAlign="LEFT")
            table.setStyle(TableStyle([("BOTTOMPADDING", (0, 1), (-1, 1), 10)]))
            return table
        d = Drawing(width, 7 * cm)
        plot = VerticalBarChart() if chart.kind == "bar" else HorizontalLineChart()
        plot.x, plot.y, plot.width, plot.height = 1.5 * cm, 1.2 * cm, width - 2 * cm, 5.3 * cm
        plot.data = [values for _, values in chart.series]
        step = max(1, len(chart.labels) // 12)  # at most ~12 x-axis labels
        plot.categoryAxis.categoryNames = [lbl if i % step == 0 else "" for i, lbl in enumerate(chart.labels)]
        plot.categoryAxis.labels.fontName = plot.valueAxis.labels.fontName = regular
        plot.categoryAxis.labels.fontSize, plot.categoryAxis.labels.angle = 7, 30 if len(chart.labels) > 6 else 0
        plot.categoryAxis.labels.boxAnchor = "ne" if len(chart.labels) > 6 else "n"
        plot.valueAxis.labels.fontSize = 7
        plot.valueAxis.labelTextFormat = compact
        plot.valueAxis.valueMin = min(0, min(min(v) for _, v in chart.series))
        for k in range(len(chart.series)):
            if chart.kind == "bar":
                plot.bars[k].fillColor, plot.bars[k].strokeColor = palette[k], None
            else:
                plot.lines[k].strokeColor, plot.lines[k].strokeWidth = palette[k], 1.5
        d.add(plot)
        if len(chart.series) > 1:
            legend = Legend()
            legend.x, legend.y, legend.fontSize, legend.alignment = 1.5 * cm, 6.9 * cm, 7, "right"
            legend.fontName = regular
            legend.columnMaximum, legend.colorNamePairs = 1, list(zip(palette, [n for n, _ in chart.series]))
            legend.dx = legend.dy = 6
            d.add(legend)
        return d

    story: list = [text(title, styles["Title"]), text(subtitle, muted), Spacer(1, 0.4 * cm)]
    for n, s in enumerate(sections):
        if n:
            story.append(PageBreak())
        story.append(text(s.title, styles["Heading2"]))
        if s.question and s.question != s.title:
            story.append(text(s.question, muted))
        if s.explanation:
            story += [Spacer(1, 0.2 * cm), text(s.explanation)]
        if s.error:
            story.append(text(s.error, ParagraphStyle("err", parent=muted, textColor=colors.HexColor("#C62828"))))
            continue
        chart = chart_spec(s.columns, s.rows)
        if chart:
            story += [Spacer(1, 0.3 * cm), drawing(chart)]
        if s.columns and not (chart and chart.kind == "stat"):  # a single number is already shown big
            numeric = [any(is_number(r[j]) for r in s.rows) for j in range(len(s.columns))]
            right = ParagraphStyle("r", parent=head, alignment=2)
            rows = [[text(humanize(c), right if numeric[j] else head) for j, c in enumerate(s.columns)]] + [
                [text(fmt(v), ParagraphStyle("n", parent=cell, alignment=2) if numeric[j] else cell)
                 for j, v in enumerate(r)] for r in s.rows[:PDF_MAX_ROWS]
            ]
            table = Table(rows, repeatRows=1, hAlign="LEFT", colWidths=[width / len(s.columns)] * len(s.columns))
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ECEDF0")),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDFE4")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story += [Spacer(1, 0.4 * cm), table]
            shown = min(len(s.rows), PDF_MAX_ROWS)
            if shown < len(s.rows) or s.truncated:
                story.append(text(f"First {shown:,} rows shown. Export to Excel for all of them.", muted))

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#868A94"))
        canvas.drawString(1.5 * cm, 1 * cm, "InsightBI")
        canvas.drawRightString(page[0] - 1.5 * cm, 1 * cm, f"Page {doc.page}")
        canvas.restoreState()

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=page, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.8 * cm, title=title, author="InsightBI")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


# ---------- PowerPoint ----------

def to_pptx(title: str, subtitle: str, sections: list[Section]) -> bytes:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    muted = RGBColor(0x5C, 0x61, 0x70)

    def textbox(slide, left, top, width, height, value: str, size: int, bold=False, color=None):
        frame = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
        frame.word_wrap = True
        run = frame.paragraphs[0].add_run()
        run.text, run.font.size, run.font.bold = value, Pt(size), bold
        if color is not None:
            run.font.color.rgb = color
        return frame

    def titled_slide(heading: str):
        slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank: the same look on every slide
        textbox(slide, 0.6, 0.35, 12.1, 0.9, heading, 26, bold=True)
        return slide

    cover = prs.slides.add_slide(prs.slide_layouts[6])
    textbox(cover, 0.8, 2.6, 11.7, 1.2, title, 40, bold=True)
    textbox(cover, 0.8, 3.8, 11.7, 0.6, subtitle, 16, color=muted)

    for s in sections:
        slide = titled_slide(s.title)
        if s.question and s.question != s.title:
            textbox(slide, 0.6, 1.15, 12.1, 0.5, s.question, 14, color=muted)
        if s.explanation:
            slide.notes_slide.notes_text_frame.text = s.explanation
        if s.error:
            textbox(slide, 0.6, 2.0, 12.1, 1.0, s.error, 16, color=RGBColor(0xC6, 0x28, 0x28))
            continue
        chart = chart_spec(s.columns, s.rows)
        if chart and chart.kind == "stat":
            per = 12.1 / len(chart.labels)
            for k, (label, value) in enumerate(zip(chart.labels, chart.series[0][1])):
                textbox(slide, 0.6 + k * per, 2.3, per - 0.2, 0.5, label, 16, color=muted)
                textbox(slide, 0.6 + k * per, 2.8, per - 0.2, 1.2, fmt(value), 44, bold=True)
            if chart.context:
                textbox(slide, 0.6, 4.1, 12.1, 0.5, chart.context, 16, color=muted)
        elif chart:
            data = CategoryChartData()
            data.categories = chart.labels
            for name, values in chart.series:
                data.add_series(name, values)
            kind = XL_CHART_TYPE.COLUMN_CLUSTERED if chart.kind == "bar" else XL_CHART_TYPE.LINE
            top = 1.8 if s.question and s.question != s.title else 1.3
            graphic = slide.shapes.add_chart(kind, Inches(0.6), Inches(top), Inches(12.1), Inches(7.5 - top - 0.6),
                                             data).chart
            graphic.has_legend = len(chart.series) > 1
            if graphic.has_legend:
                graphic.legend.position, graphic.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
            graphic.value_axis.tick_labels.font.size = graphic.category_axis.tick_labels.font.size = Pt(11)
            graphic.value_axis.has_major_gridlines = True
            for k, plot_series in enumerate(graphic.plots[0].series):
                color = RGBColor.from_string(SERIES_COLORS[k])
                if chart.kind == "bar":
                    plot_series.format.fill.solid()
                    plot_series.format.fill.fore_color.rgb = color
                else:
                    plot_series.format.line.color.rgb = color
                    plot_series.smooth = False
        # The numbers behind it (or the answer itself, when no chart fits).
        if s.columns and not (chart and chart.kind == "stat" and len(s.rows) == 1):
            cols = s.columns[:PPT_MAX_COLUMNS]
            rows = s.rows[:PPT_MAX_ROWS]
            # No chart: the table goes on the answer's own slide (below the question, if any).
            table_slide = slide if not chart else titled_slide(f"{s.title}: data")
            top = 1.8 if not chart and s.question and s.question != s.title else 1.3
            shape = table_slide.shapes.add_table(len(rows) + 1, len(cols), Inches(0.6), Inches(top), Inches(12.1),
                                                 Inches(0.38 * (len(rows) + 1)))
            for j, name in enumerate(cols):
                shape.table.cell(0, j).text = humanize(name)
            for i, values in enumerate(rows, start=1):
                for j in range(len(cols)):
                    shape.table.cell(i, j).text = fmt(values[j])
            for row in shape.table.rows:
                for c in row.cells:
                    for run in c.text_frame.paragraphs[0].runs:
                        run.font.size = Pt(12)
            hidden = []
            if len(s.rows) > len(rows) or s.truncated:
                hidden.append(f"first {len(rows)} of {len(s.rows):,}{'+' if s.truncated else ''} rows")
            if len(s.columns) > len(cols):
                hidden.append(f"first {len(cols)} of {len(s.columns)} columns")
            if hidden:
                textbox(table_slide, 0.6, 6.8, 12.1, 0.4, f"Showing the {' and '.join(hidden)}. "
                        "Export to Excel for everything.", 11, color=muted)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


WRITERS = {"xlsx": to_xlsx, "pdf": to_pdf, "pptx": to_pptx}


def render(fmt_: str, title: str, subtitle: str, sections: list[Section]) -> bytes:
    if fmt_ not in WRITERS:
        raise ExportError("Format must be xlsx, pdf or pptx")
    return WRITERS[fmt_](title, subtitle, sections)


def filename(title: str, fmt_: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50] or "export"
    return f"insightbi-{slug}-{date.today().isoformat()}.{fmt_}"
