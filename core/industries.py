"""Modelos de referência por setor: processos (factos), dimensões, indicadores e cuidados.

São pontos de partida genéricos, não normas setoriais. Servem para orientar o desenho, comparar com os dados existentes,
gerar indicadores, dar contexto ao agente e criar exemplos com dados fictícios.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

import pandas as pd

from . import db, meta, modeling

_REG = {"regiao": ["Norte", "Centro", "Lisboa", "Alentejo", "Algarve"]}
_CLI = {"segmento": ["Particular", "PME", "Grande empresa"], **_REG}


def _s(nome, dims, factos, kpis, historico, cuidados):
    return {"nome": nome, "dimensoes": dims, "factos": factos, "indicadores": kpis, "historico": historico, "cuidados": cuidados}


# factos: nome → (grão, dimensões, {medida: (mín, máx)}); indicadores: (código, descrição, facto, expressão SQL)
SECTORS = {
    "retalho": _s("Retalho e comércio", {"produtos": {"categoria": ["Alimentar", "Casa", "Moda"], "marca": ["Alfa", "Beta", "Gama"]}, "lojas": {"formato": ["Rua", "Centro comercial", "Online"], **_REG}, "clientes": _CLI},
        {"vendas": ("uma linha de talão", ["produtos", "lojas", "clientes"], {"quantidade": (1, 10), "valor_venda": (5, 300), "custo": (2, 150)}),
         "stocks": ("produto, loja e dia", ["produtos", "lojas"], {"existencias": (0, 200), "ruturas": (0, 1)})},
        [("margem_pct", "Margem bruta (%)", "vendas", "100.0 * (sum(valor_venda) - sum(custo)) / nullif(sum(valor_venda), 0)"), ("valor_medio_linha", "Valor médio por linha", "vendas", "avg(valor_venda)"),
         ("taxa_rutura_pct", "Taxa de rutura (%)", "stocks", "100.0 * avg(ruturas)")], ["produtos", "clientes"], "As existências não se somam ao longo do tempo: use a média ou o último valor."),
    "industria": _s("Indústria transformadora", {"artigos": {"familia": ["Componentes", "Montagem", "Acabamento"]}, "maquinas": {"linha": ["Linha 1", "Linha 2", "Linha 3"], "fabrica": ["Porto", "Aveiro"]}, "fornecedores": {"pais": ["Portugal", "Espanha", "Alemanha"]}},
        {"producao": ("ordem, máquina e turno", ["artigos", "maquinas"], {"unidades_produzidas": (50, 900), "unidades_rejeitadas": (0, 40), "minutos_planeados": (420, 480), "minutos_parados": (0, 120)}),
         "compras": ("linha de encomenda", ["artigos", "fornecedores"], {"valor_compra": (100, 9000), "dias_atraso": (0, 12)})},
        [("disponibilidade_pct", "Disponibilidade (%)", "producao", "100.0 * (sum(minutos_planeados) - sum(minutos_parados)) / nullif(sum(minutos_planeados), 0)"),
         ("qualidade_pct", "Qualidade (%)", "producao", "100.0 * (sum(unidades_produzidas) - sum(unidades_rejeitadas)) / nullif(sum(unidades_produzidas), 0)"),
         ("atraso_medio_dias", "Atraso médio dos fornecedores (dias)", "compras", "avg(dias_atraso)")], ["artigos", "fornecedores"], "O OEE precisa também do desempenho (cadência teórica), que tem de vir da produção."),
    "saude": _s("Saúde", {"utentes": {"grupo_etario": ["0-17", "18-64", "65+"], **_REG}, "servicos": {"especialidade": ["Medicina", "Cirurgia", "Pediatria"]}, "unidades": {"tipo_unidade": ["Hospital", "Centro de saúde"]}},
        {"atendimentos": ("um atendimento", ["utentes", "servicos", "unidades"], {"minutos_espera": (0, 240), "minutos_atendimento": (5, 90)}),
         "internamentos": ("um episódio", ["utentes", "servicos", "unidades"], {"dias_internamento": (1, 20), "reinternamento_30d": (0, 1)})},
        [("espera_media_min", "Espera média (min)", "atendimentos", "avg(minutos_espera)"), ("demora_media_dias", "Demora média (dias)", "internamentos", "avg(dias_internamento)"),
         ("reinternamento_pct", "Reinternamento a 30 dias (%)", "internamentos", "100.0 * avg(reinternamento_30d)")], ["utentes", "servicos"],
        "Dados de saúde são categoria especial no RGPD: pseudonimize os utentes, limite o acesso e envolva o encarregado de proteção de dados. Não use os resultados para decisões clínicas individuais."),
    "seguros": _s("Seguros", {"tomadores": _CLI, "produtos": {"ramo": ["Automóvel", "Acidentes de trabalho", "Multirriscos"]}, "mediadores": {"canal": ["Agente", "Corretor", "Direto"]}},
        {"premios": ("apólice e mês", ["tomadores", "produtos", "mediadores"], {"premio_adquirido": (20, 400), "comissao": (1, 40)}),
         "sinistros": ("um sinistro", ["tomadores", "produtos"], {"custo_sinistro": (50, 1500), "dias_regularizacao": (1, 90)})},
        [("comissao_pct", "Comissões sobre prémios (%)", "premios", "100.0 * sum(comissao) / nullif(sum(premio_adquirido), 0)"), ("custo_medio", "Custo médio por sinistro", "sinistros", "avg(custo_sinistro)"),
         ("regularizacao_dias", "Prazo médio de regularização (dias)", "sinistros", "avg(dias_regularizacao)")], ["tomadores", "produtos", "mediadores"],
        "A taxa de sinistralidade cruza prémios e sinistros: agregue cada facto antes de os juntar. Lesões corporais são dados de saúde."),
    "banca": _s("Banca e serviços financeiros", {"clientes": _CLI, "produtos": {"tipo_produto": ["Conta", "Crédito", "Cartão"]}, "balcoes": _REG},
        {"movimentos": ("um movimento", ["clientes", "produtos", "balcoes"], {"montante": (1, 2000), "comissao": (0, 15)}),
         "creditos": ("contrato e mês", ["clientes", "produtos"], {"capital_divida": (1000, 200000), "capital_vencido": (0, 2000)})},
        [("comissao_media", "Comissão média por movimento", "movimentos", "avg(comissao)"), ("incumprimento_pct", "Capital vencido (%)", "creditos", "100.0 * sum(capital_vencido) / nullif(sum(capital_divida), 0)")],
        ["clientes"], "O capital em dívida é um saldo: não se soma entre meses. Confirme obrigações de sigilo bancário e de reporte."),
    "logistica": _s("Transportes e logística", {"viaturas": {"tipo_viatura": ["Furgão", "Camião"]}, "rotas": {"zona": ["Norte", "Centro", "Sul"]}, "clientes": _CLI},
        {"entregas": ("uma entrega", ["viaturas", "rotas", "clientes"], {"peso_kg": (1, 900), "no_prazo": (0, 1), "custo_entrega": (3, 120)}),
         "viagens": ("uma viagem", ["viaturas", "rotas"], {"km_total": (20, 600), "km_vazio": (0, 150), "litros": (5, 180)})},
        [("no_prazo_pct", "Entregas no prazo (%)", "entregas", "100.0 * avg(no_prazo)"), ("custo_por_entrega", "Custo por entrega", "entregas", "avg(custo_entrega)"),
         ("consumo_100km", "Consumo (l/100 km)", "viagens", "100.0 * sum(litros) / nullif(sum(km_total), 0)")], ["rotas", "clientes"], "Defina «no prazo» com o cliente antes de comparar. A localização de condutores é dado pessoal."),
    "energia": _s("Energia e utilities", {"instalacoes": {"tipo_consumidor": ["Doméstico", "Industrial", "Serviços"], **_REG}, "tarifas": {"ciclo": ["Simples", "Bi-horária"]}, "ativos": {"tipo_ativo": ["Subestação", "Linha", "Conduta"]}},
        {"consumos": ("instalação e dia", ["instalacoes", "tarifas"], {"consumo_kwh": (2, 90), "valor_faturado": (1, 25)}),
         "interrupcoes": ("uma interrupção", ["instalacoes", "ativos"], {"minutos_interrupcao": (1, 300), "clientes_afetados": (1, 900)})},
        [("preco_medio_kwh", "Preço médio por kWh", "consumos", "sum(valor_faturado) / nullif(sum(consumo_kwh), 0)"), ("interrupcao_media_min", "Duração média das interrupções (min)", "interrupcoes", "avg(minutos_interrupcao)")],
        ["instalacoes", "tarifas"], "Consumos com grande detalhe horário revelam hábitos: trate-os como dados pessoais."),
    "telecom": _s("Telecomunicações", {"clientes": _CLI, "tarifarios": {"tipo_tarifario": ["Pré-pago", "Pós-pago", "Convergente"]}, "celulas": _REG},
        {"utilizacao": ("cliente e dia", ["clientes", "tarifarios", "celulas"], {"dados_mb": (0, 5000), "minutos_voz": (0, 120)}),
         "subscricoes": ("cliente e mês", ["clientes", "tarifarios"], {"receita": (5, 80), "cancelou": (0, 1)})},
        [("dados_medios_mb", "Dados por cliente e dia (MB)", "utilizacao", "avg(dados_mb)"), ("receita_media", "Receita média por subscrição", "subscricoes", "avg(receita)"), ("cancelamento_pct", "Cancelamento (%)", "subscricoes", "100.0 * avg(cancelou)")], ["clientes", "tarifarios"],
        "Dados de tráfego e localização têm regras próprias, além do RGPD."),
    "turismo": _s("Turismo e hotelaria", {"hoteis": {"categoria": ["3 estrelas", "4 estrelas", "5 estrelas"], **_REG}, "canais": {"tipo_canal": ["Direto", "Agência", "Plataforma"]}, "hospedes": {"mercado": ["Portugal", "Espanha", "França", "Reino Unido"]}},
        {"reservas": ("uma reserva", ["hoteis", "canais", "hospedes"], {"noites": (1, 10), "receita_quartos": (60, 2500), "cancelada": (0, 1)}),
         "ocupacao": ("hotel e dia", ["hoteis"], {"quartos_disponiveis": (100, 120), "quartos_ocupados": (30, 100), "receita_dia": (3000, 15000)})},
        [("ocupacao_pct", "Taxa de ocupação (%)", "ocupacao", "100.0 * sum(quartos_ocupados) / nullif(sum(quartos_disponiveis), 0)"), ("revpar", "RevPAR", "ocupacao", "sum(receita_dia) / nullif(sum(quartos_disponiveis), 0)"),
         ("adr", "Preço médio por quarto ocupado (ADR)", "ocupacao", "sum(receita_dia) / nullif(sum(quartos_ocupados), 0)"), ("cancelamento_pct", "Cancelamento (%)", "reservas", "100.0 * avg(cancelada)")],
        ["hoteis"], "Decida se analisa pela data da reserva ou da estadia: dão leituras diferentes."),
    "educacao": _s("Educação e formação", {"alunos": {"ciclo": ["1.º ciclo", "2.º ciclo", "3.º ciclo"], "escalao": ["A", "B", "Sem escalão"]}, "disciplinas": {"area": ["Línguas", "Ciências", "Artes"]}, "escolas": _REG},
        {"avaliacoes": ("aluno, disciplina e período", ["alunos", "disciplinas", "escolas"], {"nota": (1, 5), "positiva": (0, 1)}),
         "presencas": ("aluno, disciplina e aula", ["alunos", "disciplinas"], {"aulas_previstas": (1, 2), "faltas": (0, 1)})},
        [("nota_media", "Nota média", "avaliacoes", "avg(nota)"), ("sucesso_pct", "Classificações positivas (%)", "avaliacoes", "100.0 * avg(positiva)"),
         ("absentismo_pct", "Absentismo (%)", "presencas", "100.0 * sum(faltas) / nullif(sum(aulas_previstas), 0)")], ["alunos"], "Dados de menores exigem proteção reforçada: pseudonimize e evite mostrar grupos muito pequenos."),
    "publico": _s("Administração pública", {"servicos": {"area_governativa": ["Finanças", "Ambiente", "Social"]}, "entidades": {"tipo_entidade": ["Cidadão", "Empresa", "Associação"]}, "concelhos": _REG},
        {"pedidos": ("um pedido", ["servicos", "entidades", "concelhos"], {"dias_resposta": (1, 60), "dentro_prazo": (0, 1)}),
         "despesa": ("compromisso", ["servicos", "concelhos"], {"valor_orcamentado": (1000, 50000), "valor_executado": (500, 48000)})},
        [("dentro_prazo_pct", "Respostas dentro do prazo (%)", "pedidos", "100.0 * avg(dentro_prazo)"), ("execucao_pct", "Execução orçamental (%)", "despesa", "100.0 * sum(valor_executado) / nullif(sum(valor_orcamentado), 0)")],
        ["servicos", "concelhos"], "As orgânicas mudam: o histórico dos serviços evita comparações erradas entre legislaturas."),
    "construcao": _s("Construção e imobiliário", {"obras": {"tipo_obra": ["Habitação", "Escritórios", "Infraestrutura"], **_REG}, "empreiteiros": {"especialidade": ["Estrutura", "Eletricidade", "Acabamentos"]}, "rubricas": {"capitulo": ["Materiais", "Mão de obra", "Equipamento"]}},
        {"custos": ("lançamento de custo", ["obras", "empreiteiros", "rubricas"], {"custo_previsto": (500, 20000), "custo_real": (400, 24000)}),
         "medicoes": ("auto de medição", ["obras", "empreiteiros"], {"trabalho_previsto": (10, 100), "trabalho_executado": (5, 100)})},
        [("desvio_custo_pct", "Desvio de custo (%)", "custos", "100.0 * (sum(custo_real) - sum(custo_previsto)) / nullif(sum(custo_previsto), 0)"), ("execucao_fisica_pct", "Execução física (%)", "medicoes", "100.0 * sum(trabalho_executado) / nullif(sum(trabalho_previsto), 0)")],
        ["obras", "empreiteiros"], "Compare custos com o avanço físico: gastar menos pode significar apenas atraso."),
    "agro": _s("Agricultura e agroalimentar", {"parcelas": {"tipo_solo": ["Argiloso", "Arenoso"], **_REG}, "culturas": {"familia_cultura": ["Vinha", "Olival", "Hortícolas"]}, "campanhas": {"estacao": ["Primavera", "Outono"]}},
        {"colheitas": ("parcela e colheita", ["parcelas", "culturas", "campanhas"], {"kg_colhidos": (200, 9000), "hectares": (1, 8), "kg_rejeitados": (0, 200)}),
         "regas": ("parcela e rega", ["parcelas", "culturas"], {"m3_agua": (5, 300)})},
        [("produtividade", "Produtividade (kg/ha)", "colheitas", "sum(kg_colhidos) / nullif(sum(hectares), 0)"), ("rejeicao_pct", "Rejeição (%)", "colheitas", "100.0 * sum(kg_rejeitados) / nullif(sum(kg_colhidos), 0)"),
         ("agua_por_rega", "Água por rega (m³)", "regas", "avg(m3_agua)")], ["parcelas"], "Compare campanhas equivalentes: a sazonalidade domina os meses."),
    "rh": _s("Serviços e recursos humanos", {"colaboradores": {"departamento": ["Operações", "Comercial", "TI"], "vinculo": ["Permanente", "Temporário"]}, "projetos": {"tipo_projeto": ["Consultoria", "Manutenção"]}, "clientes": _CLI},
        {"horas": ("colaborador, projeto e dia", ["colaboradores", "projetos", "clientes"], {"horas_totais": (6, 9), "horas_faturaveis": (0, 6), "valor_faturado": (0, 600)}),
         "ausencias": ("uma ausência", ["colaboradores"], {"dias_ausencia": (1, 10)})},
        [("utilizacao_pct", "Taxa de utilização (%)", "horas", "100.0 * sum(horas_faturaveis) / nullif(sum(horas_totais), 0)"), ("valor_hora", "Valor por hora faturável", "horas", "sum(valor_faturado) / nullif(sum(horas_faturaveis), 0)"),
         ("ausencia_media", "Duração média da ausência (dias)", "ausencias", "avg(dias_ausencia)")], ["colaboradores", "projetos"], "Não registe o motivo clínico das ausências. Evite avaliar pessoas só com estes indicadores."),
}
OTHER = "outro"
SYNONYMS = {"vendas": "faturas talao encomendas pedidos", "clientes": "cliente consumidores", "produtos": "artigos produto itens", "lojas": "estabelecimentos pontos", "sinistros": "participacoes ocorrencias",
            "premios": "apolices recibos", "tomadores": "clientes segurados", "utentes": "doentes pacientes", "atendimentos": "consultas chamadas triagens urgencias", "producao": "ordens fabrico", "maquinas": "equipamentos",
            "alunos": "estudantes formandos", "avaliacoes": "notas classificacoes", "escolas": "agrupamentos", "movimentos": "transacoes", "entregas": "envios expedicoes", "colaboradores": "funcionarios empregados trabalhadores",
            "horas": "timesheet", "reservas": "bookings", "stocks": "stock inventario existencias", "obras": "empreitadas projetos", "consumos": "leituras contagens"}


def current() -> tuple[str, str]:
    """(código do setor, descrição livre do negócio)"""
    return meta.setting("setor") or OTHER, meta.setting("negocio") or ""


def context() -> str:
    """Texto para o agente."""
    code, desc = current()
    s = SECTORS.get(code)
    out = f"Setor: {s['nome'] if s else 'não definido'}."
    if desc:
        out += f" Descrição dada pelo utilizador: {desc[:1000]}"
    if s:
        out += " Processos típicos: " + "; ".join(f"{f} (grão: {v[0]})" for f, v in s["factos"].items()) + ". Cuidados: " + s["cuidados"]
    return out


def key_of(dim: str) -> str:
    return "id_" + {"balcoes": "balcao", "instalacoes": "instalacao", "canais": "canal", "hoteis": "hotel"}.get(dim, dim.removesuffix("s") if not dim.endswith("ores") else dim.removesuffix("es"))


def matrix(code: str) -> pd.DataFrame:
    """Matriz de processos e dimensões (bus matrix)."""
    s = SECTORS[code]
    return pd.DataFrame([{"Processo": f, "Grão": g, **{d: "●" if d in ds else "" for d in s["dimensoes"]}, "Medidas": ", ".join(m)} for f, (g, ds, m) in s["factos"].items()])


def match(code: str, tables: list[str]) -> pd.DataFrame:
    """Compara o modelo de referência com as tabelas existentes, pelos nomes."""
    rows = []
    s = SECTORS[code]
    for kind, names in (("processo", s["factos"]), ("dimensão", s["dimensoes"])):
        for n in names:
            want = modeling._tokens(n) | {t for w in SYNONYMS.get(n, "").split() for t in modeling._tokens(w)}
            hit = [t for t in tables if modeling._tokens(modeling._base(t)) & want]
            rows.append({"tipo": kind, "referência": n, "tabelas": ", ".join(hit), "estado": "✅" if hit else "— em falta"})
    return pd.DataFrame(rows)


def suggests_history(code: str, table: str) -> bool:
    """O modelo do setor recomenda histórico para esta tabela?"""
    if code not in SECTORS:
        return False
    have = modeling._tokens(modeling._base(table).removeprefix(f"ex_{code}_"))
    return any(have & (modeling._tokens(d) | {t for w in SYNONYMS.get(d, "").split() for t in modeling._tokens(w)}) for d in SECTORS[code]["historico"])


def template_csv(code: str, table: str) -> str:
    s = SECTORS[code]
    if table in s["dimensoes"]:
        cols = [key_of(table), "nome", *s["dimensoes"][table]]
    else:
        _, ds, m = s["factos"][table]
        cols = [f"n_{table}"[:40], "data", *map(key_of, ds), *m]
    return ";".join(cols) + "\n"


# ----------------------------------------------------------------------------- indicadores
def kpi_models(code: str) -> tuple[list[dict], list[str]]:
    """Modelos mensais de indicadores para os factos do warehouse que tenham as colunas necessárias. Devolve (modelos, em falta)."""
    from sqlglot import exp, parse_one

    s, models, missing = SECTORS[code], [], []
    pub = [t for t in db.tables("warehouse")["tabela"] if t.startswith("fct_")]
    dates = {t["target"].split(".")[1]: t["column_name"] for t in reversed(meta.tests()) if t["kind"] == "relacao" and t["params"]["tabela"] == "warehouse.dim_data"}
    for f in s["factos"]:
        kp = [k for k in s["indicadores"] if k[2] == f]
        need = {k[0]: {c.name for c in parse_one(k[3], read="postgres").find_all(exp.Column)} for k in kp}
        want = modeling._tokens(f) | {t for w in SYNONYMS.get(f, "").split() for t in modeling._tokens(w)}
        best = None
        for t in pub:
            cols = {c for c, _ in db.columns("warehouse", t)}
            ok = [k for k in kp if need[k[0]] <= cols]
            named = bool(modeling._tokens(modeling._base(t)) & want)
            if ok and named and t in dates and (best is None or len(ok) > len(best[1])):
                best = (t, ok)
        done = best[1] if best else []
        missing += [f"{k[1]} — precisa de {', '.join(sorted(need[k[0]]))} no processo «{f}»" for k in kp if k not in done]
        if best:
            t, d = best[0], db.q(dates[best[0]])
            sql = f"SELECT\n  CAST(date_trunc('month', {d}) AS DATE) AS mes,\n  count(*) AS registos,\n  " + ",\n  ".join(f"{k[3]} AS {k[0]}" for k in done) + \
                  f"\nFROM warehouse.{db.q(t)}\nWHERE {d} IS NOT NULL\nGROUP BY 1"
            models.append({"layer": "marts", "name": modeling._name("kpi", t.removeprefix("fct_")), "sql": sql, "description": "Indicadores mensais: " + "; ".join(k[1] for k in done)})
    return models, missing


# ----------------------------------------------------------------------------- exemplo com dados fictícios
def sample(code: str, rows: int = 600) -> dict[str, pd.DataFrame]:
    s, r = SECTORS[code], random.Random(code)
    out, ids = {}, {}
    for d, attrs in s["dimensoes"].items():
        n = r.randint(12, 24)
        ids[d] = [f"{d[:3].upper()}{i:03d}" for i in range(1, n + 1)]
        out[d] = pd.DataFrame([{key_of(d): x, "nome": f"{d.capitalize()} fictício {i + 1}", **{a: r.choice(v) for a, v in attrs.items()}} for i, x in enumerate(ids[d])])
    start = date.today().replace(day=1) - timedelta(days=540)
    for f, (_, ds, ms) in s["factos"].items():
        data = []
        for i in range(rows):
            row = {f"n_{f}"[:40]: f"{f[:2].upper()}{i + 1:05d}", "data": (start + timedelta(days=r.randint(0, 535))).isoformat(), **{key_of(d): r.choice(ids[d]) for d in ds}}
            for m, (lo, hi) in ms.items():
                row[m] = (r.random() < .12) * 1 if (lo, hi) == (0, 1) else r.randint(lo, hi) if hi - lo > 1 or lo else round(r.uniform(lo, hi), 2)
            data.append(row)
        out[f] = pd.DataFrame(data)
    return out


def load_sample(code: str) -> dict:
    """Carrega o exemplo do setor e constrói tudo: limpeza, esquema, histórico, indicadores e gráficos."""
    from . import clean, ingest, pipeline

    s, names = SECTORS[code], []
    for t, df in sample(code).items():
        n = f"ex_{code}_{t}"
        meta.save_source(n, "file", {"ficheiro": f"{t}.csv"}, description=f"Exemplo fictício — {s['nome']}")
        ingest.load(n, df.astype(str))
        meta.save_recipe(n, clean.suggest(db.read("raw", n)))
        names.append(n)
    r = pipeline.run("exemplo", ingest_sources=False)
    if r["status"] == "falhou":
        return r
    a = modeling.analyse(names)
    for t in s["historico"]:
        a["tabelas"][f"ex_{code}_{t}"]["historico"] = True
    modeling.apply(modeling.generate(a, modeling.recommend(a)["estilo"], wide=True), names)
    r = pipeline.run("exemplo", ingest_sources=False)
    if r["status"] == "falhou":
        return r
    kpis, _ = kpi_models(code)
    have = {c["title"] for c in meta.charts()}
    for m in kpis:
        meta.save_model(m["layer"], m["name"], m["sql"], m["description"], author="modelo de setor")
    for k, title, f, _ in s["indicadores"]:
        m = next((m for m in kpis if m["name"].endswith(f"_{f}") and f" AS {k}" in m["sql"]), None)
        if m and f"{title} · {s['nome']}" not in have:
            meta.save_chart(f"{title} · {s['nome']}", {"tabela": m["name"], "tipo": "Linha", "x": "mes", "y": k, "agregacao": "Média", "cor": ""})
    return pipeline.run("exemplo", ingest_sources=False)
