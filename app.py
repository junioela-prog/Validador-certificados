import calendar
import hashlib
import json
import re
from io import BytesIO
from datetime import date, datetime
from html import escape

import pandas as pd
import pdfplumber
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from motor_rq111 import (
    carregar_regras,
    fmt_num,
    identificar_equipamento_dinamico,
    normalizar,
    validar_pontos_dinamico,
)

st.set_page_config(page_title="Validador de Certificados", page_icon="📄", layout="wide")

MESES_PT = {
    "janeiro": 1, "jan": 1,
    "fevereiro": 2, "fev": 2,
    "março": 3, "marco": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "maio": 5, "mai": 5,
    "junho": 6, "jun": 6,
    "julho": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "setembro": 9, "set": 9,
    "outubro": 10, "out": 10,
    "novembro": 11, "nov": 11,
    "dezembro": 12, "dez": 12,
}


@st.cache_data(ttl=60)
def obter_regras():
    return carregar_regras("regras_rq111.json")


def extrair_texto_pdf(arquivo):
    arquivo.seek(0)
    partes = []
    with pdfplumber.open(arquivo) as pdf:
        for pagina in pdf.pages:
            partes.append(pagina.extract_text() or "")
    return "\n".join(partes)


def _valor_valido(valor):
    if valor is None:
        return False
    s = str(valor).strip()
    if not s:
        return False
    s_low = s.lower()
    invalidos = [
        "não especificado",
        "nao especificado",
        "não informado",
        "nao informado",
        "não aplicável",
        "nao aplicavel",
        "n/a",
        "n/d",
        "-",
        "--",
    ]
    return s_low not in invalidos


def _limpar_campo_inline(texto):
    if not texto:
        return ""
    cortes = [
        r"\bmodelo\s*[:\-]",
        r"\bfabricante\s*[:\-]",
        r"\bmarca\s*[:\-]",
        r"\bn[úu]mero\s+de\s+s[ée]rie\s*[:\-]",
        r"\bn[º°\.]?\s*s[ée]rie\s*[:\-]",
        r"\bserial\s*[:\-]",
        r"\bidentifica[çc][ãa]o\s*[:\-]",
        r"\btag\s*[:\-]",
        r"\bordem\s+de\s+servi[çc]o\s*[:\-]",
        r"\bpr[óo]xima\s+calibra[çc][ãa]o\s*[:\-]",
        r"\blocal\s+da\s+calibra[çc][ãa]o\s*[:\-]",
        r"\bdata\s+da\s+emiss[ãa]o\s*[:\-]",
        r"\bp[áa]gina\s*[:\-]",
    ]
    resultado = texto
    for c in cortes:
        resultado = re.split(c, resultado, maxsplit=1, flags=re.IGNORECASE)[0]
    return resultado.strip(" -–:;•")


def _parse_data_br(texto_data):
    if not texto_data:
        return None
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", texto_data)
    if not m:
        return None
    dia, mes, ano = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if ano < 100:
        ano += 2000
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def _parse_validade_padrao(texto_val):
    if not texto_val:
        return None
    s = texto_val.strip().lower()

    data_completa = _parse_data_br(s)
    if data_completa:
        return data_completa

    m_mes_ano = re.search(
        r"\b([a-zç]+|\d{1,2})\s*[/\-]\s*(\d{2,4})\b",
        s,
    )
    if m_mes_ano:
        mes_raw = m_mes_ano.group(1)
        ano = int(m_mes_ano.group(2))
        if ano < 100:
            ano += 2000
        if mes_raw.isdigit():
            mes = int(mes_raw)
        else:
            mes = MESES_PT.get(mes_raw, 0)
        if 1 <= mes <= 12:
            ultimo_dia = calendar.monthrange(ano, mes)[1]
            return date(ano, mes, ultimo_dia)

    return None


