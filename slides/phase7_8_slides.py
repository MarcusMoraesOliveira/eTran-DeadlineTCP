# Phases 7-8 slides (16-21). Executed by make_pptx.py --fase8 in its namespace.
# Figures: slides/figures (paper_figures.py). Numbers: eTran/tcp_app/phase8_results
# (phase8_v2, 3 runs) and phase6{,_d2tcp,_hybrid}_results (10 runs).

FIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")


def figure(s, name, y=180, w=1120, x=80):
    s.shapes.add_picture(os.path.join(FIG, name), E(x), E(y), width=E(w))


def caption(s, y, items):
    """one line of takeaways under a figure: [(bold, text), ...]"""
    text(s, 80, y, 1120, 60, [[(b + "  ", {"bold": True, "color": "ink"}), (t, {})] for b, t in items], 17, "ink2", lsp=1.2)


# ---------------- 16. Policies (Phase 6 data) ----------------
s = new_slide()
header(s, "Comparação de políticas · duas classes", "Modos prioriza mais; o híbrido prioriza sem perder goodput", 34)
figure(s, "fig_policies.png", y=170, w=1080, x=100)
caption(s, 560, [("(a)", "modos: 80–100% dos urgentes no prazo até N = 8. D²TCP só prioriza com N = 4; o híbrido chega a 100% com N = 4."),
                 ("(b)", "modos cede banda e fica em 3,2 Gb/s; D²TCP e híbrido mantêm 4,7–5,8 Gb/s, como sem prazos.")])
footer(s, 16, "Fase 6 · 10 execuções por ponto · metade dos fluxos com prazo 0,85 T, metade 1,7 T")

# ---------------- 17. Workloads ----------------
s = new_slide()
header(s, "Fase 7 · cargas de trabalho", "eTran vence Web e Bulk; o Linux vence RPC")
figure(s, "fig_workloads.png", y=170, w=1080, x=100)
caption(s, 560, [("RPC", "cada conexão nova do eTran começa devagar: mediana de ≈ 5 ms por RPC, contra 0,2 ms no Linux."),
                 ("Web, Bulk", "o Linux enche a fila: 40–72% dos prazos perdidos, contra 0–3% nas variantes eTran.")])
footer(s, 17, "Fase 8 (ferramenta nova) · 3 execuções · Linux sem o XDP do eTran · DCTCP sem marcação ECN no switch")

# ---------------- 18. Web CDF ----------------
s = new_slide()
header(s, "Fase 7 · por que o Linux perde na Web", "No Linux, fluxos pequenos esperam atrás dos grandes", 36)
figure(s, "fig_web_cdf.png", y=170, w=1080, x=100)
caption(s, 560, [("(b)", "fluxos < 100 KB: mediana ≈ 0,5 ms no eTran e ≈ 20 ms no Linux (Cubic, BBR e DCTCP)."),
                 ("", "eTran e híbrido praticamente se sobrepõem: com prazos folgados não há o que priorizar.")])
footer(s, 18, "Web: 300 fluxos, tamanhos da carga web search (DCTCP), 70% de carga · 3 execuções")

# ---------------- 19. Timeline ----------------
s = new_slide()
header(s, "Fase 8 · dentro de uma execução", "Como cada política divide o enlace entre os fluxos", 36)
figure(s, "fig_timeline.png", y=175, w=1080, x=100)
caption(s, 545, [("(a)", "eTran divide igualmente; todos terminam em ≈ 400 ms."),
                 ("(b)", "modos: os fluxos com folga cedem logo no início e terminam em ≈ 770 ms. Os urgentes cumprem, mas o tempo total quase dobra."),
                 ("(c)", "híbrido: com prazos folgados não interfere e mantém o desempenho do eTran.")])
footer(s, 19, "Duas classes, N = 4, 100 MB por fluxo · taxa entregue por fluxo, média móvel de 10 ms · uma execução")

# ---------------- 20. Instrumentation lessons ----------------
s = new_slide()
header(s, "Fase 8 · ferramenta de medição", "Um comando roda o experimento e gera dados e gráficos", 36)
cards = [
    ("O QUE COLETA", "Por fluxo e no tempo", "Prazo, FCT, D = FCT − prazo, retransmissões, RTT, taxa de pacing e entregue a cada 2 ms, CPU de cada processo."),
    ("ACHADO 1", "A medição atrapalhava", "O primeiro amostrador lia o mapa eBPF inteiro a cada 2 ms (≈ 10 GB/s). eTran caiu de ≈ 8 para ≈ 6 Gb/s e surgiram perdas de prazo falsas."),
    ("ACHADO 2", "Execuções seguidas travavam", "A segunda execução no mesmo micro_kernel falhava cerca de metade das vezes. Agora o eTran reinicia antes de cada execução."),
    ("ACHADO 3", "XDP ficava ativo", "O micro_kernel deixa o programa XDP no NIC ao sair: as baselines Linux da Fase 7 rodaram com ele. Agora é removido."),
]
for k, (tag, title, body) in enumerate(cards):
    x = 80 + k * 284
    rect(s, x, 190, 268, 330, "asoft" if k == 0 else "white", "aline" if k == 0 else "rule", radius=10, lw=1.5 if k == 0 else 1)
    text(s, x + 18, 210, 235, 20, tag, 12, "a" if k == 0 else "ink3", font=MONO)
    text(s, x + 18, 238, 235, 70, title, 22, "ink", True, lsp=1.0)
    text(s, x + 18, 320, 235, 300, body, 16, "ink2", lsp=1.2)
footer(s, 20, "run_experiment.sh · phase8_collect.py · phase8_plot.py · resultados em eTran/tcp_app/phase8_results")

# ---------------- 21. Takeaways ----------------
s = new_slide()
header(s, "Conclusões · Fases 7 e 8", "eTran com prazos vence o Linux em Web e Bulk; RPC e calibração pendentes", 34)
cols = [("O que mostramos", ["Web e Bulk: 0–3% de prazos perdidos nas variantes eTran, contra 40–72% no Linux (fila)",
                             "O híbrido prioriza sem perder goodput; em nenhum cenário ficou pior que o eTran sem prazos",
                             "Ferramenta de medição reprodutível, com séries temporais por fluxo",
                             "Custo do eBPF: ≈ 210–250 ns por pacote por programa (medição a refazer na Fase 10)"]),
        ("Limitações e próximos passos", ["RPC: o início lento de cada conexão do eTran domina; DeadlineTCP não resolve",
                                          "Modos limita o enlace a ≈ 4 Gb/s com o cliente novo (eTran chega a ≈ 8)",
                                          "Recalibrar os prazos para ≈ 8 Gb/s: hoje são folgados demais para separar as políticas",
                                          "Fase 9: matriz completa com 10 execuções"])]
for i, (h, items) in enumerate(cols):
    x = 80 + i * 584
    text(s, x, 210, 536, 32, h, 22, "ink", True)
    text(s, x, 256, 536, 400, [[("•  ", {"color": "ink3"}), (t, {})] for t in items], 19, "ink2", lsp=1.25)
footer(s, 21, "DeadlineTCP")
