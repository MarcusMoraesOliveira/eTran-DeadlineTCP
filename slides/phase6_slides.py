# Phase 6 slides (10-15). Executed by make_pptx.py in its namespace: uses its
# helpers (new_slide, header, footer, text, rect, arrow, svgtext) and palette C.
# Numbers: ~/phase6_results/summary.md and flows.csv (phase6_report.py), 2026-11-26.


def table(s, rows, widths, y, row_h=56, hl_rows=(), mono_from=1, colors=None):
    """Table in the style of slide 7: header row in mono, bottom rules only."""
    tshape = s.shapes.add_table(len(rows), len(widths), E(80), E(y), E(sum(widths)), E(row_h * len(rows)))
    tbl = tshape.table
    tblPr = tshape._element.graphic.graphicData.tbl.tblPr
    for attr in ("bandRow", "firstRow"):
        tblPr.set(attr, "0")
    style = tblPr.find(qn("a:tableStyleId"))
    if style is not None:
        style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
    for j, wd in enumerate(widths):
        tbl.columns[j].width = E(wd)
    for i, row in enumerate(rows):
        tbl.rows[i].height = E(row_h)
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(C["asoft"] if i in hl_rows else C["white"])
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = E(14)
            tf = cell.text_frame
            tf.text = ""
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text = val
            f = r.font
            if i == 0:
                f.name, f.size, f.color.rgb = MONO, Pt(13 * 0.75), rgb(C["ink3"])
            else:
                f.name = MONO if j >= mono_from else SANS
                f.size = Pt(19 * 0.75)
                col = (colors or {}).get((i, j), "ink")
                f.bold = col != "ink"
                f.color.rgb = rgb(C[col])
            tcPr = cell._tc.get_or_add_tcPr()
            for side in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
                ln = etree.SubElement(tcPr, qn(side))
                if side == "a:lnB":
                    ln.set("w", str(9525))
                    sf = etree.SubElement(ln, qn("a:solidFill"))
                    c_ = etree.SubElement(sf, qn("a:srgbClr"))
                    c_.set("val", C["rule"])
                else:
                    ln.set("w", "0")
                    etree.SubElement(ln, qn("a:noFill"))
            fill = tcPr.find(qn("a:solidFill"))
            if fill is not None:
                tcPr.remove(fill)
                tcPr.append(fill)