def extrair_padroes_utilizados(texto, data_calibracao_str=""):
    data_cal = _parse_data_br(data_calibracao_str)
    referencia_data = data_cal or date.today()
    rotulo_ref = "data da calibração" if data_cal else "data atual"

    m_sec = re.search(
        r"5\s*\.?\s*padr[ãa]o(?:\(ões\)|\(oes\)|es)?\s+utilizado(?:\(s\)|s)?(.*?)(?:6\s*\.?\s*observa[çc][õo]es|observa[çc][õo]es\b|7\s*\.?\s*legendas|8\s*\.?\s*resultados|$)",
        texto,
        flags=re.IGNORECASE | re.DOTALL,
    )
    bloco = m_sec.group(1) if m_sec else texto

    padroes = []
    codigos_vistos = set()

    padrao_linha = re.compile(
        r"\b([A-Z]{2,6}-[A-Z]{2,6}-\d{2,4})\s+(.+?)\s+([A-Z]?\d{2,6}/\d{2,4})\s+(.+?)\s+((?:[a-zç]+|\d{1,2})/\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        flags=re.IGNORECASE,
    )

    for linha in bloco.splitlines():
        l_clean = linha.strip()
        if not l_clean:
            continue
        m = padrao_linha.search(l_clean)
        if not m:
            continue

        codigo = m.group(1).strip().upper()
        if codigo in codigos_vistos:
            continue
        codigos_vistos.add(codigo)

        descricao = m.group(2).strip()
        certificado = m.group(3).strip()
        orgao = m.group(4).strip()
        validade_str = m.group(5).strip()

        dt_val = _parse_validade_padrao(validade_str)
        if dt_val is None:
            situacao = "Validade não interpretada"
            vencido = False
        elif dt_val < referencia_data:
            situacao = f"VENCIDO (na {rotulo_ref})"
            vencido = True
        else:
            situacao = "Válido"
            vencido = False

        padroes.append({
            "Código": codigo,
            "Descrição": descricao,
            "Certificado n.º": certificado,
            "Órgão Calibrador": orgao,
            "Validade": validade_str,
            "Situação": situacao,
            "_vencido": vencido,
            "_invalido": dt_val is None or vencido,
        })

    return padroes


