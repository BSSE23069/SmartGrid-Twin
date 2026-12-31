"""Build the SmartGrid-Twin IEEE-style report and signing appendix.

Run from the repository root with:
    python docs/report/build_report.py

The generated DOCX is editable. PDF export is performed with Microsoft Word
automation by the companion PowerShell command after the DOCX is built.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
DOCX_PATH = OUT / "SmartGrid_Twin_IEEE_Report_Updated.docx"
ASSETS = OUT / "generated_figures"
ASSETS.mkdir(parents=True, exist_ok=True)

NAVY = "17365D"
BLUE = "1F4E79"
TEAL = "168C8C"
LIGHT = "EAF1F8"
GRAY = "5B6573"


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=55, start=65, bottom=55, end=65) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for m, v in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{m}"))
        if node is None:
            node = OxmlElement(f"w:{m}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(v))
        node.set(qn("w:type"), "dxa")


def set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def set_cant_split(row) -> None:
    """Keep every table row intact when Word paginates two-column content."""
    tr_pr = row._tr.get_or_add_trPr()
    if tr_pr.find(qn("w:cantSplit")) is None:
        tr_pr.append(OxmlElement("w:cantSplit"))


def set_table_borders(table, color="A6B4C4", size="4") -> None:
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = "w:" + edge
        element = borders.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), size)
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), color)


def set_columns(section, count: int, spacing_twips: int = 360) -> None:
    sect_pr = section._sectPr
    cols = sect_pr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        sect_pr.append(cols)
    cols.set(qn("w:num"), str(count))
    cols.set(qn("w:space"), str(spacing_twips))
    cols.set(qn("w:equalWidth"), "1")


def set_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, instr, separate, text, end):
        run._r.append(element)


def set_keep(paragraph, keep_next=False, keep_lines=True) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    if keep_next:
        p_pr.append(OxmlElement("w:keepNext"))
    if keep_lines:
        p_pr.append(OxmlElement("w:keepLines"))


def fmt_run(run, size=9.4, bold=False, italic=False, color="111111", font="Times New Roman"):
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def add_para(doc, text, *, size=10.0, bold=False, italic=False, align=None,
             before=0, after=3, first_line=0.16, keep=False):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.02
    if first_line:
        p.paragraph_format.first_line_indent = Inches(first_line)
    if align is not None:
        p.alignment = align
    fmt_run(p.add_run(text), size=size, bold=bold, italic=italic)
    if keep:
        set_keep(p, keep_lines=True)
    return p


def add_heading(doc, text, level=1):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7 if level == 1 else 4)
    p.paragraph_format.space_after = Pt(2.5)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.line_spacing = 1.0
    size = 10.1 if level == 1 else 9.5
    fmt_run(p.add_run(text), size=size, bold=True, color=NAVY if level == 1 else "111111")
    return p


def add_caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.0
    fmt_run(p.add_run(text), size=8.0, italic=True, color="333333")
    set_keep(p, keep_lines=True)
    return p


def add_bullet(doc, text, level=0):
    p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
    p.paragraph_format.left_indent = Inches(0.17 + level * 0.12)
    p.paragraph_format.first_line_indent = Inches(-0.09)
    p.paragraph_format.space_after = Pt(1.7)
    p.paragraph_format.line_spacing = 1.0
    fmt_run(p.add_run(text), size=8.9)
    return p


def add_table(doc, headers, rows, widths=None, font_size=7.6, header_fill=NAVY, align_center_cols=()):
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_table_borders(table)
    head = table.rows[0]
    set_repeat_table_header(head)
    set_cant_split(head)
    for j, value in enumerate(headers):
        cell = head.cells[j]
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        set_cell_shading(cell, header_fill)
        set_cell_margins(cell)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        fmt_run(p.add_run(str(value)), size=font_size, bold=True, color="FFFFFF")
    for i, row in enumerate(rows):
        table_row = table.add_row()
        set_cant_split(table_row)
        cells = table_row.cells
        for j, value in enumerate(row):
            cell = cells[j]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_margins(cell)
            if i % 2:
                set_cell_shading(cell, "F3F6F9")
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            if j in align_center_cols:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt_run(p.add_run(str(value)), size=font_size)
        if widths:
            for cell, width in zip(cells, widths):
                cell.width = Inches(width)
    if widths:
        for cell, width in zip(head.cells, widths):
            cell.width = Inches(width)
    after = doc.add_paragraph()
    after.paragraph_format.space_after = Pt(1)
    after.paragraph_format.line_spacing = 0.5
    after.add_run(" ").font.size = Pt(1)
    return table


def add_image(doc, path: Path, caption: str, width=3.22):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(0)
    p.add_run().add_picture(str(path), width=Inches(width))
    add_caption(doc, caption)


def node(ax, x, y, w, h, title, subtitle, color):
    patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.018,rounding_size=0.02",
                           linewidth=1.5, edgecolor=color, facecolor="#F7FAFC")
    ax.add_patch(patch)
    ax.text(x + w/2, y + h*0.62, title, ha="center", va="center", fontsize=9, weight="bold", color="#17365D")
    ax.text(x + w/2, y + h*0.30, subtitle, ha="center", va="center", fontsize=7, color="#3B4654", wrap=True)


def arrow(ax, x1, y1, x2, y2, label=None, color="#5B7187", curve=0.0):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11,
                                 linewidth=1.15, color=color,
                                 connectionstyle=f"arc3,rad={curve}"))
    if label:
        ax.text((x1+x2)/2, (y1+y2)/2 + 0.025, label, ha="center", va="center", fontsize=6.4, color="#333333",
                bbox={"facecolor": "white", "edgecolor": "none", "alpha": .82, "pad": 1})


def create_architecture_figure(path: Path):
    fig, ax = plt.subplots(figsize=(7.1, 4.1), dpi=220)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    node(ax, .03, .69, .21, .19, "ESP32 / Wokwi", "HAL · FSM · LEDs/OLED\nWokwi transport is StubTransport", "#168C8C")
    node(ax, .03, .25, .21, .19, "ZoneSimulator", "3 zones · 1 s ticks\nCoAP client inside gateway container", "#168C8C")
    node(ax, .31, .48, .22, .22, "Edge Gateway", "CoAP :5683 · JSON/CBOR validation\nDevice Shadow · SQLite queue", "#3D7CA6")
    node(ax, .61, .48, .15, .22, "Mosquitto", "mTLS :8883\nQoS/LWT/ACL", "#7F65A8")
    node(ax, .82, .70, .15, .17, "Node-RED", "rules + alerts", "#DB8B27")
    node(ax, .82, .43, .15, .17, "InfluxDB", "time-series", "#3979AD")
    node(ax, .82, .17, .15, .17, "Grafana", "18-panel dashboard", "#DB8B27")
    node(ax, .58, .08, .18, .19, "FastAPI WebUI", "WebSocket twin\ncommands → desired shadow", "#168C8C")
    arrow(ax, .24, .77, .31, .62, "CoAP in code; not connected in Wokwi", curve=-.06)
    arrow(ax, .24, .35, .31, .54, "CoAP /telemetry", curve=.06)
    arrow(ax, .53, .59, .61, .59, "mTLS MQTT", color="#65508A")
    arrow(ax, .76, .60, .82, .78, "MQTT", curve=.04)
    arrow(ax, .895, .70, .895, .60, "HTTP write")
    arrow(ax, .895, .43, .895, .34, "Flux query")
    arrow(ax, .69, .48, .69, .27, "MQTT telemetry / shadow", curve=-.05)
    arrow(ax, .58, .15, .53, .51, "QoS 2 desired", curve=-.16)
    ax.text(.5, .96, "SMARTGRID-TWIN — SIMULATION-FIRST END-TO-END DATA PATH", ha="center", va="center",
            fontsize=10, weight="bold", color="#17365D")
    fig.tight_layout(pad=.4)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def create_fsm_figure(path: Path):
    fig, ax = plt.subplots(figsize=(7.1, 3.25), dpi=220)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    centers = {"NORMAL": (.13,.56), "WARNING": (.37,.56), "SHEDDING": (.62,.56),
               "CRITICAL_ISOLATION": (.86,.56), "RECOVERY": (.62,.13)}
    colors = {"NORMAL":"#35A878", "WARNING":"#D89A22", "SHEDDING":"#E18B26",
              "CRITICAL_ISOLATION":"#C94D55", "RECOVERY":"#4B85B5"}
    widths = {"CRITICAL_ISOLATION":.20}
    for s,(x,y) in centers.items():
        w=widths.get(s,.16); h=.16
        p=FancyBboxPatch((x-w/2,y-h/2),w,h,boxstyle="round,pad=.012,rounding_size=.02",
                         facecolor="#F8FAFC",edgecolor=colors[s],linewidth=1.8)
        ax.add_patch(p); ax.text(x,y,s.replace("_","\n"),ha="center",va="center",fontsize=8,weight="bold",color="#203040")
    arrow(ax,.21,.56,.29,.56,"warn: any threshold",curve=0)
    arrow(ax,.45,.56,.54,.56,"shed: any threshold",curve=0)
    arrow(ax,.70,.56,.75,.56,"critical: any threshold",curve=0)
    arrow(ax,.83,.47,.68,.23,"all recover thresholds",curve=-.08)
    arrow(ax,.56,.15,.43,.47,"all recovered thresholds",curve=-.08)
    arrow(ax,.35,.47,.18,.47,"all normal thresholds",curve=-.10)
    arrow(ax,.61,.48,.39,.48,"all unshed thresholds",curve=.20)
    arrow(ax,.86,.65,.14,.67,"sensor fault / re-critical (any)",color="#B54646",curve=.38)
    ax.text(.5,.91,"Non-blocking load-shedding FSM; escalation and recovery use hysteresis",ha="center",fontsize=9,weight="bold",color="#17365D")
    ax.text(.5,.02,"CRITICAL breaker remains ON in every state; state output controls HVAC and EV relays.",ha="center",fontsize=7.4,color="#424D59")
    fig.tight_layout(pad=.5)
    fig.savefig(path,bbox_inches="tight",facecolor="white")
    plt.close(fig)


def add_page_field(p):
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run()
    b = OxmlElement("w:fldChar"); b.set(qn("w:fldCharType"), "begin")
    i = OxmlElement("w:instrText"); i.set(qn("xml:space"), "preserve"); i.text = " PAGE "
    s = OxmlElement("w:fldChar"); s.set(qn("w:fldCharType"), "separate")
    t = OxmlElement("w:t"); t.text = "1"
    e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), "end")
    for el in (b,i,s,t,e): r._r.append(el)


def setup_document():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Inches(8.5)
    sec.page_height = Inches(11)
    sec.top_margin = Inches(.72)
    sec.bottom_margin = Inches(.68)
    sec.left_margin = Inches(.68)
    sec.right_margin = Inches(.68)
    sec.header_distance = Inches(.30)
    sec.footer_distance = Inches(.30)
    set_columns(sec, 1)
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    normal.font.size = Pt(9.3)
    normal.paragraph_format.space_after = Pt(3)
    normal.paragraph_format.line_spacing = 1.02
    for style_name in ("List Bullet", "List Bullet 2"):
        s = doc.styles[style_name]
        s.font.name = "Times New Roman"
        s._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        s.font.size = Pt(8.9)
    header = sec.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    fmt_run(header.add_run("SMARTGRID-TWIN  |  SE461T SP-02"), size=7.3, color=GRAY)
    footer = sec.footer.paragraphs[0]
    add_page_field(footer)
    for run in footer.runs:
        run.font.name = "Times New Roman"; run.font.size = Pt(8)
    return doc


def section_break(doc, start=WD_SECTION.CONTINUOUS, columns=2):
    sec = doc.add_section(start)
    sec.page_width = Inches(8.5); sec.page_height = Inches(11)
    sec.top_margin = Inches(.72); sec.bottom_margin = Inches(.68)
    sec.left_margin = Inches(.68); sec.right_margin = Inches(.68)
    sec.header_distance = Inches(.30); sec.footer_distance = Inches(.30)
    set_columns(sec, columns)
    sec.header.is_linked_to_previous = True
    sec.footer.is_linked_to_previous = True
    return sec


def add_title_block(doc):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(12); p.paragraph_format.space_after = Pt(8)
    fmt_run(p.add_run("SmartGrid-Twin: A Simulation-First IoT Platform for\nSmart Microgrid Load Management and Digital Twin Operations"),
            size=17.2, bold=True, color="111111")
    authors = [
        "Jamshed Ahmed (BSSE23012)  ·  Muhammad Zubair Akhter (BSSE23079)",
        "Numan (BSSE23069)  ·  Ahmed Umer Khan (BSSE23008)",
        "Information Technology University, Lahore, Pakistan  ·  SE461T Internet of Things, Fall 2026",
    ]
    for txt in authors:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        fmt_run(p.add_run(txt), size=9.5, color="222222")
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10); p.paragraph_format.space_after = Pt(2)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt_run(p.add_run("Abstract—"), size=9.1, bold=True)
    abstract = (
        "SmartGrid-Twin is a simulation-first Internet of Things (IoT) platform for studying how a small, "
        "three-zone microgrid can preserve critical loads when solar generation, battery state of charge (SoC), "
        "and demand change. The repository combines ESP32 firmware and a Wokwi circuit, a CoAP-to-MQTT edge "
        "gateway, a versioned device shadow, a durable SQLite store-and-forward queue, mTLS-protected Mosquitto, "
        "Node-RED rules, InfluxDB, Grafana, and a FastAPI/WebSocket digital-twin interface. The controller uses "
        "a five-state finite-state machine (FSM) with hysteresis; EV charging is shed before HVAC while the "
        "critical breaker remains energized. A built-in three-zone physics simulator makes the Docker stack "
        "demonstrable without physical sensors. The project also evaluates compact CBOR telemetry, protocol "
        "delivery under simulated loss, a synthetic-data TinyML classifier, certificate-based broker access, "
        "and a software-simulated signed A/B update verifier. Reported results include 21.26% mean payload-size "
        "reduction for CBOR and 99.67% INT8 classification accuracy on a 1,210-row held-out synthetic test set. "
        "These results are reproducible software experiments, not field-grid performance claims. The Wokwi "
        "transport is a stub, the ESP32 TFLite Micro runner is not connected, and the OTA partition manager is "
        "a Python model; these boundaries are stated explicitly."
    )
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.left_indent = Inches(.12); p.paragraph_format.right_indent = Inches(.12)
    p.paragraph_format.space_after = Pt(4); p.paragraph_format.line_spacing = 1.0
    fmt_run(p.add_run(abstract), size=8.8)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(7)
    fmt_run(p.add_run("Index Terms—"), size=8.8, bold=True)
    fmt_run(p.add_run("microgrid, IoT, CoAP, MQTT, device shadow, load shedding, TinyML, digital twin, mTLS, Wokwi"), size=8.8, italic=True)


def add_body(doc):
    add_heading(doc, "I. INTRODUCTION", 1)
    add_heading(doc, "A. Motivation and Problem", 2)
    add_para(doc, "Distribution grids with local solar generation, batteries, and flexible loads behave differently from a one-way utility feed. Solar output varies with daylight and weather; household demand changes when cooling or vehicle charging starts; battery reserve can fall while a feeder is already stressed. Disconnecting every load is simple but unsafe and wasteful. A controller should preserve designated critical circuits and selectively reduce flexible demand, then restore it after a stable recovery condition. Microgrids are also cyber-physical systems: sensing, communication, policy, actuation, and operator visibility must work together rather than as disconnected demonstrations [9], [10].")
    add_para(doc, "SmartGrid-Twin addresses that educational problem with a reproducible software platform. It models three zones, each with solar generation, load, battery SoC, voltage, current, temperature, a risk score, and three breaker outputs: critical, HVAC, and EV charger. Its central feedback loop is sense → decide → actuate → report. A digital representation tracks desired and reported breaker state so an operator can see whether a command has converged.")
    add_heading(doc, "B. Objectives and Contributions", 2)
    add_para(doc, "The project objectives are: (1) implement a hardware-independent load-shedding FSM and an ESP32 hardware abstraction layer; (2) compare JSON and CBOR telemetry for a constrained-node payload; (3) accept canonical telemetry at a CoAP gateway, bridge it to MQTT, and recover queued messages after broker outages; (4) store and visualize multi-zone time-series data; (5) demonstrate a control interface, risk-classification pipeline, and alert rules; and (6) apply broker authentication, topic authorization, update verification, and continuous integration. The repository divides these objectives among four equal course roles. The equal 25% figures in the contribution appendix reflect the team’s documented allocation, not an independently measured labor audit.")
    add_para(doc, "The primary contribution is an integrated simulation environment with a frozen interface contract and two complementary demonstrations: the Wokwi ESP32 firmware path and the Docker Compose cloud path. The paths share field names and state semantics, but Wokwi’s transport remains a stub; the default live dashboard data comes from the gateway’s in-process simulator. We preserve that distinction throughout this report to avoid implying a physical end-to-end link that is not implemented.")
    add_heading(doc, "C. Scope and Claims", 2)
    add_para(doc, "This work is a course prototype and not a production microgrid controller. It does not certify electrical protection, estimate grid stability from calibrated instrumentation, or demonstrate deployment on a utility feeder. The TinyML results use synthetic labeled data; protocol values are generated by a hardware-free loss-and-delay model; OTA timing is measured in a Python partition-manager simulation. The system’s value is its inspectable architecture, reproducible interfaces, control logic, and integration exercises, not a claim of field-proven energy savings.")
    add_heading(doc, "D. Research Questions and Intended Demonstration", 2)
    add_para(doc, "The evaluation is organized around four practical questions. First, can the local policy preserve a critical load while reducing flexible demand under worsening battery/load conditions? Second, can one canonical schema be accepted in JSON and CBOR and forwarded through a protocol boundary without cloud components needing to know the device encoding? Third, what reliability/latency trade-off appears in the repository’s repeatable simulated-loss model when confirmation and retries are enabled? Fourth, can the management plane expose both command intent and observed state while retaining a narrow broker ACL? The demonstrations answer these questions at prototype level; none is a substitute for electrical hardware validation or production-network qualification.")
    add_para(doc, "A typical demonstration begins with all breakers on and a healthy SoC. The operator or test fixture lowers solar input, raises load, or selects a battery-critical scenario. The firmware FSM or simulator transitions through a warning/shed/critical state, produces a breaker map, and publishes a reported shadow. The dashboard renders the changing readings and event history. On recovery, a higher SoC and lower risk must satisfy the all-of hysteresis conditions before the system requests restoration. The event chain is therefore observable from sensor values through policy, command, report, and dashboard state.")

    add_heading(doc, "II. RELATED WORK AND DESIGN CONTEXT", 1)
    add_heading(doc, "A. Microgrids and Cyber-Physical Control", 2)
    add_para(doc, "A microgrid coordinates local generation, storage, and loads while maintaining a defined electrical boundary. Earlier microgrid work established the importance of coordinated distributed resources and control rather than treating local generation as a passive add-on [9], [10]. SmartGrid-Twin reduces that broad problem to a clear supervisory rule: maintain the critical breaker, shed EV charging when a threshold is crossed, shed HVAC at the critical state, and re-enable flexible circuits only after recovery criteria are satisfied. This is an instructional policy model; the code does not perform power-flow optimization, frequency control, islanding detection, or protection relay coordination.")
    add_heading(doc, "B. Constrained Application Protocol and Publish/Subscribe", 2)
    add_para(doc, "CoAP is a compact request/response protocol designed for constrained nodes and networks; its Confirmable and Non-confirmable message types provide different reliability/latency trade-offs [1]. MQTT is a brokered publish/subscribe protocol with delivery levels 0, 1, and 2, retained messages, and a Last Will mechanism [3]. The project places CoAP at the edge-facing gateway boundary and MQTT between the gateway and cloud consumers. This separation lets a constrained sender use a small request/response exchange while multiple cloud services subscribe to a stable topic contract. It is an architecture choice, not a benchmark claim that one protocol is universally faster.")
    add_para(doc, "The frozen contract accepts JSON and CBOR. CBOR is a compact binary data format with typed values and maps [4]. The project’s own telemetry comparison indicates lower mean payload bytes for its chosen schema; this is useful for constrained links, though serialization savings alone do not measure radio energy, retransmission costs, or end-to-end latency.")
    add_heading(doc, "C. Device Shadows, Observability, and TinyML", 2)
    add_para(doc, "A desired/reported state model is a common way to separate operator intent from device observation. SmartGrid-Twin implements this locally rather than relying on an external IoT platform: desired and reported breaker maps are compared per zone, and version, timestamp, source, and delta are carried through MQTT and CoAP. Time-series databases and dashboards provide historical observability; this project uses InfluxDB, Grafana, Node-RED, and a custom FastAPI UI. Small neural networks can be quantized for constrained inference; TensorFlow Lite Micro provides a runtime pattern for embedded deployment [12]. Here, the Python/TFLite workflow exists, while the firmware hook is deliberately a seam awaiting an actual TFLite Micro runner.")
    add_heading(doc, "D. Security and Standards", 2)
    add_para(doc, "The design follows the principle of authenticating the broker clients individually and authorizing topic operations by certificate identity. TLS 1.3 is specified by the IETF as a transport security protocol [5], while X.509 certificate and CRL conventions are described by PKIX [6]. The project’s Mosquitto listener requires client certificates and maps certificate identity to ACL usernames. Operational technology security guidance emphasizes that confidentiality controls must not undermine safety, reliability, or availability [7]; accordingly, the firmware FSM is intended to make local decisions without requiring a cloud round trip. CoAP on UDP is not encrypted in this lab configuration and requires DTLS or another protected boundary for a production deployment.")
    add_heading(doc, "E. Design Selection and Scope of Comparison", 2)
    add_para(doc, "The project uses CoAP rather than sending every edge sample directly to MQTT because the intended boundary is a constrained node making a small request/response exchange with a nearby gateway. MQTT is used after that boundary because broker topics naturally fan out telemetry to Node-RED and the WebUI while carrying retained status and desired state. The repository benchmark compares modeled protocol envelopes and retry behavior; it does not prove a universal superiority of CoAP or MQTT. Likewise, the chosen ESP32, Wokwi, Mosquitto, InfluxDB, and Grafana stack is a course-reproducible technology set, not a controlled comparison against commercial platforms such as AWS IoT, ThingsBoard, or Kaa. Such products are useful related-work context but were not evaluated experimentally in this project.")
    add_para(doc, "The scope boundary matters when interpreting the phrase digital twin. The WebUI is a live state representation and command interface for three simulated zones, with a reported/desired shadow and recent time-series. It is not a calibrated physical twin with geometry, feeder topology, load-flow equations, or a validated battery electrochemical model. The project demonstrates a cyber-physical data/control pattern and visual feedback loop, with a simplified energy simulator standing in for unavailable lab equipment.")
    add_table(doc, ["Area", "Typical baseline", "SmartGrid-Twin design choice"], [
        ("Field telemetry", "General web APIs can be heavyweight for constrained links", "CoAP/UDP with JSON or CBOR at the gateway boundary [1], [4]"),
        ("Cloud fan-out", "Point-to-point consumers duplicate connections", "MQTT topics distribute telemetry, status, shadow, and update notifications [3]"),
        ("State control", "A command alone does not prove actuation", "Desired/reported shadow with version and delta"),
        ("Inference", "Cloud-only classification adds dependence on connectivity", "TinyML pipeline is built; embedded inference remains an integration target [12]"),
        ("Authorization", "Shared broker password grants broad access", "X.509 client identities and per-topic ACLs [5], [6]"),
    ], widths=[.82,1.30,1.18], font_size=7.0)
    add_caption(doc, "TABLE I. Design context and project choices; the table summarizes this prototype, not a measured platform comparison.")

    add_heading(doc, "III. REQUIREMENTS, CONTRACT, AND ARCHITECTURE", 1)
    add_heading(doc, "A. Requirements", 2)
    add_para(doc, "The functional requirements translate the project brief into implementable boundaries. Telemetry shall carry a zone, device identifier, sequence, timestamp, electrical readings, FSM state, breaker map, and risk score. The gateway shall reject malformed or out-of-range values before forwarding. Cloud rules shall create transition-based alerts, publish an automatic shed command when battery or risk thresholds are violated, and release it only after recovery hysteresis is satisfied. Operators shall see telemetry, status, reported state, desired state, and command convergence. The security layer shall reject anonymous MQTT clients and deny unauthorized topic operations. Offline telemetry shall be queued and replayed in order when the broker reconnects.")
    add_para(doc, "The control requirement is intentionally asymmetric: shedding can be triggered by any one critical condition, while recovery requires every recovery condition to be acceptable. This asymmetry avoids rapidly restoring loads merely because one measurement has improved. The communication requirement is also split by purpose. Routine telemetry is not retained and uses QoS 1; current status and reported shadow are retained so new subscribers see the latest state; desired breaker commands use retained QoS 2 so a reconnecting node can receive the most recent operator/rule decision. OTA notification is sent without retention in this contract. The exact topic and delivery semantics are frozen in the shared interface document.")
    add_para(doc, "Non-functional goals are reproducibility, modularity, observability, and safe degradation. The firmware loop is non-blocking and scheduled with `millis()` intervals. The gateway uses a SQLite WAL queue; the web interface communicates changes over WebSocket; Docker Compose provisions the service graph. These are engineering goals rather than guaranteed service-level agreements: the prototype does not contain a real-time scheduler analysis or production availability measurement.")
    add_table(doc, ["ID", "Requirement", "Implementation/evidence"], [
        ("FR-1", "Read and publish canonical zone telemetry", "HAL/codec; CoAP `/telemetry`; contract v1.0"),
        ("FR-2", "Keep critical load energized; shed flexible loads", "Five-state FSM and Node-RED desired-state rule"),
        ("FR-3", "Report status and detect unexpected disconnect", "Retained status and MQTT LWT"),
        ("FR-4", "Track desired vs. reported actuation", "Per-zone device shadow; monotonic version/delta"),
        ("FR-5", "Continue through broker outage", "Persistent SQLite FIFO and reconnect flush"),
        ("FR-6", "Observe, alert, and issue operator commands", "Grafana, FastAPI/WebSocket UI, Node-RED"),
        ("NFR-1", "Secure broker clients and command topics", "X.509 mTLS and identity-based ACLs"),
        ("NFR-2", "Reproducible local demonstration", "Seven-service Docker Compose definition"),
    ], widths=[.43,1.32,1.55], font_size=7.1)
    add_caption(doc, "TABLE II. Requirements mapped to implementation artifacts.")

    add_heading(doc, "B. Frozen Interface Contract", 2)
    add_para(doc, "The contract is the integration boundary shared by firmware, gateway, cloud, and security roles. CoAP exposes `POST /telemetry` and `GET /shadow` on UDP port 5683. The telemetry endpoint accepts application/json (CoAP Content-Format 50) and application/cbor (60); the decoder normalizes either wire format to a Python dictionary. MQTT uses the broker on TCP port 8883. Telemetry is QoS 1 and not retained; status and reported shadow are retained at QoS 1; desired commands are retained at QoS 2; OTA notification is QoS 2 and non-retained. The allowed zone names are `zone1`, `zone2`, and `zone3`.")
    add_para(doc, "Canonical telemetry includes `device_id`, `zone`, `seq`, `ts`, `solar_kw`, `load_kw`, `grid_import_kw`, `battery_soc`, `voltage_v`, `current_a`, `temp_c`, `fsm_state`, `breakers`, `tinyml_risk`, and `payload_fmt`. The three breaker keys are `critical`, `hvac`, and `ev_charger`. Shadow desired adds a monotonically increasing version, source, mode (`AUTO_SHED` or `MANUAL`), timestamp, and breaker map. The reported state carries firmware version and an explicit delta flag. A fixed contract prevents each role from independently inventing topic and field names.")
    add_para(doc, "The Python gateway treats the wire Content-Format as authoritative when normalizing payload format. It checks that zone and FSM enum values are supported; device ID is non-empty and bounded; sequence/timestamp are nonnegative integers; required measurements are finite numbers; SoC is in [0,100]; risk is in [0,1]; and the breaker map contains all required keys. A malformed body yields a 4.00 response instead of entering the MQTT pipeline. This validation is useful at a trust boundary, but it does not validate every domain relation—for example, it does not enforce that reported current exactly equals load divided by voltage or that power balance closes under all energy-storage assumptions.")
    add_table(doc, ["MQTT topic", "Direction", "QoS", "Retain", "Purpose"], [
        ("microgrid/{zone}/telemetry", "Node/GW → cloud", "1", "No", "Time-stamped measurements and state"),
        ("microgrid/{zone}/status", "Node/GW → cloud", "1", "Yes", "Online, graceful offline, LWT unexpected offline"),
        ("microgrid/{zone}/shadow/reported", "Node/GW → cloud", "1", "Yes", "Observed breaker/FSM state"),
        ("microgrid/{zone}/shadow/desired", "Cloud/UI → GW/node", "2", "Yes", "Commanded breaker state and version"),
        ("microgrid/{zone}/ota/notify", "OTA publisher → node/GW", "2", "No", "Signed update manifest notification"),
    ], widths=[1.15,.62,.34,.42,.77], font_size=6.7)
    add_caption(doc, "TABLE III. Shared MQTT topic contract.")

    add_heading(doc, "C. Architecture and Data Flow", 2)
    add_para(doc, "The project is logically divided into an edge device, an edge gateway, a broker, and cloud services, with security and CI/CD spanning all layers. On the Compose path, `ZoneSimulator` runs inside the edge-gateway container and sends a frame for each zone to the gateway’s local CoAP endpoint. The gateway decodes and validates the message, updates its shadow, publishes telemetry and reported state to Mosquitto with its client certificate, and buffers outbound messages if MQTT is unavailable. Node-RED subscribes to telemetry/status/reported topics, writes InfluxDB line protocol, computes alert transitions, and publishes retained desired commands. Grafana reads InfluxDB; the WebUI independently subscribes to MQTT and supplies a control surface. A command returns as `shadow/desired`; the simulator applies it on a later telemetry tick, producing reported state and delta convergence.")
    add_para(doc, "The Wokwi path shares the firmware implementation and message schema but is not connected to the Compose flow: `main.cpp` instantiates `StubTransport`, whose send method prints payload size and returns success without transmitting a packet. This separation is intentional in the current repository and is material to any end-to-end claim. The Wokwi circuit verifies the firmware control loop locally; the gateway simulator verifies CoAP-to-MQTT-to-cloud integration independently.")
    add_para(doc, "At the protocol level, the normal Compose telemetry path is: simulator creates a zone frame; the local CoAP client posts it with JSON or CBOR Content-Format; `TelemetryResource` validates it; `EdgeGateway.handle_telemetry` publishes telemetry at QoS 1 and updates/reports shadow state; Paho delivers it to the broker; Node-RED maps it into line protocol; InfluxDB stores it; Grafana queries it. In parallel, the WebUI MQTT client receives telemetry/status/reported messages and broadcasts a snapshot or event to browser clients over WebSocket. A desired command travels in reverse: UI or Node-RED publishes `shadow/desired` at QoS 2; the gateway validates and records the command; a node would poll `/shadow`; the simulator’s desired-provider applies it to its next frame; the reported payload either converges or shows a delta. In the actual Wokwi firmware, that reverse command path is not active because its transport is stubbed.")
    arch = ASSETS / "architecture.png"
    create_architecture_figure(arch)
    add_image(doc, arch, "Fig. 1. SmartGrid-Twin data paths. The Wokwi firmware and Compose zone simulator are separate sources; only the simulator is wired to the live gateway in the default stack.", width=3.20)

    add_heading(doc, "D. Deployment and Services", 2)
    add_para(doc, "The root Compose file defines seven services: a one-shot certificate generator, Mosquitto, InfluxDB, Node-RED, Grafana, the Python edge gateway, and the Python FastAPI WebUI. Named volumes persist Mosquitto, InfluxDB, and Grafana state. Provisioning files are mounted read-only where appropriate; the gateway and WebUI images install their Python requirements on startup. The gateway starts its three-zone simulator by default and supports `SIM_ENABLED=0` for listen-only operation. Default development credentials and local ports are documented in the root README; they must be changed before any non-lab deployment.")
    add_para(doc, "A fresh-clone demonstration is: copy `.env.example` to `.env`, run `docker compose up -d --build`, inspect `docker compose ps`, and wait for the gateway simulator and cloud services to become healthy. Grafana is exposed at port 3000, InfluxDB at 8086, Node-RED at 1880, and the WebUI at 8000. CoAP uses UDP 5683 and broker MQTT uses TCP 8883. Certificate generation is a startup dependency for Mosquitto. The Compose graph expresses service dependencies but not full semantic health checks for every dependency, so a service can start while another is still initializing; initial empty panels should be distinguished from an ingestion failure. The project’s actual local stack used for report preparation showed the WebUI MQTT health state connected and telemetry present.")
    add_table(doc, ["Service", "Port", "Responsibility"], [
        ("Mosquitto", "8883/TCP", "mTLS broker, ACLs, retained topics/LWT"),
        ("Edge gateway", "5683/UDP", "CoAP validation, mTLS client, shadow, SQLite buffer, simulator"),
        ("Node-RED", "1880/TCP", "MQTT ingest, Influx writes, alerts and auto-shed"),
        ("InfluxDB 2.7", "8086/TCP", "energy_telemetry bucket, 30-day configured retention"),
        ("Grafana 11.1", "3000/TCP", "Provisioned dashboard, 18 panels, 5-second refresh"),
        ("FastAPI WebUI", "8000/TCP", "REST state/control and WebSocket twin"),
        ("Certificate generator", "—", "Idempotently creates local CA/server/client credentials"),
    ], widths=[.90,.65,1.75], font_size=7.0)
    add_caption(doc, "TABLE IV. Local Compose services and responsibilities.")

    add_heading(doc, "IV. EMBEDDED FIRMWARE AND WOKWI MODEL", 1)
    add_heading(doc, "A. Hardware Abstraction and Sampling", 2)
    add_para(doc, "The PlatformIO project targets an ESP32 Arduino environment and a native Unity-test environment. Sensor and actuator interfaces separate policy from GPIO implementation. In Wokwi, three potentiometers map to solar power (0–7.5 kW), load (0–10 kW), and battery SoC (0–100%); a DHT22 supplies temperature. The firmware estimates grid import as `max(load − solar, 0)`, assumes 230 V, and derives current as load power divided by voltage. Thus voltage and current are modeled values, not measurements from dedicated sensors. The actuator HAL maps the critical, HVAC, and EV states to LEDs on D25, D26, and D27; the OLED displays FSM state, SoC, solar, load, temperature, and breaker state. A push button toggles local MANUAL/AUTO_SHED mode.")
    add_para(doc, "This separation has two benefits for the embedded role. First, the finite-state machine consumes a `SensorReading` and returns a `BreakerState` without knowing whether the values came from real ADC/DHT hardware or a test double. Second, actuator outputs can be tested independently from GPIO calls. The sensor HAL marks the current reading valid and uses a cached temperature when a new DHT22 sample is unavailable. The firmware’s assumed constant voltage and derived current are adequate for a control-flow demo but cannot detect actual voltage sag or independent current-sensor faults. The sensor-fault FSM path is therefore exercised primarily through invalid/injected readings and cloud-side mock scenarios, not through every physical sensor channel in Wokwi.")
    add_heading(doc, "B. Non-Blocking Scheduling", 2)
    add_para(doc, "The main loop uses unsigned elapsed-time checks rather than a blocking `delay()`. It samples once per second, polls the shadow every 500 ms, drains the firmware ring buffer every 250 ms, and polls the override button every 50 ms. The DHT22 is read no faster than its approximate two-second interval; the last valid temperature is cached between samples. These design choices keep display updates and actuator policy responsive, although no hard real-time deadline analysis is claimed.")
    add_para(doc, "At each sample tick, the loop reads sensors, applies the optional TinyML hook, updates the FSM, chooses the applied breaker state, builds a contract-shaped telemetry object, encodes it as CBOR, attempts transport, updates the OLED, and logs state/SoC/load/buffer counters to serial. In MANUAL mode, the controller reads the actuator’s applied state rather than overwriting it with the FSM output; in AUTO_SHED mode, the FSM output drives the LEDs. Button edge detection occurs on the 50-ms poll. There is no debouncing state machine beyond that edge check, so a real switch deployment should add a tested debounce policy.")
    add_heading(doc, "C. Five-State Load-Shedding FSM", 2)
    add_para(doc, "The FSM evaluates each sensor reading and returns a state, breaker map, and sensor-fault indicator. NORMAL escalates to WARNING, SHEDDING, or CRITICAL_ISOLATION when any corresponding upper/lower threshold is crossed. WARNING returns to NORMAL only when all normal thresholds recover. SHEDDING returns toward WARNING only when every unshed condition is met. CRITICAL_ISOLATION advances to RECOVERY only when all recovery thresholds are safe; RECOVERY returns to NORMAL only after the stricter recovered thresholds hold. Invalid, non-finite, negative-power, out-of-range SoC/voltage/temperature, or invalid-risk readings fail safe to CRITICAL_ISOLATION. The critical breaker is true in every state; WARNING leaves all three breakers on, SHEDDING turns off EV, and CRITICAL_ISOLATION turns off HVAC and EV.")
    add_para(doc, "The firmware threshold structure uses five sensor dimensions: SoC, load, grid-import estimate, temperature, and risk. WARNING begins if any reading crosses its warning threshold (SoC <40%, load >8 kW, grid import >4 kW, temperature >45 °C, risk >0.60); it returns to NORMAL only if every normal condition is restored (SoC ≥45%, load ≤7.5 kW, import ≤3.5 kW, temperature ≤42 °C, risk ≤0.50). SHEDDING begins at any shedding limit (SoC <25%, load >9 kW, import >5 kW, temperature >60 °C, risk >0.80), and escalation to CRITICAL_ISOLATION occurs at any critical limit (SoC <10%, load >11 kW, import >7 kW, temperature >75 °C, risk >0.95). Recovery thresholds are intentionally lower/higher than the critical-entry limits and normal-recovery criteria are more conservative, creating a hysteresis band. The values are project policy parameters, not grid-code thresholds.")
    add_table(doc, ["State", "Critical", "HVAC", "EV", "Representative entry condition"], [
        ("NORMAL", "ON", "ON", "ON", "All readings within normal band"),
        ("WARNING", "ON", "ON", "ON", "SoC <40%, load >8 kW, risk >0.60, or other warning threshold"),
        ("SHEDDING", "ON", "ON", "OFF", "SoC <25%, load >9 kW, risk >0.80, or shed threshold"),
        ("CRITICAL_ISOLATION", "ON", "OFF", "OFF", "SoC <10%, load >11 kW, risk >0.95, sensor fault, or critical threshold"),
        ("RECOVERY", "ON", "ON", "OFF", "All critical-recovery limits satisfied; EV returns last"),
    ], widths=[.75,.42,.42,.38,1.33], font_size=6.6)
    add_caption(doc, "TABLE V. FSM outputs and representative firmware thresholds. Exact per-variable bands are in `firmware/include/fsm.h`.")
    fsm_fig = ASSETS / "fsm.png"
    create_fsm_figure(fsm_fig)
    add_image(doc, fsm_fig, "Fig. 2. Firmware FSM. Transition tests use all-of conditions for recovery and different escalation/recovery thresholds to reduce relay chatter.", width=3.20)
    add_heading(doc, "D. Encoding and Offline Ring Buffer", 2)
    add_para(doc, "The firmware produces a canonical telemetry object and supports ArduinoJson JSON encoding and a small deterministic CBOR writer. The CBOR map has the same 15 top-level entries as the contract and embeds a three-entry breaker map. A 16-entry ring buffer stores telemetry when the transport reports a failed send; the implementation drops the oldest entry and increments a drop counter when full, then drains FIFO order after connectivity returns. In the current Wokwi build, `StubTransport` reports the send payload length and does not model Wi-Fi, CoAP, broker acknowledgement, or true network reconnection. Its local ring-buffer path is therefore a firmware demonstration, not the durable gateway queue.")
    add_para(doc, "The compact encoder writes map keys in a fixed order and serializes floating-point sensor values as CBOR float32, booleans as native CBOR booleans, and counters/timestamps as unsigned integers. The JSON path uses ArduinoJson and emits the same logical fields. The benchmark’s separate Python CBOR encoder mirrors the firmware field ordering and float width to make per-sample byte counts repeatable. This consistency is important: an encoder benchmark is useful only if the measured structure matches the firmware schema. At a full firmware buffer, oldest-sample eviction favors recent control visibility over preserving all historical telemetry; the dropped count makes that trade-off observable.")
    add_heading(doc, "E. Firmware Integration Boundary", 2)
    add_para(doc, "The TinyML header hook conditionally includes a generated INT8 model header and implements StandardScaler-to-INT8 quantization. It accepts a caller-provided `RiskRunner`; however, `main.cpp` passes null runner/context pointers. Consequently, inference does not execute on the ESP32 and the HAL-provided heuristic risk remains active. Adding the TFLite Micro dependency, allocating an interpreter arena, supplying a runner, and validating timing/RAM on the target are future integration tasks. This distinction also applies to the shadow: `pollShadow()` is scheduled in firmware but the current stub has no MQTT/CoAP implementation from which to retrieve a command.")
    add_para(doc, "PlatformIO declares an ESP32 `esp32dev` environment with Arduino framework libraries for JSON, DHT, and SSD1306 graphics, plus a native Unity environment that excludes the hardware-specific `main.cpp`, HAL implementation, and stub transport. The Wokwi diagram names the same pins used by `board_pins.h`. The repository’s firmware README reports successful compilation and a memory footprint, but the committed generated model header is ignored and the normal fresh-clone path falls back to heuristic risk. Consequently, the model footprint should be read as an export artifact estimate, not evidence that the present firmware image has TFLite Micro inference active.")

    add_heading(doc, "V. CONSTRAINED NETWORKING AND EDGE GATEWAY", 1)
    add_heading(doc, "A. CoAP Ingress and Canonical Validation", 2)
    add_para(doc, "`gateway/coap_mqtt_bridge.py` binds the CoAP server on UDP 5683. `POST /telemetry` accepts JSON or CBOR according to Content-Format, decodes to an object, and applies the shared schema validator. The validator requires all numeric sensor/risk fields, the zone and device ID, a nonnegative sequence number, a permitted FSM state, and the three breaker keys. It enforces SoC and risk ranges and checks basic physical ranges before returning CoAP 2.04 Changed; invalid requests receive 4.00 Bad Request. Missing timestamp and payload-format markers can be supplied by the gateway. `GET /shadow` returns the latest desired state, version, reported view, and delta information; a query parameter selects a zone.")
    add_para(doc, "The decoder recognizes CoAP Content-Format 60 as CBOR, 50 as JSON, and 0 as text/plain; without a declared format it attempts CBOR detection for a leading map/array byte and otherwise parses UTF-8 JSON. This small compatibility surface is practical for the class prototype, but production systems should negotiate content types explicitly and define maximum datagram size, request timeout, replay/sequence policy, and authentication at the field boundary. Schema validation normalizes enum case and numeric values; it does not yet cryptographically authenticate CoAP senders, since the current local CoAP endpoint uses unprotected `coap://` on the isolated lab network.")
    add_heading(doc, "B. MQTT Bridge and Presence", 2)
    add_para(doc, "The Paho MQTT client authenticates to Mosquitto with the edge-gateway certificate and CA, verifies the server, and uses the TLS client context. On connection it subscribes to retained desired-state and OTA-notification topics at QoS 2, then publishes each zone’s retained online status and starts flushing backlog. Telemetry is published at QoS 1; reported shadow is retained at QoS 1. The configured Last Will is `offline_unexpected` on the zone1 status topic because MQTT Last Will is per client connection; explicit graceful shutdown publishes offline_graceful to all three zone topics. The gateway identity has broad read/write rights within `microgrid/#`; individual ESP32, WebUI, Node-RED, and OTA identities are more restricted.")
    add_heading(doc, "C. Versioned Device Shadow", 2)
    add_para(doc, "For each zone, the shadow tracks desired version/source/mode/breakers and reported version/time/FSM/breakers. `delta` is true if any requested breaker differs from reported hardware/simulated state. A stale lower-version write is rejected. Equal-version duplicate content is ignored; equal-version conflicts are resolved by timestamp and then source priority (`nodered` above `webui` above `gateway`), with the winner advanced to the next version. The reported version advances only after the physical/simulated breaker map matches the command. This keeps command intent and observed actuation distinct and gives the WebUI an interpretable convergence signal.")
    add_para(doc, "The shadow starts with all breakers on and source `gateway`, but does not treat that initial value as a real command. On the first report, the observed breaker state becomes the baseline so an uncommanded node does not show a false delta. After a cloud command arrives, each reported update recomputes breaker-by-breaker differences. When the reported map matches desired, the reported version advances to at least the desired version and the delta clears. The implementation uses a re-entrant lock because MQTT callbacks and CoAP request handlers may update shared zone state from different execution contexts. Counters track stale writes, equal-version conflicts, and pending deltas for diagnostics.")
    add_heading(doc, "D. Durable Store-and-Forward", 2)
    add_para(doc, "The gateway’s `OfflineBuffer` uses a SQLite database in WAL mode with `synchronous=FULL`. Each queued item retains topic, payload bytes, QoS, retain flag, timestamp, and retry count. On reconnect, rows are replayed in ascending ID order. A row is deleted only after Paho confirms publish completion; a failure stops the flush so later records cannot overtake the first undelivered record. This software design improves outage handling, but “zero loss” is bounded by the local storage device, database integrity, and correctly reported broker acknowledgements; it is not a formal guarantee under disk destruction or power-loss faults beyond the tested setup.")
    add_para(doc, "The queue handles outbound MQTT messages, while the firmware ring buffer handles locally formed telemetry before a real transport send. They serve different failure domains and should not be conflated. The gateway periodic flush loop attempts replay after reconnect and the MQTT callback launches a flush thread without blocking the Paho network loop. In a long outage, the queue can grow with the incoming rate; the current implementation has no explicit maximum disk quota, age-based expiry, or priority-based eviction. A production design should define admission control, disk-full response, duplicate handling, and whether stale telemetry can be coalesced while preserving command/status events.")
    add_heading(doc, "E. Three-Zone Physics Simulator", 2)
    add_para(doc, "The gateway’s default simulator advances three zone profiles once per second. It samples a deterministic 240-tick daily solar curve, stochastic load surges, battery energy balance, voltage, current, temperature, a heuristic risk score, and a simplified FSM. Each zone’s resulting JSON/CBOR frame is sent through the same local CoAP endpoint as an external node, so the Docker stack exercises schema validation and MQTT forwarding without Wokwi. A desired shadow can override the simulator’s breaker map. This simulator is the source for the live Compose demonstration; it is not a hardware sensor feed or a full electrochemical/network model.")
    add_para(doc, "The three zone profiles vary load scale, solar scale, and initial SoC. The solar curve is clipped to daylight; simulated ticks represent a compressed day, so the visual trend advances faster than wall-clock solar conditions. Load combines diurnal peaks and occasional random surges. Battery state is advanced using net solar-minus-load energy and a configured nominal capacity, then clamped between 5% and 100%. Voltage is a load-dependent nominal estimate with random noise, current is derived from load/voltage, and temperature is a simple function of load and import. The risk value is a hand-written equation based on load, low SoC, and surge intensity; it is not the exported MLP. The simulator currently clamps grid import at zero, so it models import and surplus charging approximately but does not represent negative grid export on this path.")
    add_para(doc, "One reproducibility caveat was found during source inspection: the gateway simulator constructs device IDs using the last two characters of the zone string, which produces values such as `esp32-nodee1`, whereas the frozen example uses `esp32-node01`. This does not prevent the broker and dashboard pipeline from operating, but it is a contract-label mismatch that should be corrected before treating the sample IDs as canonical.")

    add_heading(doc, "VI. CLOUD ANALYTICS, DIGITAL TWIN, AND TINYML", 1)
    add_heading(doc, "A. Node-RED and InfluxDB", 2)
    add_para(doc, "Node-RED loads its flow from the mounted `nodered/flows.json` and uses core nodes only. Its mTLS broker node subscribes to telemetry, status, and reported shadow. Function nodes convert the JSON values into InfluxDB line protocol; an HTTP request node posts to the v2 write endpoint using the configured token, organization, bucket, and second precision. The measurements are `microgrid_telemetry`, `microgrid_status`, `microgrid_shadow_reported`, and `microgrid_alerts`. Tags capture zone and relevant state labels; fields capture electrical values, breaker booleans, version/delta, severity, and alert values. Second-level precision means demonstrations should not publish multiple indistinguishable points for one series in the same second.")
    add_para(doc, "Telemetry writes tag each point with zone, device ID, FSM state, and payload format, then store numeric fields such as solar/load/import, battery, voltage/current/temperature, risk, breakers, and sequence. Status points retain zone/status labels and an integer online field. Reported-shadow points include version, delta, breaker state, and firmware version. Alert line protocol escapes tag and message characters before writing. Keeping the pipeline in core MQTT/function/HTTP/debug nodes avoids an additional custom palette dependency and makes the mounted flow easier to reproduce. The trade-off is that flow logic is encoded in JavaScript function strings in JSON, which is less convenient to unit test than a separately versioned module.")
    add_heading(doc, "B. Automated Shedding and Alerts", 2)
    add_para(doc, "Node-RED evaluates every telemetry event but emits alerts only when a zone crosses an alert tier. It raises a desired command when SoC falls below 25% or `tinyml_risk` exceeds 0.80. The retained QoS 2 command requests critical ON and both flexible breakers OFF; the accompanying message describes the priority as EV first, then HVAC. Recovery requires SoC at least 30%, risk at most 0.60, and an FSM state outside SHEDDING/CRITICAL_ISOLATION. This clear hysteresis prevents repeated command publication while values hover in the intermediate band. Separate warning/critical alerts report battery, risk, overload, sensor range, and unexpected LWT status.")
    add_para(doc, "The cloud rule’s command payload records a monotonically increasing version, Unix timestamp, `source=nodered`, and `mode=AUTO_SHED`. Its function context stores per-zone state and last published version so repeated samples at the same condition do not create a retained command every second. Battery and TinyML risk have explicit warning/critical/recovery bands; overload warning begins at 7.5 kW and critical overload at 9.5 kW; sensor fallback uses voltage, temperature, and current limits. These cloud thresholds are not identical to every threshold in the embedded FSM or the gateway simulator. The components are separately configurable policies sharing the same states and payload contract; an engineering deployment should reconcile them into one reviewed policy matrix before controlling hardware.")
    add_heading(doc, "C. Grafana and FastAPI Digital Twin", 2)
    add_para(doc, "Grafana provisions its InfluxDB data source and an 18-panel dashboard from version-controlled files. It contains per-zone battery SoC and surge-risk gauges, breaker states, online/LWT status, solar/load/grid-import time series, voltage, current, temperature, a Flux threshold table, and alert history. The configured refresh is five seconds. The dashboard is observability, not the control logic itself: actuator decisions originate in the firmware FSM or the Node-RED desired-state rule.")
    add_para(doc, "The FastAPI application maintains an in-memory twin and bridges MQTT callbacks into WebSocket broadcasts. REST endpoints expose health, a complete state snapshot, zone state, and desired-command updates. The browser receives a snapshot on connection followed by telemetry/status/shadow/event/MQTT updates. Operator commands are versioned, retained at QoS 2, and acknowledged only after the publish completes. The WebUI certificate may read telemetry/status/reported state and write desired commands, but may not read the desired topic; until it issues a command, the UI reconstructs desired from reported state and marks it as inferred. This is an intentional least-privilege trade-off.")
    add_para(doc, "The WebUI maintains a bounded in-memory event history and transition flags, evaluates battery/risk/overload/sensor thresholds, deduplicates repeated status and alert events, and computes breaker deltas. Its browser view presents three zones, a selected-zone chart and gauges, online/LWT state, a shadow-sync indicator, command controls, and an event log. WebSocket messages include initial snapshots, telemetry, status, shadow, event, and MQTT-connectivity updates; the REST interface supports health/state/zone retrieval and desired commands. There is no user login or role-based browser access in the current local UI, so exposing port 8000 outside a trusted lab network would be unsafe. Grafana has its own default local administrator credentials, which likewise must be changed outside the demo.")
    grafana = ROOT / "grafana" / "provisioning" / "dashboards" / "evidence" / "grafana_trends_and_alerts.png"
    if grafana.exists():
        add_image(doc, grafana, "Fig. 3. Repository evidence image of the provisioned Grafana time-series, threshold-rule, and alert panels. It is a captured project artifact, not a newly fabricated dashboard.", width=3.20)
    webui = ROOT / "webui" / "evidence" / "webui_dashboard.png"
    if webui.exists():
        add_image(doc, webui, "Fig. 4. Repository evidence image of the FastAPI/WebSocket digital-twin interface with zone telemetry, breaker state, and event information.", width=3.20)
    add_heading(doc, "D. Synthetic TinyML Pipeline", 2)
    add_para(doc, "The TinyML dataset generator creates 6,048 synthetic labeled records across three zones and seven features: solar, load, net grid value, SoC, voltage, current, and temperature. Four classes are normal, peak_surge, battery_critical, and sensor_fault. The generator uses programmed ranges and physical-style equations, including diurnal solar and load profiles, then deliberately injects sensor faults. A stratified random 80/20 split yields 4,838 training and 1,210 test records. The training pipeline standardizes features and fits an MLPClassifier with 7–16–8–4 layers, ReLU hidden activations, Adam, early stopping, and seed 42. The exporter constructs a full-integer INT8 TFLite flatbuffer and checks predictions on the same held-out split.")
    add_para(doc, "The generator allocates approximate class priors of 52% normal, 20% peak surge, 15% battery critical, and 13% sensor fault. Peak-surge examples raise load and introduce voltage sag/temperature rise; battery-critical examples lower SoC; sensor-fault examples corrupt one or more channels, including impossible voltage/temperature, negative power, current mismatch, or stuck readings. These are labeled rules chosen to produce testable categories. Because both training and test rows are sampled from the same generator, the split tests implementation repeatability rather than resilience to a new household, season, sensor calibration, or unseen operating regime. The risk field is `P(peak_surge)` from the four-class model; it is not the probability of any possible grid fault.")
    add_para(doc, "The Python inference service supports float weights and an INT8 LiteRT interpreter when generated artifacts and dependencies are present. `webui/mock_publisher.py` attempts to use that service and falls back to a heuristic if the model files are missing. The default gateway `ZoneSimulator`, by contrast, calculates risk directly from handcrafted load/SoC/surge terms. The WebUI itself consumes the risk field supplied by its MQTT publisher and uses the configured alert threshold. This separation is why the dashboard’s risk gauge should be described as a reported feature rather than proof that the ESP32 executes the trained neural network.")
    add_para(doc, "The committed metrics report 99.6694% accuracy, 99.5289% macro F1, and 99.6677% weighted F1 for both float and INT8 versions, with 100% sample-level prediction agreement on this test split. The confusion matrix contains four errors: two sensor_fault readings predicted normal and two predicted peak_surge. The flatbuffer is 1,832 bytes; estimated activation storage is 35 bytes and explicitly excludes the TFLite Micro interpreter/tensor arena. Since class labels are generated by known rules and the test split is random from the same generator, these results demonstrate implementation consistency and separability of synthetic regimes—not generalization to real feeder data. In addition, the standard gateway simulator computes a heuristic risk score; the Wokwi firmware passes a null runner. The INT8 model is not currently executing in the ESP32 or the default gateway simulator.")
    tinyfig = ROOT / "tinyml" / "evidence" / "confusion_matrix.png"
    if tinyfig.exists():
        add_image(doc, tinyfig, "Fig. 5. Four-class confusion matrix from the synthetic held-out test split (n = 1,210); the result is not field validation.", width=3.15)

    add_heading(doc, "VII. SECURITY, DEVOPS, OTA, AND ETHICS", 1)
    add_heading(doc, "A. Certificate-Based Broker Security", 2)
    add_para(doc, "A one-shot Alpine service runs the certificate-generation script. It creates a local root CA, a Mosquitto server certificate with container/localhost SANs, and distinct client identities for the edge gateway, Node-RED, WebUI, ESP32 node, and OTA publisher. Mosquitto listens only on 8883, requires a client certificate, uses the certificate common name as username, rejects anonymous access, and loads an ACL file. The ACL limits the ESP32 to its zone telemetry/status/reported topics and reads of its desired/update topics; Node-RED and WebUI can read telemetry/status/reported and write desired; the OTA publisher can only write update notifications. The gateway currently receives `microgrid/#` read/write because it bridges all zones and control topics. This identity model narrows command authority but does not replace certificate rotation/revocation or production key custody.")
    add_para(doc, "The security test script is designed to exercise unauthenticated and rogue-CA rejection, valid client logins, allowed telemetry publication, denied ESP32 desired-topic writes, allowed WebUI control, and OTA-publisher write/read boundaries. The script runs against a live local broker and requires its certificate files and Python cryptography/Paho dependencies. The threat model maps controls to STRIDE categories: identity certificates address spoofing; TLS and ACLs address transport tampering and unauthorized commands; timestamps/version/source support auditability; TLS and no-read ACL on the OTA identity reduce information exposure; the SQLite queue and local FSM support availability; and CI’s tracked-secret check reduces repository leakage. These controls are verified at broker/software level, not penetration-tested against a hardened production network.")
    add_table(doc, ["Identity", "Read", "Write"], [
        ("edge-gateway", "microgrid/#", "microgrid/#"),
        ("esp32-node01", "zone1 shadow/desired, ota/notify", "zone1 telemetry, status, shadow/reported"),
        ("nodered", "all-zone telemetry/status/reported", "all-zone shadow/desired"),
        ("webui", "all-zone telemetry/status/reported", "all-zone shadow/desired"),
        ("ota-publisher", "none", "all-zone ota/notify"),
    ], widths=[.78,1.18,1.32], font_size=6.7)
    add_caption(doc, "TABLE VI. Mosquitto ACL summary, abridged from the version-controlled ACL matrix.")
    add_heading(doc, "B. Threat Model and Operational Boundaries", 2)
    add_para(doc, "The repository’s STRIDE table identifies spoofing, tampering, repudiation, information disclosure, denial of service, and privilege escalation risks. Implemented controls include client certificates, broker-side topic ACLs, command source/version/timestamp, a durable outbound queue, LWT presence, update signatures and hashes, and CI secret checks. Privacy notes emphasize aggregate zone metrics and pseudonymous device identifiers; InfluxDB retention is configured to 30 days. The local CoAP link remains plaintext and should be treated as an isolated simulation boundary. The root CA private key is generated locally and ignored by Git; production deployment would require protected key storage, rotation, revocation, secure boot/flash encryption, authenticated CoAPS or an equivalent protected field link, and hardened UI access. Default local passwords are development defaults, not safe public credentials.")
    add_table(doc, ["Threat", "Example in this system", "Current control", "Residual concern"], [
        ("Spoofing", "Rogue node publishes telemetry", "Client X.509 cert; anonymous disabled", "CA/private-key custody and revocation"),
        ("Tampering", "Unauthorized breaker command", "TLS plus per-CN topic ACL", "CoAP field hop is plaintext"),
        ("Repudiation", "Disputed operator command", "Source, version, timestamp; broker/app logs", "No tamper-proof audit store"),
        ("Disclosure", "Unauthorized telemetry read", "TLS and restrictive subscriber ACLs", "Local dashboards lack user login"),
        ("DoS/availability", "Broker outage or lossy link", "QoS/LWT, SQLite FIFO, local FSM", "Disk-full and field-link DoS tests absent"),
        ("Privilege escalation", "Sensor publishes OTA or desired", "ACL denies those writes", "Gateway identity is intentionally broad"),
    ], widths=[.50, .92, 1.05, .91], font_size=6.4)
    add_caption(doc, "TABLE XI. Selected STRIDE threats, existing mitigations, and residual risks.")
    add_heading(doc, "C. Signed A/B OTA Model", 2)
    add_para(doc, "`sign_ota.py` hashes a firmware image with SHA-256 and signs the image bytes using RSA-2048/PKCS#1 v1.5 with SHA-256. `ota_publish.py` sends the JSON manifest on a zone OTA topic using the OTA-publisher certificate. `ota_verify.py` models an A/B partition manager: it first checks the minimum SoC, then digest and signature, writes a simulated inactive slot, runs a caller-provided health check, and returns to the previous slot if the test fails. Unit tests cover valid commit, low-battery defer, one-byte tampering, forged signature, and failed health-check rollback. This verifier stores slots in Python objects; the repository does not include an ESP32 bootloader/partition-flash implementation or a running binary download server. Therefore the report describes a signed OTA verification prototype, not an operational OTA deployment on the Wokwi/ESP32 target.")
    add_heading(doc, "D. CI and Reproducibility", 2)
    add_para(doc, "GitHub Actions checks repository hygiene and Compose configuration, installs Python dependencies, runs OTA/gateway/TinyML tests, and conditionally runs native Unity tests and the ESP32 PlatformIO build. The CI has a compileall step marked `|| true`, so that particular syntax-check command is non-blocking; the unit tests and actual firmware build are the stronger checks. Certificate and environment files are ignored, as are generated TinyML artifacts and database volumes. The README documents a fresh-clone Compose workflow and local ports. A local deployment must still replace default passwords and protect secrets outside the repository.")
    add_para(doc, "The certificate-generation script is idempotent for existing credentials and creates 2048-bit RSA keys with one-year certificates. It adjusts file ownership and permissions for Mosquitto and Node-RED inside their containers; locally generated client private keys are excluded from Git. The threat model proposes certificate rotation before expiry and a production CRL, but a revocation list is not configured in the current Mosquitto file. CI’s tracked-file guard checks that `.env`, private keys, cert directories, and lecture materials are not committed. These repository hygiene controls reduce accidental leakage but do not protect secrets already copied to a developer workstation or a public deployment.")
    add_heading(doc, "E. Ethics and Safe Use", 2)
    add_para(doc, "Smart-meter time series can reveal occupancy and routines even without names or GPS. The prototype uses zone-scoped identifiers and aggregate energy features, but a production operator would still need access controls, retention limits, purpose limitation, and a privacy review. Safety policy is also application-specific: keeping a “critical” breaker energized is only a software rule here; no electrical interlock, certified protection relay, or medical-load assurance is implemented. The user interface should be understood as a supervisory demo, not authority to switch a real feeder.")

    add_heading(doc, "VIII. EXPERIMENTAL METHOD AND RESULTS", 1)
    add_heading(doc, "A. Evaluation Setup", 2)
    add_para(doc, "The repository bundles four independent evidence classes. Firmware payload and FSM benchmarks are generated by a Python mirror and deterministic telemetry samples. Network-protocol results come from a deterministic hardware-free link model. TinyML results come from the synthetic dataset and stratified held-out split. Security/OTA results combine local broker connection measurements with a Python in-memory partition model. These measurements answer narrow prototype questions; only the Compose end-to-end path exercises the integrated gateway→broker→Node-RED→InfluxDB/Grafana/WebUI services. They should not be pooled as though they were measurements from one physical microgrid.")
    add_para(doc, "All quantitative tables in this section are transcribed from committed CSV/JSON result artifacts or the project’s evidence notes. The payload benchmark uses 500 deterministic samples and compares the project-shaped JSON and CBOR encoders. Its airtime and energy values apply an assumed bitrate and transmit power. The protocol experiment uses 400 frames per protocol/loss case, a seed of 2026, equal JSON/CBOR alternation, fixed protocol delay parameters, and a random loss/ack model with a maximum of three retries. It does not open a CoAP or MQTT socket for the protocol timing table. TinyML uses a fixed random seed and a stratified test split. The connection benchmark opens localhost sockets and performs actual TLS client authentication for the full handshake measurement; OTA cases are executed against the software model. This separation makes the evidence easier to interpret and prevents synthetic numbers from being mistaken for instrumented device results.")
    add_heading(doc, "B. JSON/CBOR Payload and FSM Timing", 2)
    add_para(doc, "For 500 contract-shaped samples, the committed payload benchmark reports a 315.48-byte mean compact JSON object and a 248.40-byte mean CBOR object. The absolute reduction is 67.08 bytes, or 21.26%. Under the benchmark’s assumed 250-kbit/s link and 100-mW transmit-power model, estimated airtime is 10.0954 ms for JSON and 7.9488 ms for CBOR; estimated per-message transmit energy is 1,009.54 μJ and 794.88 μJ, respectively. These energy values are calculations using assumptions, not power-analyzer readings. A separate 10,000-update Python FSM mirror reports 3.28 μs mean and 5.50 μs p95 update time; transition tick counts are 1 for normal/warning/shedding/critical/fault cases, two ticks from critical to recovery, and three from recovery to normal. The FSM timing does not measure compiled ESP32 execution.")
    add_para(doc, "The comparison isolates application payload serialization and does not include Wi-Fi association, TCP/TLS session setup, MQTT topic strings, CoAP retransmission, radio sleep/wake energy, packet aggregation, or battery conversion losses. The expected benefit is lower bytes per telemetry sample on a constrained link. The observed 21.26% size reduction is schema-specific because field names remain text keys in the project’s CBOR map; integer-key CBOR or a versioned compact schema could reduce bytes further but would require a coordinated contract migration and careful decoder compatibility. Conversely, TLS framing and acknowledgements can dominate the marginal payload savings for small messages.")
    add_table(doc, ["Measure", "JSON", "CBOR", "Interpretation"], [
        ("Mean payload", "315.48 B", "248.40 B", "−67.08 B / −21.26%"),
        ("Estimated airtime", "10.0954 ms", "7.9488 ms", "Assumes 250 kbit/s"),
        ("Estimated TX energy", "1,009.54 μJ", "794.88 μJ", "Assumes 100 mW"),
        ("FSM mirror latency", "—", "3.28 μs mean; 5.50 μs p95", "Python mirror, 10,000 updates"),
    ], widths=[.91,.73,.85,.79], font_size=6.7)
    add_caption(doc, "TABLE VII. Payload and model-based FSM benchmark results from `payload_size_summary.json`.")
    payload_plot = ROOT / "benchmarks" / "payload_size_benchmark.png"
    if payload_plot.exists():
        add_image(doc, payload_plot, "Fig. 6. Repository payload-size benchmark plot; airtime and energy annotations rely on the stated link and transmit-power assumptions.", width=3.12)
    add_heading(doc, "C. Protocol Reliability under Simulated Loss", 2)
    add_para(doc, "The network benchmark creates canonical payloads from the zone simulator, alternates JSON and CBOR, and passes them through a deterministic probabilistic loss model. It compares CoAP-NON, CoAP-CON, MQTT QoS 0, QoS 1, and QoS 2 at 0%, 5%, 15%, and 25% loss, with up to three retries. Fixed base delay, round-trip-time, acknowledgement, header, and exponential-backoff assumptions are specified in `network_protocol_bench.py`. At 15% link loss, non-confirmable protocols lose more messages, while the confirmable/reliable models trade additional retries and latency for higher delivery ratios. MQTT QoS 2’s 4-way exchange has the highest modeled p95 latency. Since these values arise from a software model rather than packet capture or a radio test, they are comparative simulation outputs, not field-network measurements.")
    add_para(doc, "At 25% modeled loss, CoAP-NON PDR falls to 72.5%, CoAP-CON reaches 97.0%, MQTT QoS 0 reaches 76.5%, MQTT QoS 1 reaches 94.75%, and MQTT QoS 2 reaches 93.25% under the benchmark’s configured retry limits. CoAP-CON p95 is 95.48 ms, MQTT QoS 1 p95 is 162.83 ms, and MQTT QoS 2 p95 is 370.93 ms. The apparent reliability benefit therefore comes with tail-latency and retransmission costs. QoS levels describe delivery semantics between MQTT client and broker; they do not prove that the application’s breaker changed. The separate desired/reported shadow is required to observe actuation convergence.")
    add_table(doc, ["Protocol", "PDR", "p95 latency", "Retransmissions", "At 15% simulated loss"], [
        ("CoAP-NON", "83.75%", "7.92 ms", "0", "No confirmation"),
        ("CoAP-CON", "99.75%", "94.58 ms", "147", "Confirmable, exponential backoff"),
        ("MQTT QoS 0", "86.75%", "14.41 ms", "0", "At-most-once"),
        ("MQTT QoS 1", "99.00%", "161.82 ms", "147", "PUBACK/retry model"),
        ("MQTT QoS 2", "99.50%", "250.47 ms", "720", "Four-step exchange model"),
    ], widths=[.68,.46,.60,.67,.87], font_size=6.25)
    add_caption(doc, "TABLE VIII. Selected protocol-model results at 15% packet loss; 400 packets per scenario.")
    pdr_plot = ROOT / "benchmarks" / "plots" / "network_qos_pdr.png"
    latency_plot = ROOT / "benchmarks" / "plots" / "network_qos_latency.png"
    if pdr_plot.exists():
        add_image(doc, pdr_plot, "Fig. 7. Packet delivery ratio under modeled loss; retransmission schemes improve modeled delivery with latency cost.", width=3.12)
    if latency_plot.exists():
        add_image(doc, latency_plot, "Fig. 8. Modeled p95 delivery latency across protocol and loss scenarios.", width=3.12)
    add_heading(doc, "D. TinyML Held-Out Synthetic Evaluation", 2)
    add_para(doc, "The test set contains 1,210 synthetic readings. Float and INT8 accuracy are 99.67%; macro precision is 99.72%, macro recall 99.35%, macro F1 99.53%, and weighted F1 99.67%. Float/INT8 prediction agreement is reported as 100%. The confusion matrix shows perfect classification for normal, peak_surge, and battery_critical within this split, while four sensor_fault rows are assigned to normal or peak_surge. The exported TFLite file is 1.79 KB, with 35 bytes estimated for input/hidden/output activations before interpreter overhead. The controlled synthetic distributions make the pipeline reproducible, but also limit external validity: independent real feeder traces, temporal holdout, zone holdout, sensor calibration, and drift testing are future work.")
    add_table(doc, ["Metric", "Float MLP", "INT8 TFLite"], [
        ("Accuracy", "99.6694%", "99.6694%"),
        ("Macro precision", "99.7166%", "99.7166%"),
        ("Macro recall", "99.3506%", "99.3506%"),
        ("Macro F1", "99.5289%", "99.5289%"),
        ("Weighted F1", "99.6677%", "99.6677%"),
        ("Prediction agreement", "—", "100% on same test split"),
    ], widths=[1.23,.83,1.22], font_size=7.0)
    add_caption(doc, "TABLE IX. TinyML metrics from the committed synthetic-data test report (n=1,210).")
    add_heading(doc, "E. Broker and OTA Verification", 2)
    add_para(doc, "The security benchmark ran 30 local connection trials for a plain TCP connect baseline and a full certificate-authenticated TLS connection to the broker; the recorded means are 3.812 ms and 14.319 ms, respectively. The comparison includes different handshake work and is not an isolated CPU-cost measurement. The OTA benchmark uses a generated 4-KB byte array and an in-memory verifier over 50 iterations per scenario. Mean times are 0.114 ms for valid commit, 0.011 ms for SHA-256 tamper rejection, 0.119 ms for forged-signature rejection, and 0.115 ms for health-check rollback. They measure Python cryptographic/manager paths on the host, not ESP32 flash or boot time.")
    add_para(doc, "The full mTLS figure includes server certificate validation and client certificate authentication on the localhost broker; the plain TCP baseline measures socket establishment to the same port without completing TLS. It is therefore a practical setup comparison for the selected local stack, not a pure estimate of cryptographic CPU overhead. The simulated A/B verifier starts with active slot A and uses an inactive slot for a signed image. A failed minimum-SoC gate defers the update; a hash or signature failure rejects it; a failed health check switches active state back to the prior slot. The tests verify those state transitions, but they do not time flash erase/write cycles, bootloader checks, radio download, or power-loss interruption on an ESP32.")
    add_table(doc, ["Operation", "Trials", "Mean", "p95", "Meaning"], [
        ("TCP connect baseline", "30", "3.812 ms", "14.587 ms", "Socket setup only"),
        ("Full mTLS handshake", "30", "14.319 ms", "19.414 ms", "Local broker, cert-authenticated TLS"),
        ("OTA valid commit", "50", "0.114 ms", "0.166 ms", "In-memory A→B model"),
        ("Tampered digest reject", "50", "0.011 ms", "0.018 ms", "SHA-256 mismatch"),
        ("Forged signature reject", "50", "0.119 ms", "0.179 ms", "RSA verification failure"),
        ("Health-check rollback", "50", "0.115 ms", "0.153 ms", "In-memory B→A model"),
    ], widths=[.90,.38,.54,.54,.92], font_size=6.45)
    add_caption(doc, "TABLE X. Security connection and simulated OTA measurements from the committed CSV artifacts.")
    sec_plot = ROOT / "benchmarks" / "security_ota_benchmark.png"
    if sec_plot.exists():
        add_image(doc, sec_plot, "Fig. 9. Local mTLS connection timing and simulated A/B verifier timing.", width=3.14)
    add_heading(doc, "F. Integration and Test Evidence", 2)
    add_para(doc, "The role-three evidence notes record a 16/16 live smoke-test pass for frontend assets, WebUI health, Node-RED flow count, InfluxDB/Grafana structure, metrics, deterministic inference, REST/WebSocket behavior, telemetry-to-Influx path, LWT, desired-state round trip, auto-shed and release, and a Grafana Flux query. Those notes are repository-maintained evidence; this report build did not rerun that state-changing smoke suite. In the present Windows/Python 3.14 environment, the gateway unit suite produced 18 passes and two failures in CoAP endpoint/run-loop tests because the installed aiocoap transport attempted to bind an out-of-range auxiliary WebSocket port. OTA and TinyML tests could not be collected by the host interpreter because `cryptography` and `pandas` were unavailable. These host test-environment results are disclosed rather than converted into a blanket “all tests pass” claim. The running Docker stack itself reported the WebUI MQTT health state as connected during preparation of this report.")
    add_para(doc, "The repository also includes an mTLS/ACL verification script that connects to the live broker and tests anonymous/rogue certificate rejection, valid identities, permitted telemetry and desired writes, and denied topic operations. Its execution depends on the generated local certificates and cryptography/Paho dependencies. Native Unity tests are configured in PlatformIO and the CI workflow runs them when test sources are present; the exact scope of a local build should be reported with the toolchain version and command output. Reproducible verification is part of the deliverable: a reviewer should be able to start the stack, inspect container health, send a known scenario, and observe the resulting status/telemetry/shadow data in both the API and dashboard.")

    add_heading(doc, "IX. DISCUSSION, LIMITATIONS, AND FUTURE WORK", 1)
    add_heading(doc, "A. What the Prototype Demonstrates", 2)
    add_para(doc, "The implementation demonstrates that multiple course layers can share one explicit payload/topic contract: a local policy engine, a constrained-protocol gateway, a certificate-authenticated broker, cloud ingestion, time-series storage, observability, and an operator view. It demonstrates stateful control semantics rather than merely plotting a static reading: desired commands are versioned, retained, applied by the default simulator, reported back, and compared for delta. It also shows how a local fail-safe FSM and a cloud-side policy can coexist, and how reliability, security, and observability concerns affect design choices. The two benchmark families illustrate separate trade-offs: compact encoding saves payload bytes; acknowledgement/retry raises delivery probability while increasing modeled latency and overhead.")
    add_heading(doc, "B. Known Limitations", 2)
    add_bullet(doc, "No physical ESP32/relay grid was used for the reported live dashboard; the Compose gateway’s built-in simulator supplies the three-zone feed.")
    add_bullet(doc, "Wokwi runs the firmware with a transport stub and is not end-to-end connected to the Compose gateway.")
    add_bullet(doc, "TinyML labels and test examples are synthetic; the high test score does not establish real-world predictive accuracy. The firmware passes no TFLite Micro runner.")
    add_bullet(doc, "The OTA verifier is a Python in-memory A/B partition model. It does not download and flash a real binary onto an ESP32 bootloader.")
    add_bullet(doc, "The protocol benchmark is a seeded software loss/latency model. Its assumed RTTs, retry rules, header sizes, and backoff schedule are not measured from a deployed radio.")
    add_bullet(doc, "CoAP on UDP 5683 is plaintext in the local stack; the broker mTLS boundary does not secure the device-to-gateway hop.")
    add_bullet(doc, "Gateway simulator device-ID formatting differs from the frozen example; its grid import is clamped nonnegative, so that path does not represent solar export.")
    add_bullet(doc, "The WebUI and Node-RED interfaces are local development services without an application-user authentication layer; firewalling and deployment hardening remain necessary.")
    add_heading(doc, "C. Future Work", 2)
    add_para(doc, "The next engineering stage should first close integration gaps: replace `StubTransport` with a real CoAP client (or a Wokwi-supported network bridge), test the firmware through the gateway contract, correct the simulator device identifier, and define a consistent signed grid-power convention for import/export. Embedded inference can then be completed by integrating TFLite Micro, budgeting the tensor arena and stack, measuring inference latency and energy on target, and adding a real runner test. OTA should be connected to an actual signed artifact delivery and ESP32 A/B boot mechanism with rollback verification. Evaluation should use independent time/zone splits, real or openly licensed feeder traces, and a packet-capture-based network experiment. Security improvements include DTLS/CoAPS for the field hop, production key storage, revocation, credential rotation automation, authenticated operator access, and deployment secrets management. Finally, control policy should be reviewed against electrical and human-safety requirements before any physical actuation.")
    add_heading(doc, "X. CONCLUSION", 1)
    add_para(doc, "SmartGrid-Twin is a reproducible, simulation-first IoT prototype for prioritized microgrid load management. Its firmware FSM, Wokwi circuit, CoAP/MQTT gateway, versioned shadow, SQLite queue, Node-RED ingestion and rules, InfluxDB/Grafana observability, WebSocket digital twin, security controls, TinyML workflow, and OTA verifier provide a broad full-stack course implementation. The CBOR benchmark reports a 21.26% mean payload reduction; the synthetic INT8 classifier reports 99.67% accuracy on its held-out generated split; network and OTA results are explicitly model-based or host-based. These results should be interpreted within those methods. Most importantly, the report distinguishes the functioning Compose simulator path from the separate Wokwi firmware path and marks the unfinished TFLite Micro and physical OTA integrations. With those limits stated, the project is a useful foundation for hardware-in-the-loop, field-data, and security-hardening work.")
    add_heading(doc, "ACKNOWLEDGMENT", 1)
    add_para(doc, "The team acknowledges the SE461T course project framework and the guidance of Engr. Dr. Bilal Ashfaq Ahmed. Equal role allocation and contribution statements are subject to review and signature by the four team members.", first_line=0)


def add_references(doc):
    add_heading(doc, "REFERENCES", 1)
    refs = [
        "[1] Z. Shelby, K. Hartke, and C. Bormann, “The Constrained Application Protocol (CoAP),” IETF RFC 7252, Jun. 2014, doi: 10.17487/RFC7252.",
        "[2] C. Bormann, M. Ersue, and A. Keränen, “Terminology for Constrained-Node Networks,” IETF RFC 7228, May 2014, doi: 10.17487/RFC7228.",
        "[3] A. Banks and R. Gupta, Eds., “MQTT Version 3.1.1,” OASIS Standard, Oct. 2014; approved errata, Dec. 2015.",
        "[4] C. Bormann and P. Hoffman, “Concise Binary Object Representation (CBOR),” IETF RFC 8949, Dec. 2020, doi: 10.17487/RFC8949.",
        "[5] E. Rescorla, “The Transport Layer Security (TLS) Protocol Version 1.3,” IETF RFC 8446, Aug. 2018, doi: 10.17487/RFC8446.",
        "[6] D. Cooper et al., “Internet X.509 Public Key Infrastructure Certificate and Certificate Revocation List (CRL) Profile,” IETF RFC 5280, May 2008, doi: 10.17487/RFC5280.",
        "[7] K. Stouffer et al., “Guide to Operational Technology (OT) Security,” NIST Special Publication 800-82 Rev. 3, Sep. 2023, doi: 10.6028/NIST.SP.800-82r3.",
        "[8] OWASP Foundation, “OWASP Internet of Things (IoT) Top 10,” 2018. [Online]. Available: https://owasp.org/www-project-internet-of-things/.",
        "[9] H. Farhangi, “The path of the smart grid,” IEEE Power and Energy Magazine, vol. 8, no. 1, pp. 18–28, Jan.–Feb. 2010, doi: 10.1109/MPE.2009.934876.",
        "[10] R. H. Lasseter, “MicroGrids,” in Proc. IEEE Power Engineering Society Winter Meeting, vol. 1, 2002, pp. 305–308, doi: 10.1109/PESW.2002.985003.",
        "[11] A. Gopstein, C. Nguyen, C. O’Fallon, N. Hastings, and D. Wollman, “NIST Framework and Roadmap for Smart Grid Interoperability Standards, Release 4.0,” NIST Special Publication 1108r4, Feb. 2021, doi: 10.6028/NIST.SP.1108r4.",
        "[12] R. David et al., “TensorFlow Lite Micro: Embedded Machine Learning for TinyML Systems,” Proc. Machine Learning and Systems, vol. 3, 2021, pp. 800–811.",
        "[13] Espressif Systems, “ESP32 Series Datasheet,” Espressif Systems, online documentation, accessed Dec. 31, 2026.",
        "[14] PlatformIO, “PlatformIO Core Documentation,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://docs.platformio.org/.",
        "[15] Eclipse Foundation, “Eclipse Mosquitto Documentation,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://mosquitto.org/documentation/.",
        "[16] Node-RED, “Node-RED User Guide,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://nodered.org/docs/.",
        "[17] InfluxData, “InfluxDB OSS v2 Documentation,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://docs.influxdata.com/influxdb/v2/.",
        "[18] Grafana Labs, “Provision Grafana,” Grafana Documentation, accessed Dec. 31, 2026. [Online]. Available: https://grafana.com/docs/grafana/latest/administration/provisioning/.",
        "[19] Docker, “Docker Compose Documentation,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://docs.docker.com/compose/.",
        "[20] FastAPI, “FastAPI Documentation,” online documentation, accessed Dec. 31, 2026. [Online]. Available: https://fastapi.tiangolo.com/.",
        "[21] BSSE23069 and SmartGrid-Twin team, “SmartGrid-Twin: SE461T SP-02 source repository,” GitHub, main branch, commit 705908c82c4c7e63d803bdc2eee496b674307912, Dec. 28, 2026. [Online]. Available: https://github.com/BSSE23069/SmartGrid-Twin.",
        "[22] SmartGrid-Twin team, “SE461T SP-02 Interface Contract—Frozen v1.0,” repository documentation, docs/INTERFACE_CONTRACT.md, accessed Dec. 31, 2026.",
        "[23] SmartGrid-Twin team, “Threat Model, Security Architecture & GDPR Compliance,” repository documentation, security/THREAT_MODEL.md, accessed Dec. 31, 2026.",
        "[24] SmartGrid-Twin team, “Project Execution Plan & Team Work Division,” repository documentation, docs/TEAM_WORK_DIVISION.md, accessed Dec. 31, 2026.",
    ]
    for ref in refs:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(.15)
        p.paragraph_format.first_line_indent = Inches(-.15)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.0
        fmt_run(p.add_run(ref), size=7.7)


def add_contribution_matrix(doc):
    sec = section_break(doc, WD_SECTION.NEW_PAGE, 1)
    add_heading(doc, "APPENDIX A — CONTRIBUTION MATRIX AND MEMBER SIGNATURES", 1)
    add_para(doc, "The table below reproduces the four-role, equal-share allocation in the team’s planning document and adds the planned report/video assignments. Muhammad Zubair Akhter’s row carries a typed electronic signature entered at his request on 31 December 2026; it is not a handwriting image. The other members’ signature/date fields remain blank for their own review and signature. All members should confirm that assigned work accurately reflects their actual contribution before final submission.", size=9.2, first_line=0)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(7)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt_run(p.add_run("SIGNED ELECTRONICALLY:  /s/ Muhammad Zubair Akhter  ·  BSSE23079  ·  31 December 2026"),
            size=11.2, bold=True, color=NAVY)
    rows = [
        ("Jamshed Ahmed\nBSSE23012", "Role 3 — Cloud pipeline, Node-RED, Grafana, WebUI, TinyML; nodered/, grafana/, webui/, tinyml/.", "Report: II, VI, VIII-C. Video: Role 3 cloud/dashboard/TinyML segment (~40 s).", "25%", "Signature: ____________________\nDate: ________________________"),
        ("Muhammad Zubair Akhter\nBSSE23079", "Role 2 — CoAP/MQTT gateway, schema, shadow, SQLite buffer, zone simulator; gateway/ and network protocol benchmark.", "Report: II, V, VIII-B. Video: Role 2 gateway/network segment (~40 s; CoAP/MQTT, shadow, offline queue).", "25%", "/s/ Muhammad Zubair Akhter\n31 December 2026"),
        ("Numan\nBSSE23069", "Role 4 — mTLS, ACLs, threat model, CI/CD, signed OTA, QA, Compose/repo hygiene.", "Report: I, III, VII, VIII-D. Video: introduction, security/OTA, and closing segment (~40 s total).", "25%", "Signature: ____________________\nDate: ________________________"),
        ("Ahmed Umer Khan\nBSSE23008", "Role 1 — Embedded firmware, HAL, FSM, Wokwi; firmware/include and firmware/src; Wokwi circuit; payload/FSM benchmark.", "Report: IV, VIII-A, IX. Video: Role 1 firmware/Wokwi segment (~40 s).", "25%", "Signature: ____________________\nDate: ________________________"),
    ]
    add_table(doc, ["Team member / roll no.", "Assigned role and artifacts", "Assigned report/video contribution", "Share", "Signature / date"], rows,
              widths=[1.10,2.08,1.88,.40,1.65], font_size=7.5)
    add_para(doc, "Attestation: Each signer confirms their own row and the team’s equal-share allocation. The signed entry above is a typed electronic signature, not a scanned or handwritten signature. The GitHub username column from the planning template is omitted because the repository metadata does not verify a unique username for every contributor; usernames should be added only after each member confirms them.", size=8.7, first_line=0)
    add_para(doc, "Instructor: Engr. Dr. Bilal Ashfaq Ahmed  ·  Course: SE461T Internet of Things  ·  Project: SP-02 SmartGrid-Twin", size=8.7, italic=True, first_line=0)


def main():
    doc = setup_document()
    add_title_block(doc)
    section_break(doc, WD_SECTION.CONTINUOUS, 2)
    add_body(doc)
    add_references(doc)
    add_contribution_matrix(doc)
    # Update document properties and force Word to refresh PAGE fields.
    doc.core_properties.title = "SmartGrid-Twin IEEE-Style Project Report"
    doc.core_properties.subject = "SE461T SP-02 Smart Microgrid Energy Management and Digital Twin"
    doc.core_properties.author = "SmartGrid-Twin Team"
    doc.core_properties.keywords = "SmartGrid-Twin, microgrid, IoT, CoAP, MQTT, TinyML, digital twin"
    settings = doc.settings._element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)
    doc.save(DOCX_PATH)
    print(DOCX_PATH)
    print("approx_words", sum(len(p.text.split()) for p in doc.paragraphs))


if __name__ == "__main__":
    main()