# ---------------- 10. Phase 6 experiment ----------------
s = new_slide()
header(s, "Fase 6 · Experimento", "N fluxos disputam o mesmo gargalo")
rect(s, 80, 190, 430, 460, "soft", radius=10)
text(s, 106, 214, 380, 34, [[("node-4  →  node-5", {"bold": True, "color": "ink"})]], 24)
text(s, 106, 254, 380, 26, "enlace de 25G · gargalo ≈ 5 Gb/s", 17, "ink3", font=MONO)
text(s, 106, 304, 380, 330, [[("•  ", {"color": "ink3"}), (t, {})] for t in [
    "400 MB no total, divididos entre os N fluxos",
    "N = 2, 4, 8 e 16",
    "10 execuções por configuração",
    "Execução que trava por 10 s conta como prazo perdido",
]], 20, "ink2", lsp=1.3)
cards = [
    ("LINHA DE BASE", "Sem prazos", "eTran sem DeadlineTCP. Avaliado contra os prazos de cada cenário.", False),
    ("VIÁVEL · FASE 5 COM N FLUXOS", "Duas classes", "Metade dos fluxos com prazo de 552 ms, a outra metade com 1105 ms.", True),
    ("INVIÁVEL POR FLUXO", "Escalonados", "Prazo do fluxo i proporcional a i + 1. O 1º precisaria de 4,2 Gb/s sozinho.", False),
    ("INVIÁVEL NO AGREGADO", "Todos apertados", "Todos com 453 ms. Teste de colapso: todos urgentes ao mesmo tempo.", False),
]
for k, (tag, title, body, hl) in enumerate(cards):
    x, y = 540 + (k % 2) * 340, 190 + (k // 2) * 240
    rect(s, x, y, 320, 220, "asoft" if hl else "white", "aline" if hl else "rule", radius=10, lw=1.5 if hl else 1)
    text(s, x + 20, y + 18, 285, 20, tag, 12, "a" if hl else "ink3", font=MONO)
    text(s, x + 20, y + 46, 285, 34, title, 24, "ink", True)
    text(s, x + 20, y + 90, 285, 120, body, 17, "ink2", lsp=1.15)
footer(s, 10, "T ≈ 650 ms: linha de base com 400 MB · duas classes = 0,85 T e 1,7 T · apertados = 0,75 T")

# ---------------- 11. eTran fixes ----------------
s = new_slide()
header(s, "Antes de medir · eTran", "Com 4 ou mais fluxos o eTran travava em quase toda execução", 36)
fixes = [
    ("Deadlock no anel de completion", "A libetran só esvaziava o anel ao receber. Com 2048 pendentes o envio girava para sempre e os timeouts do slow path nunca saíam."),
    ("Go-back desfeito pelo eBPF", "Logo após um fast retransmit, pacotes antigos ainda na fila faziam o eBPF pular os bytes perdidos. O buraco no receptor nunca era preenchido."),
    ("ACK além do que foi enviado", "A libetran liberava os pacotes, mas o ponteiro de envio ficava antes deles: a retransmissão não encontrava o pacote."),
    ("Envio além da janela do receptor", "Perdas em toda execução. Buffer de envio de 64 KB, menor que o de recepção (512 KB), e RTO mínimo de 4 para 20 ms."),
]
for i, (t, b) in enumerate(fixes):
    y = 190 + i * 117
    rect(s, 80, y, 700, 105, "white", "rule", radius=8)
    text(s, 100, y + 14, 40, 30, f"{i + 1}", 22, "a", True, font=MONO)
    text(s, 140, y + 14, 620, 28, t, 20, "ink", True)
    text(s, 140, y + 44, 620, 60, b, 16, "ink2", lsp=1.1)
rect(s, 820, 190, 380, 456, "asoft", "aline", radius=10, lw=1.5)
text(s, 844, 212, 340, 24, "EXECUÇÕES COMPLETAS, SEM PRAZOS", 12, "a", font=MONO)
for i, (n, before, after) in enumerate([("N = 4", "0 / 3", "10 / 10"), ("N = 8", "0 / 3", "5 / 10"), ("N = 16", "—", "5 / 10")]):
    y = 250 + i * 92
    text(s, 844, y, 120, 30, n, 18, "ink3", font=MONO)
    text(s, 844, y + 28, 340, 50, [[(before, {"color": "bad", "bold": True}), (" → ", {"color": "ink3"}), (after, {"color": "good", "bold": True})]], 28, "ink", font=MONO)
text(s, 844, 540, 340, 90, "Com DeadlineTCP: 9 ou 10 de 10 até N = 8. O pacing evita as rajadas que causam perdas.", 17, "ink2", lsp=1.15)
footer(s, 11, "Também: vazamento de /dev/shm e de contextos RSS, governor da CPU, threads no núcleo da NIC")

# ---------------- 12. Two classes ----------------
s = new_slide()
header(s, "Resultado · duas classes", "Com DeadlineTCP os fluxos urgentes cumprem o prazo até 8 fluxos", 36)
base = [10, 20, 10, 0]
dtcp = [80, 100, 90, 40]
x0, yb, hpx = 150, 590, 3.3   # chart origin (bottom-left) and px per %
for p_ in range(0, 101, 25):
    yy = yb - p_ * hpx
    arrow(s, x0, yy, x0 + 620, yy, "grid", 1, head=False)
    svgtext(s, x0 - 12, yy + 6, f"{p_}%", 14, "ink3", False, "end", 60)
for g, n in enumerate([2, 4, 8, 16]):
    gx = x0 + 30 + g * 150
    for k, (v, col) in enumerate([(base[g], "box"), (dtcp[g], "a")]):
        bx = gx + k * 58
        hh = max(v * hpx, 2)
        rect(s, bx, yb - hh, 50, hh, col)
        svgtext(s, bx + 25, yb - hh - 8, f"{v}%", 15, "ink" if k else "ink3", bool(k), "middle", 60)
    svgtext(s, gx + 54, yb + 28, f"N = {n}", 16, "ink2", False, "middle", 120)
rect(s, x0 + 30, 196, 14, 14, "box", radius=3)
svgtext(s, x0 + 52, 208, "Sem prazos", 15, "ink2", w=140)
rect(s, x0 + 190, 196, 14, 14, "a", radius=3)
svgtext(s, x0 + 212, 208, "DeadlineTCP", 15, "ink2", w=140)
for i, (v, k) in enumerate([("≈ 505 ms", "conclusão dos urgentes com N = 4 e 8 (prazo de 552 ms). Sem prazos: ≈ 635 ms"),
                            ("100%", "dos fluxos com folga cumprem o prazo em toda execução que completa"),
                            ("N = 16", "metade das execuções trava: R_available inflado (ver limitações)")]):
    y = 200 + i * 140
    text(s, 860, y, 340, 52, v, 42, "ink", True)
    text(s, 860, y + 56, 340, 70, k, 17, "ink2")
footer(s, 12, "Fluxos urgentes que terminam no prazo · 10 execuções · execução travada conta como perdida")

# ---------------- 13. Collapse ----------------
s = new_slide()
header(s, "Resultado · colapso", "Todos urgentes ao mesmo tempo não derrubam o enlace")
rows = [["N", "GOODPUT SEM PRAZOS", "GOODPUT DEADLINETCP", "RETRANSM. SEM PRAZOS", "RETRANSM. DEADLINETCP", "COMPLETAS SEM PRAZOS", "COMPLETAS DEADLINETCP"],
        ["2", "4,9 Gb/s", "5,0 Gb/s", "0 MB", "0 MB", "10 / 10", "10 / 10"],
        ["4", "5,0 Gb/s", "5,4 Gb/s", "0 MB", "0 MB", "10 / 10", "10 / 10"],
        ["8", "5,2 Gb/s", "5,1 Gb/s", "7,2 MB", "2,8 MB", "5 / 10", "9 / 10"],
        ["16", "4,8 Gb/s", "4,5 Gb/s", "10,8 MB", "5,0 MB", "5 / 10", "7 / 10"]]
table(s, rows, [80, 170, 170, 175, 175, 175, 175], 185, row_h=58, hl_rows=(3, 4),
      colors={(3, 4): "good", (4, 4): "good", (3, 6): "good", (4, 6): "good"})
text(s, 80, 500, 1120, 90, "Critério da Fase 6: mais fluxos urgentes não causam mais perdas que a linha de base. Com prazos inviáveis todos perdem o prazo, mas o enlace continua cheio e há menos da metade das retransmissões.", 19, "ink2", lsp=1.15)
footer(s, 13, "Todos com prazo de 453 ms (0,75 T) · retransmissão por execução · goodput das execuções completas")

# ---------------- 14. Limitations ----------------
s = new_slide()
header(s, "Onde ainda falha", "Três limitações aparecem com mais fluxos")
lims = [
    ("DUAS CLASSES · N = 16", "R_available inflado", "Nas execuções que travam, os urgentes chegam a 4–20 Gb/s de pacing num gargalo de 5 Gb/s. Rajadas de ACK depois de uma perda inflam o filtro de máximo, e o modo urgente envia a 1,5× disso.", "previsto no plano: coordenar os urgentes"),
    ("ESCALONADOS", "Prazo além de um fluxo", "Com N = 4, o 1º fluxo precisa de 100 MB em 189 ms (4,2 Gb/s), e um fluxo do eTran chega a ≈ 3,2 Gb/s. O DeadlineTCP adianta esse fluxo (509 vs 647 ms), mas não basta.", "prazos perdidos: 52% vs 75%"),
    ("DUAS CLASSES", "Banda ociosa no fim", "Depois que os urgentes terminam, os fluxos com folga seguem no ritmo do próprio prazo: tudo termina em 995 ms, contra 650 ms sem prazos.", "goodput 3,2 vs 5,0 Gb/s"),
]
for i, (tag, h, p_, box) in enumerate(lims):
    x, y, w, hh = 80 + i * 379, 190, 361, 460
    rect(s, x, y, w, hh, "white", "rule", radius=8)
    text(s, x + 22, y + 20, w - 44, 22, tag, 13, "ink3", font=MONO)
    text(s, x + 22, y + 48, w - 44, 36, h, 24, "ink", True)
    text(s, x + 22, y + 96, w - 44, 250, p_, 18, "ink2", lsp=1.15)
    rect(s, x + 22, y + hh - 92, w - 44, 70, "soft", radius=5)
    text(s, x + 32, y + hh - 84, w - 64, 56, box, 16, "ink", font=MONO, anchor="m")
footer(s, 14, "Nas execuções de N = 16 que completam, nenhum fluxo entra em modo urgente")

# ---------------- 15. Phase 6 takeaways ----------------
s = new_slide()
header(s, "Conclusões · Fase 6", "Sem colapso com muitos urgentes; falta coordená-los")
cols = [("O que funciona", ["Duas classes: os urgentes cumprem o prazo em 80–100% dos casos até 8 fluxos, contra 10–20% sem prazos",
                            "Todos urgentes: mesmo goodput da linha de base e menos da metade das retransmissões",
                            "Quatro correções na recuperação de perdas do eTran: com 4 e 8 fluxos, de 0/3 para 5–10/10 execuções completas"]),
        ("Próximos passos", ["Coordenar os urgentes: limitar a soma do pacing à capacidade medida do gargalo",
                             "R_available robusto a rajadas de ACK (média móvel em vez de máximo)",
                             "Fluxos com folga reaproveitam a banda quando os urgentes terminam",
                             "A linha de base ainda trava em metade das execuções com 8 ou mais fluxos"])]
for i, (h, items) in enumerate(cols):
    x = 80 + i * 584
    text(s, x, 210, 536, 32, h, 22, "ink", True)
    text(s, x, 256, 536, 400, [[("•  ", {"color": "ink3"}), (t, {})] for t in items], 20, "ink2", lsp=1.25)
footer(s, 15, "DeadlineTCP")