def extrair_metadados(texto, nome_arquivo, regras, tipo_manual="Automático"):
    linhas = [x.strip() for x in texto.splitlines() if x.strip()]

    m_cert = re.search(
        r"certificado\s+de\s+calibra[çc][ãa]o\s+n[º°\.]*\s*([A-Z0-9\-/]+)",
        texto,
        flags=re.IGNORECASE,
    )
    num_certificado = m_cert.group(1).strip() if m_cert else ""

    m_data_cal = re.search(
        r"data\s+da\s+calibra[çc][ãa]o\s*[:\-]\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        texto,
        flags=re.IGNORECASE,
    )
    data_calibracao = m_data_cal.group(1).strip() if m_data_cal else ""

    m_inst_sec = re.search(
        r"2\s*\.?\s*dados\s+do\s+instrumento\s*\n\s*([^\n]+)",
        texto,
        flags=re.IGNORECASE,
    )
    equipamento_certificado = ""
    if m_inst_sec:
        cand = m_inst_sec.group(1).strip()
        if not re.match(r"^(?:fabricante|marca|modelo|identifica[çc][ãa]o|n[úu]mero)", cand, re.IGNORECASE):
            equipamento_certificado = cand

    padroes_campos = {
        "Cliente": r"(?:cliente|contratante)\s*[:\-]\s*(.+)",
        "Endereço": r"endere[çc]o\s*[:\-]\s*(.+)",
        "CNPJ": r"CNPJ\s*[:\-]\s*([\d./\-]+)",
        "Fabricante": r"(?:fabricante|marca)\s*[:\-]\s*(.+)",
        "Modelo": r"\bmodelo\s*[:\-]\s*(.+)",
        "Número de série": r"(?:n[úu]mero\s+de\s+s[ée]rie|n[º°\.]?\s*s[ée]rie|serial)\s*[:\-]\s*(.+)",
        "Identificação / Tag": r"(?:identifica[çc][ãa]o|tag)\s*[:\-]\s*(.+)",
        "Capacidade Máxima": r"Capacidade\s+M[aá]xima\s*[:\-]\s*([\d,\.]+\s*[kKgG]+)",
    }

    brutos = {}
    for nome, padrao in padroes_campos.items():
        for linha in linhas:
            m = re.search(padrao, linha, re.IGNORECASE)
            if m:
                valor_limpo = _limpar_campo_inline(m.group(1))
                if nome == "Endereço":
                    valor_limpo = re.sub(r"\s*-\s*-\s*", " - ", valor_limpo)
                brutos[nome] = valor_limpo[:180]
                break

    dados = {}
    if _valor_valido(num_certificado):
        dados["Nº do Certificado"] = num_certificado
    if _valor_valido(data_calibracao):
        dados["Data da calibração"] = data_calibracao
    if _valor_valido(brutos.get("Cliente")):
        dados["Cliente"] = brutos["Cliente"]
    if _valor_valido(brutos.get("Endereço")):
        dados["Endereço"] = brutos["Endereço"]
    if _valor_valido(brutos.get("CNPJ")):
        dados["CNPJ"] = brutos["CNPJ"]
    if _valor_valido(equipamento_certificado):
        dados["Equipamento (Certificado)"] = equipamento_certificado
    if _valor_valido(brutos.get("Fabricante")):
        dados["Fabricante"] = brutos["Fabricante"]
    if _valor_valido(brutos.get("Modelo")):
        dados["Modelo"] = brutos["Modelo"]
    if _valor_valido(brutos.get("Número de série")):
        dados["Número de série"] = brutos["Número de série"]
    if _valor_valido(brutos.get("Identificação / Tag")):
        dados["Identificação / Tag"] = brutos["Identificação / Tag"]
    if _valor_valido(brutos.get("Capacidade Máxima")):
        dados["Capacidade Máxima"] = brutos["Capacidade Máxima"]

    eq = identificar_equipamento_dinamico(texto, nome_arquivo, regras, tipo_manual)
    dados["Regra aplicada (RQ.COR.111)"] = eq
    dados["Família (RQ.COR.111)"] = regras.get(eq, {}).get("familia", "Não informada")
    dados["Fonte da identificação"] = "Manual" if tipo_manual != "Automático" else "Automática (RQ.COR.111)"
    return dados


def montar_observacoes_alerta(metadados, padroes_utilizados, pontos):
    alertas = []

    if not pontos:
        alertas.append("Nenhum ponto de calibração foi extraído automaticamente do certificado para validação.")
    else:
        reprovados = [p for p in pontos if p.get("CONCLUSAO") == "Reprovado"]
        if reprovados:
            detalhes_rep = [
                f"{p.get('Grandeza', '')} (Nominal: {p.get('Ponto Nominal', '')} {p.get('Unidade', '')}, "
                f"Erro Total: {fmt_num(p.get('Erro Total'))} > Desvio Aceitável: {fmt_num(p.get('Desvio Aceitável'))})"
                for p in reprovados
            ]
            alertas.append(
                f"{len(reprovados)} ponto(s) reprovado(s) fora do critério RQ.COR.111: "
                + "; ".join(detalhes_rep)
                + "."
            )

    padroes_invalidos = [p for p in padroes_utilizados if p.get("_invalido")]
    if padroes_invalidos:
        detalhes_pad = [
            f"{p.get('Código', '')} ({p.get('Descrição', '')} — validade: {p.get('Validade', '')} [{p.get('Situação', '')}])"
            for p in padroes_invalidos
        ]
        alertas.append(
            "Padrão(ões) com validade vencida ou não confirmada na data da calibração: "
            + "; ".join(detalhes_pad)
            + "."
        )

    eq_cert = normalizar(metadados.get("Equipamento (Certificado)", ""))
    regra_ap = normalizar(metadados.get("Regra aplicada (RQ.COR.111)", ""))
    if eq_cert and regra_ap:
        if ("monitor" in eq_cert and "desfibrilador" in regra_ap) or (
            "desfibrilador" in eq_cert and "monitor" in regra_ap
        ):
            alertas.append(
                f"Divergência de identificação: o certificado descreve '{metadados.get('Equipamento (Certificado)')}', "
                f"mas foi aplicada a regra '{metadados.get('Regra aplicada (RQ.COR.111)')}'."
            )

    return alertas


def calcular_status_geral(pontos, padroes_utilizados):
    if not pontos:
        return "PENDENTE — nenhum ponto extraído"
    tem_reprovado = any(p.get("CONCLUSAO") == "Reprovado" for p in pontos)
    tem_padrao_vencido = any(p.get("_vencido") for p in padroes_utilizados)
    if tem_reprovado and tem_padrao_vencido:
        return "REPROVADO — ponto(s) fora do limite e padrão(ões) vencido(s) na calibração"
    if tem_reprovado:
        return "REPROVADO — pelo menos um ponto excedeu o limite/desvio aceitável"
    if tem_padrao_vencido:
        return "REPROVADO — padrão(ões) utilizado(s) com validade vencida na data da calibração"
    return "APROVADO — todos os pontos estão dentro dos limites e desvios aceitáveis"


def gerar_hash_assinatura(nome_tecnico, numero_os, arquivo_nome, metadados, pontos):
    payload = {
        "nome": nome_tecnico,
        "os": numero_os,
        "arquivo": arquivo_nome,
        "certificado": metadados.get("Nº do Certificado", ""),
        "qtd_pontos": len(pontos),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16].upper()


def gerar_relatorio_pdf(nome_usuario, numero_os, arquivo_nome, metadados,
                        padroes_utilizados, pontos, status_geral, alertas_observacao,
                        assinatura_info):
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4), rightMargin=24, leftMargin=24,
        topMargin=24, bottomMargin=24
    )
    estilos = getSampleStyleSheet()
    conteudo = [
        Paragraph("Relatório — Validador de Certificados (RQ.COR.111)", estilos["Title"]),
        Spacer(1, 8),
        Paragraph(f"<b>Técnico responsável:</b> {escape(nome_usuario or 'Não informado')}", estilos["Normal"]),
        Paragraph(f"<b>Ordem de Serviço:</b> {escape(numero_os or 'Não informada')}", estilos["Normal"]),
        Paragraph(f"<b>Arquivo:</b> {escape(arquivo_nome)}", estilos["Normal"]),
        Paragraph(f"<b>Data de geração:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}", estilos["Normal"]),
        Paragraph(f"<b>Resultado:</b> {escape(status_geral)}", estilos["Normal"]),
        Spacer(1, 8),
        Paragraph("Dados identificados no certificado", estilos["Heading2"]),
    ]

    dados = [["Campo", "Valor"]]
    dados.extend([[escape(str(k)), escape(str(v))] for k, v in metadados.items()])
    tab = Table(dados, colWidths=[170, 580], repeatRows=1)
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]))
    conteudo.append(tab)

    if padroes_utilizados:
        conteudo.extend([Spacer(1, 10), Paragraph("Padrões utilizados pelo laboratório", estilos["Heading2"])])
        dados_pad = [["Código", "Descrição", "Certificado n.º", "Órgão Calibrador", "Validade", "Situação"]]
        for pad in padroes_utilizados:
            dados_pad.append([
                escape(str(pad.get("Código", ""))),
                escape(str(pad.get("Descrição", ""))),
                escape(str(pad.get("Certificado n.º", ""))),
                escape(str(pad.get("Órgão Calibrador", ""))),
                escape(str(pad.get("Validade", ""))),
                escape(str(pad.get("Situação", ""))),
            ])
        tab_pad = Table(dados_pad, colWidths=[95, 165, 100, 140, 100, 150], repeatRows=1)
        tab_pad.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        conteudo.append(tab_pad)

    conteudo.extend([Spacer(1, 10), Paragraph("Pontos extraídos e Validação", estilos["Heading2"])])

    if pontos:
        df_all = pd.DataFrame(pontos)
        for grandeza, grupo in df_all.groupby("Grandeza", sort=False):
            conteudo.append(Spacer(1, 6))
            conteudo.append(Paragraph(f"<b>{escape(str(grandeza))}</b>", estilos["Heading3"]))
            dados_p = [[
                "Unid.", "Nominal", "Lido", "Lim. Mín.", "Lim. Máx.",
                "Erro", "Incerteza", "Erro Total", "Desvio Aceit.", "Conclusão"
            ]]
            for _, p in grupo.iterrows():
                dados_p.append([
                    str(p.get("Unidade", "")),
                    str(p.get("Ponto Nominal", "")),
                    str(p.get("Ponto Lido", "")),
                    str(p.get("Limite Mínimo", "")),
                    str(p.get("Limite Máximo", "")),
                    fmt_num(p.get("Erro")),
                    fmt_num(p.get("Incerteza")),
                    fmt_num(p.get("Erro Total")),
                    fmt_num(p.get("Desvio Aceitável")),
                    str(p.get("CONCLUSAO", "")),
                ])

            tabp = Table(
                dados_p,
                colWidths=[45, 65, 65, 65, 65, 65, 65, 70, 75, 75],
                repeatRows=1,
            )
            tabp.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ]))
            conteudo.append(tabp)
    else:
        conteudo.append(Paragraph("Nenhum ponto extraído automaticamente.", estilos["Normal"]))

    if alertas_observacao:
        conteudo.extend([
            Spacer(1, 10),
            Paragraph("Observação", estilos["Heading2"]),
        ])
        for alerta in alertas_observacao:
            conteudo.append(Paragraph(f"• {escape(alerta)}", estilos["Normal"]))

    if assinatura_info:
        conteudo.extend([
            Spacer(1, 14),
            Paragraph("Assinatura e Liberação Técnica", estilos["Heading2"]),
        ])
        dados_ass = [[
            "Assinado eletronicamente por",
            "Ordem de Serviço (OS)",
            "Data / Hora da Assinatura",
            "Código de Verificação (SHA-256)",
        ], [
            escape(assinatura_info.get("assinante", nome_usuario)),
            escape(numero_os),
            escape(assinatura_info.get("data_hora", "")),
            escape(assinatura_info.get("hash", "")),
        ]]
        tab_ass = Table(dados_ass, colWidths=[240, 150, 170, 190])
        tab_ass.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        conteudo.append(tab_ass)

    doc.build(conteudo)
    buffer.seek(0)
    return buffer


st.title("📄 Validador de Certificados de Calibração")
st.write(
    "Sistema Validador de Calibração — Garantia de Conformidade com a ABNT NBR ISO/IEC 17025 e RQ.COR.111."
)

if st.button("🔄 Recarregar regras (RQ.COR.111)"):
    st.cache_data.clear()
    st.rerun()

try:
    regras_rq111 = obter_regras()
except Exception as e:
    st.error(f"Erro ao carregar regras_rq111.json: {e}")
    st.stop()

col1, col2 = st.columns(2)
with col1:
    nome_usuario = st.text_input("Nome do técnico responsável", placeholder="Digite seu nome")
with col2:
    numero_os = st.text_input("Número da Ordem de Serviço (OS)", placeholder="Ex.: 12875")

opcoes_equipamentos = ["Automático"] + list(regras_rq111.keys())
tipo_forçado = st.selectbox(
    "Tipo de Equipamento (Lista carregada automaticamente da RQ.COR.111)",
    opcoes_equipamentos,
)

pdf_files = st.file_uploader(
    "Envie os certificados de calibração (.pdf)",
    type=["pdf"],
    accept_multiple_files=True,
)

if pdf_files:
    for pdf_file in pdf_files:
        st.divider()
        st.subheader(f"📄 Certificado: {pdf_file.name}")
        nome_seguro = re.sub(r"[^A-Za-z0-9_-]", "_", pdf_file.name)
        try:
            texto = extrair_texto_pdf(pdf_file)
            metadados = extrair_metadados(texto, pdf_file.name, regras_rq111, tipo_forçado)
            equipamento = metadados.get("Regra aplicada (RQ.COR.111)", "")
            padroes_utilizados = extrair_padroes_utilizados(
                texto, metadados.get("Data da calibração", "")
            )
            pontos = validar_pontos_dinamico(texto, equipamento, regras_rq111)
            alertas_observacao = montar_observacoes_alerta(metadados, padroes_utilizados, pontos)
            status_geral = calcular_status_geral(pontos, padroes_utilizados)

            st.write("**📋 Dados identificados no certificado**")
            with st.container(border=True):
                c_top1, c_top2, c_top3 = st.columns([1.2, 1.2, 2.6])
                with c_top1:
                    st.markdown(f"**Nº do Certificado:**  \n{metadados.get('Nº do Certificado', 'Não informado')}")
                with c_top2:
                    st.markdown(f"**Data da calibração:**  \n{metadados.get('Data da calibração', 'Não informada')}")
                with c_top3:
                    st.markdown(f"**Cliente:**  \n{metadados.get('Cliente', 'Não informado')}")

                if metadados.get("Endereço"):
                    st.markdown(f"**Endereço:** {metadados['Endereço']}")

                campos_secundarios = [
                    (k, v)
                    for k, v in metadados.items()
                    if k not in {"Nº do Certificado", "Data da calibração", "Cliente", "Endereço"}
                ]
                if campos_secundarios:
                    st.divider()
                    cols_info = st.columns(2)
                    for idx, (campo, valor) in enumerate(campos_secundarios):
                        with cols_info[idx % 2]:
                            st.markdown(f"**{campo}:** {valor}")

            st.write("**🔬 Padrões utilizados pelo laboratório**")
            if padroes_utilizados:
                vencidos = [p for p in padroes_utilizados if p.get("_vencido")]
                if vencidos:
                    lista_venc = ", ".join(
                        f"{p['Código']} (validade: {p['Validade']})" for p in vencidos
                    )
                    st.error(
                        f"⚠️ **Atenção — Padrão vencido na data da calibração:** {lista_venc}"
                    )
                else:
                    st.success(
                        "✅ Todos os padrões utilizados estavam dentro da validade na data da calibração."
                    )

                df_padroes = pd.DataFrame(padroes_utilizados).drop(columns=["_vencido", "_invalido"])
                st.dataframe(df_padroes, use_container_width=True, hide_index=True)
            else:
                st.info("Nenhum padrão rastreável identificado automaticamente neste certificado.")

            with st.expander("🔍 Conferir texto extraído do PDF (diagnóstico)"):
                st.text_area(
                    "Texto lido do certificado",
                    value=texto,
                    height=220,
                    key=f"texto_extraido_{nome_seguro}",
                )

            if pontos:
                st.write("**📊 Quadros de validação por grandeza**")
                df_exibicao = pd.DataFrame(pontos)
                for grandeza, grupo in df_exibicao.groupby("Grandeza", sort=False):
                    st.markdown(f"#### 🔹 {grandeza}")
                    c1, c2, c3 = st.columns(3)
                    total_g = len(grupo)
                    aprov_g = int((grupo["CONCLUSAO"] == "Aprovado").sum())
                    reprov_g = total_g - aprov_g
                    c1.metric("Pontos avaliados", total_g)
                    c2.metric("Aprovados", aprov_g)
                    c3.metric("Reprovados", reprov_g)
                    st.dataframe(grupo.drop(columns=["Grandeza"]), use_container_width=True, hide_index=True)
            else:
                st.warning("Nenhum ponto de calibração foi encontrado neste certificado.")

            if alertas_observacao:
                st.write("### ⚠️ Observações de não conformidade / inconsistência")
                for alerta in alertas_observacao:
                    st.warning(alerta)

            st.write("### 📌 Resultado automático")
            if status_geral.startswith("APROVADO"):
                st.success(status_geral)
            elif status_geral.startswith("PENDENTE"):
                st.warning(status_geral)
            else:
                st.error(status_geral)

            st.write("### ✍️ Assinatura e Liberação Técnica")
            aprovado_geral = status_geral.startswith("APROVADO")
            dados_tecnico_ok = bool(nome_usuario.strip() and numero_os.strip())
            assinatura_info = None

            if not aprovado_geral:
                st.error(
                    "🚫 **Bloqueado:** O certificado possui não conformidade ou pendência. "
                    "O download do PDF de aprovação só é liberado quando todos os pontos e padrões estiverem aprovados."
                )
            elif not dados_tecnico_ok:
                st.warning(
                    "⚠️ **Preencha o Nome do técnico responsável e o Número da OS** no topo da página para liberar a assinatura e o PDF."
                )
            else:
                with st.container(border=True):
                    confirmar = st.checkbox(
                        "Conferi os dados extraídos, a validade dos padrões e os limites calculados conforme RQ.COR.111.",
                        key=f"conferir_{nome_seguro}",
                    )
                    assinatura_digitada = st.text_input(
                        "Assinatura do técnico (confirme seu nome completo ou iniciais)",
                        value=nome_usuario.strip(),
                        key=f"rubrica_ass_{nome_seguro}",
                    )

                    if confirmar and assinatura_digitada.strip():
                        hash_ass = gerar_hash_assinatura(
                            assinatura_digitada.strip(),
                            numero_os.strip(),
                            pdf_file.name,
                            metadados,
                            pontos,
                        )
                        chave_ts = f"ts_ass_{nome_seguro}_{hash_ass}"
                        if chave_ts not in st.session_state:
                            st.session_state[chave_ts] = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                        assinatura_info = {
                            "assinante": assinatura_digitada.strip(),
                            "data_hora": st.session_state[chave_ts],
                            "hash": hash_ass,
                        }
                        st.success(
                            f"✅ **Assinado por {assinatura_info['assinante']}** em {assinatura_info['data_hora']} "
                            f"| Código: `{hash_ass}`"
                        )
                    else:
                        st.info("Marque a conferência e confirme sua assinatura para liberar o PDF.")

            if aprovado_geral and assinatura_info:
                relatorio = gerar_relatorio_pdf(
                    nome_usuario.strip(),
                    numero_os.strip(),
                    pdf_file.name,
                    metadados,
                    padroes_utilizados,
                    pontos,
                    status_geral,
                    alertas_observacao,
                    assinatura_info,
                )
                st.download_button(
                    "📥 Baixar relatório PDF assinado",
                    data=relatorio,
                    file_name=f"relatorio_aprovado_{nome_seguro}.pdf",
                    mime="application/pdf",
                    key=f"relatorio_{nome_seguro}",
                )
            else:
                st.button(
                    "🔒 Baixar relatório PDF (somente após aprovação e assinatura)",
                    disabled=True,
                    key=f"relatorio_bloq_{nome_seguro}",
                )

        except Exception as e:
            st.error(f"Erro ao processar este certificado: {e}")

st.divider()
st.caption(
    "Validador de Certificados de Calibração — Atendimento à Norma ISO/IEC 17025 e RQ.COR.111."
)