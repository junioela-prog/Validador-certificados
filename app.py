import base64
import calendar
import hashlib
import json
import re
from datetime import date, datetime
from html import escape
from io import BytesIO
from pathlib import Path

import pandas as pd
import pdfplumber
import streamlit as st
import streamlit.components.v1 as components
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from motor_rq111 import (
    carregar_regras,
    fmt_num,
    identificar_equipamento_dinamico,
    normalizar,
    validar_pontos_dinamico,
)

st.set_page_config(page_title="Validador de Certificados", page_icon="📄", layout="wide")

ARQ_USUARIOS = Path("usuarios.json")
ARQ_REGRAS = Path("regras_rq111.json")
PASTA_ANEXOS = Path("anexos_rq")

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


# ==============================================================================
# AUTENTICAÇÃO E GESTÃO DE USUÁRIOS / ANEXO RQ.COR.111
# ==============================================================================
def _hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.strip().encode("utf-8")).hexdigest()


def carregar_usuarios() -> dict:
    if not ARQ_USUARIOS.exists():
        padrao = {
            "junior.santos": {
                "nome": "Junior Antonio da Silva Santos",
                "matricula": "6754",
                "senha_hash": _hash_senha("admin123"),
                "perfil": "ADM",
                "ativo": True,
            }
        }
        salvar_usuarios(padrao)
        return padrao
    try:
        with open(ARQ_USUARIOS, "r", encoding="utf-8") as f:
            dados = json.load(f)
        if not isinstance(dados, dict) or not dados:
            raise ValueError("Arquivo vazio")
        return dados
    except Exception:
        return {
            "junior.santos": {
                "nome": "Junior Antonio da Silva Santos",
                "matricula": "6754",
                "senha_hash": _hash_senha("admin123"),
                "perfil": "ADM",
                "ativo": True,
            }
        }


def salvar_usuarios(usuarios: dict):
    with open(ARQ_USUARIOS, "w", encoding="utf-8") as f:
        json.dump(usuarios, f, ensure_ascii=False, indent=2)


def salvar_regras_json(regras: dict):
    with open(ARQ_REGRAS, "w", encoding="utf-8") as f:
        json.dump(regras, f, ensure_ascii=False, indent=2)
    st.cache_data.clear()


def obter_anexo_rq():
    if not PASTA_ANEXOS.exists():
        return None
    arquivos = sorted(
        [p for p in PASTA_ANEXOS.iterdir() if p.is_file() and not p.name.startswith(".")],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return arquivos[0] if arquivos else None


def tela_login():
    st.markdown("## 🔐 Acesso ao Validador de Certificados (RQ.COR.111)")
    st.caption("Engenharia Clínica — Entre com seu usuário ou faça seu cadastro na aba ao lado.")

    _, col_centro, _ = st.columns([0.9, 1.6, 0.9])
    with col_centro:
        tab_entrar, tab_cadastrar = st.tabs(["🔑 Entrar", "📝 Criar novo cadastro"])

        with tab_entrar:
            with st.form("form_login", border=True):
                login_in = st.text_input("Usuário", placeholder="Ex.: junior.santos ou augusto.santos")
                senha_in = st.text_input("Senha", type="password", placeholder="Digite sua senha")
                entrar = st.form_submit_button("Entrar no sistema", use_container_width=True, type="primary")

                if entrar:
                    usuarios = carregar_usuarios()
                    chave = login_in.strip().lower()
                    user = usuarios.get(chave)
                    if not user or not user.get("ativo", True):
                        st.error("Usuário não encontrado ou inativo.")
                    elif user.get("senha_hash") != _hash_senha(senha_in):
                        st.error("Senha incorreta.")
                    else:
                        st.session_state["usuario_logado"] = {
                            "login": chave,
                            "nome": user.get("nome", chave),
                            "matricula": user.get("matricula", ""),
                            "perfil": user.get("perfil", "TECNICO"),
                        }
                        st.rerun()

        with tab_cadastrar:
            with st.form("form_autocadastro", border=True):
                cad_nome = st.text_input("Nome completo *", placeholder="Ex.: Maria Oliveira Santos")
                cad_login = st.text_input("Usuário desejado (sem espaços) *", placeholder="Ex.: maria.santos").strip().lower()
                cad_mat = st.text_input("Matrícula", placeholder="Ex.: 7123")
                cad_senha = st.text_input("Crie uma senha *", type="password", placeholder="Mínimo 4 caracteres")
                cad_conf = st.text_input("Confirme a senha *", type="password")
                cadastrar = st.form_submit_button("Concluir cadastro e entrar", use_container_width=True, type="primary")

                if cadastrar:
                    usuarios = carregar_usuarios()
                    if not cad_nome.strip() or not cad_login or not cad_senha.strip():
                        st.warning("Preencha Nome completo, Usuário e Senha.")
                    elif not re.match(r"^[a-z0-9._-]+$", cad_login):
                        st.warning("Use apenas letras minúsculas, números, ponto (.), underline (_) ou hífen (-) no usuário.")
                    elif cad_login in usuarios:
                        st.error("Este usuário já está cadastrado. Escolha outro login.")
                    elif len(cad_senha.strip()) < 4:
                        st.warning("A senha deve ter pelo menos 4 caracteres.")
                    elif cad_senha != cad_conf:
                        st.error("A confirmação não confere com a senha digitada.")
                    else:
                        usuarios[cad_login] = {
                            "nome": cad_nome.strip(),
                            "matricula": cad_mat.strip(),
                            "senha_hash": _hash_senha(cad_senha),
                            "perfil": "TECNICO",
                            "ativo": True,
                        }
                        salvar_usuarios(usuarios)
                        st.session_state["usuario_logado"] = {
                            "login": cad_login,
                            "nome": cad_nome.strip(),
                            "matricula": cad_mat.strip(),
                            "perfil": "TECNICO",
                        }
                        st.rerun()


def popover_alterar_senha(usuario_atual: dict):
    with st.popover("🔑 Senha", use_container_width=True):
        st.markdown("**Alterar minha senha**")
        senha_atual = st.text_input("Senha atual", type="password", key="troca_senha_atual")
        nova_senha = st.text_input("Nova senha", type="password", key="troca_nova_senha")
        conf_senha = st.text_input("Confirmar nova senha", type="password", key="troca_conf_senha")
        if st.button("Salvar nova senha", type="primary", use_container_width=True, key="btn_salvar_minha_senha"):
            usuarios = carregar_usuarios()
            login_u = usuario_atual.get("login", "")
            dados_u = usuarios.get(login_u)
            if not dados_u:
                st.error("Usuário não encontrado.")
            elif dados_u.get("senha_hash") != _hash_senha(senha_atual):
                st.error("Senha atual incorreta.")
            elif len(nova_senha.strip()) < 4:
                st.warning("A nova senha deve ter pelo menos 4 caracteres.")
            elif nova_senha != conf_senha:
                st.error("A confirmação não confere com a nova senha.")
            else:
                usuarios[login_u]["senha_hash"] = _hash_senha(nova_senha)
                salvar_usuarios(usuarios)
                st.success("Senha alterada com sucesso!")


def painel_administracao(regras_rq111: dict):
    st.subheader("⚙️ Painel do Administrador (ADM)")
    tab_users, tab_rq, tab_regras = st.tabs([
        "👥 Usuários e Permissões",
        "📎 Anexo Oficial RQ.COR.111",
        "📋 Regras e Parâmetros (JSON)",
    ])

    with tab_users:
        usuarios = carregar_usuarios()
        st.markdown("#### Usuários cadastrados")
        lista_u = []
        for u_login, u_info in usuarios.items():
            lista_u.append({
                "Usuário": u_login,
                "Nome completo": u_info.get("nome", ""),
                "Matrícula": u_info.get("matricula", ""),
                "Perfil": u_info.get("perfil", "TECNICO"),
                "Status": "Ativo" if u_info.get("ativo", True) else "Inativo",
            })
        st.dataframe(pd.DataFrame(lista_u), use_container_width=True, hide_index=True)

        c_add, c_edit = st.columns(2)
        with c_add:
            st.markdown("#### ➕ Adicionar novo usuário")
            with st.form("form_novo_usuario", border=True):
                novo_login = st.text_input("Login (sem espaços)", placeholder="ex.: sabrina.silva").strip().lower()
                novo_nome = st.text_input("Nome completo", placeholder="Nome que sairá no PDF")
                nova_mat = st.text_input("Matrícula", placeholder="Ex.: 6754")
                novo_perfil = st.selectbox("Perfil de acesso", ["TECNICO", "ADM"])
                nova_senha = st.text_input("Senha inicial", type="password")
                if st.form_submit_button("Cadastrar usuário", type="primary"):
                    if not novo_login or not novo_nome or not nova_senha:
                        st.warning("Preencha login, nome completo e senha.")
                    elif novo_login in usuarios:
                        st.error("Este login já existe.")
                    else:
                        usuarios[novo_login] = {
                            "nome": novo_nome.strip(),
                            "matricula": nova_mat.strip(),
                            "senha_hash": _hash_senha(nova_senha),
                            "perfil": novo_perfil,
                            "ativo": True,
                        }
                        salvar_usuarios(usuarios)
                        st.success(f"Usuário '{novo_login}' cadastrado com sucesso!")
                        st.rerun()

        with c_edit:
            st.markdown("#### ✏️ Modificar ou excluir usuário")
            alvo_login = st.selectbox("Selecione o usuário", list(usuarios.keys()), key="sel_edit_user")
            dados_alvo = usuarios[alvo_login]
            with st.form("form_editar_usuario", border=True):
                ed_nome = st.text_input("Nome completo", value=dados_alvo.get("nome", ""))
                ed_mat = st.text_input("Matrícula", value=dados_alvo.get("matricula", ""))
                ed_perfil = st.selectbox(
                    "Perfil",
                    ["TECNICO", "ADM"],
                    index=0 if dados_alvo.get("perfil") != "ADM" else 1,
                )
                ed_ativo = st.checkbox("Usuário ativo", value=dados_alvo.get("ativo", True))
                ed_senha = st.text_input("Nova senha (deixe em branco para manter)", type="password")

                col_b1, col_b2 = st.columns(2)
                salvar_ed = col_b1.form_submit_button("💾 Salvar alterações", type="primary")
                excluir_u = col_b2.form_submit_button("🗑️ Excluir usuário")

                if salvar_ed:
                    usuarios[alvo_login]["nome"] = ed_nome.strip()
                    usuarios[alvo_login]["matricula"] = ed_mat.strip()
                    usuarios[alvo_login]["perfil"] = ed_perfil
                    usuarios[alvo_login]["ativo"] = ed_ativo
                    if ed_senha.strip():
                        usuarios[alvo_login]["senha_hash"] = _hash_senha(ed_senha)
                    salvar_usuarios(usuarios)
                    st.success(f"Dados de '{alvo_login}' atualizados!")
                    st.rerun()

                if excluir_u:
                    qtd_adms = sum(1 for u in usuarios.values() if u.get("perfil") == "ADM" and u.get("ativo", True))
                    if dados_alvo.get("perfil") == "ADM" and qtd_adms <= 1:
                        st.error("Não é possível excluir o único ADM ativo do sistema.")
                    else:
                        del usuarios[alvo_login]
                        salvar_usuarios(usuarios)
                        st.success(f"Usuário '{alvo_login}' excluído.")
                        st.rerun()

    with tab_rq:
        st.markdown("#### 📎 Documento Oficial da RQ.COR.111 (Anexo para consulta)")
        st.caption("O arquivo enviado aqui fica disponível no botão do topo da tela para todos os técnicos baixarem.")
        anexo_atual = obter_anexo_rq()
        if anexo_atual:
            st.info(f"Arquivo atual anexado: **{anexo_atual.name}** ({round(anexo_atual.stat().st_size / 1024, 1)} KB)")
            if st.button("🗑️ Remover anexo atual"):
                anexo_atual.unlink(missing_ok=True)
                st.success("Anexo removido.")
                st.rerun()
        else:
            st.warning("Nenhum arquivo da RQ.COR.111 anexado ainda.")

        arq_rq = st.file_uploader(
            "Enviar/substituir anexo da RQ.COR.111 (.pdf, .xlsx, .docx)",
            type=["pdf", "xlsx", "xls", "docx"],
            key="upload_anexo_rq",
        )
        if arq_rq and st.button("💾 Salvar anexo RQ.COR.111", type="primary"):
            PASTA_ANEXOS.mkdir(parents=True, exist_ok=True)
            for antigo in PASTA_ANEXOS.iterdir():
                if antigo.is_file():
                    antigo.unlink()
            destino = PASTA_ANEXOS / arq_rq.name
            destino.write_bytes(arq_rq.getvalue())
            st.success(f"Anexo '{arq_rq.name}' salvo e disponibilizado no topo!")
            st.rerun()

    with tab_regras:
        st.markdown("#### 📋 Gerenciar equipamentos e limites em `regras_rq111.json`")
        modo_ed = st.radio(
            "Modo de edição",
            ["Editar equipamento existente", "Adicionar novo equipamento", "Excluir equipamento", "Editor JSON avançado"],
            horizontal=True,
        )

        if modo_ed == "Editar equipamento existente":
            eq_sel = st.selectbox("Equipamento", list(regras_rq111.keys()), key="adm_eq_edit")
            bloco_txt = st.text_area(
                f"Configuração de '{eq_sel}' (JSON)",
                value=json.dumps(regras_rq111[eq_sel], ensure_ascii=False, indent=2),
                height=340,
            )
            if st.button("💾 Salvar regra deste equipamento", type="primary"):
                try:
                    novo_obj = json.loads(bloco_txt)
                    regras_rq111[eq_sel] = novo_obj
                    salvar_regras_json(regras_rq111)
                    st.success(f"Regra de '{eq_sel}' salva com sucesso!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"JSON inválido: {exc}")

        elif modo_ed == "Adicionar novo equipamento":
            novo_eq_nome = st.text_input("Nome do novo equipamento (como aparecerá na lista)", placeholder="Ex.: Detector Fetal")
            modelo_base = {
                "familia": "Nova Família",
                "palavras_chave": ["palavra1", "palavra2"],
                "parametros": [
                    {
                        "grandeza": "Frequência Cardíaca Fetal",
                        "unidade": "BPM",
                        "palavras_grandeza": ["bpm", "frequencia"],
                        "desvio_padrao": 5.0,
                        "tipo_desvio_padrao": "fixo",
                        "pontos": [
                            {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0}
                        ],
                    }
                ],
            }
            novo_json_txt = st.text_area(
                "Estrutura de parâmetros (JSON)",
                value=json.dumps(modelo_base, ensure_ascii=False, indent=2),
                height=300,
            )
            if st.button("➕ Criar equipamento na RQ.COR.111", type="primary"):
                if not novo_eq_nome.strip():
                    st.warning("Informe o nome do equipamento.")
                elif novo_eq_nome.strip() in regras_rq111:
                    st.error("Já existe um equipamento com esse nome.")
                else:
                    try:
                        regras_rq111[novo_eq_nome.strip()] = json.loads(novo_json_txt)
                        salvar_regras_json(regras_rq111)
                        st.success(f"Equipamento '{novo_eq_nome.strip()}' adicionado!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"JSON inválido: {exc}")

        elif modo_ed == "Excluir equipamento":
            eq_del = st.selectbox("Selecione o equipamento para excluir", list(regras_rq111.keys()), key="adm_eq_del")
            st.warning(f"Atenção: isso removerá '{eq_del}' do arquivo `regras_rq111.json`.")
            if st.button("🗑️ Confirmar exclusão do equipamento", type="primary"):
                if len(regras_rq111) <= 1:
                    st.error("Não é possível excluir o último equipamento.")
                else:
                    del regras_rq111[eq_del]
                    salvar_regras_json(regras_rq111)
                    st.success(f"Equipamento '{eq_del}' excluído.")
                    st.rerun()

        else:
            json_completo = st.text_area(
                "Arquivo regras_rq111.json completo",
                value=json.dumps(regras_rq111, ensure_ascii=False, indent=2),
                height=420,
            )
            if st.button("💾 Salvar arquivo regras_rq111.json completo", type="primary"):
                try:
                    parsed = json.loads(json_completo)
                    salvar_regras_json(parsed)
                    st.success("Arquivo regras_rq111.json salvo!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro de sintaxe JSON: {exc}")


# ==============================================================================
# FUNÇÕES DE EXTRAÇÃO E VALIDAÇÃO
# ==============================================================================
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

    padrao_linha_lrm = re.compile(
        r"\b([A-Z]{2,6}-[A-Z]{2,6}-\d{2,4})\s+(.+?)\s+([A-Z]?\d{2,6}/\d{2,4})\s+(.+?)\s+((?:[a-zç]+|\d{1,2})/\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        flags=re.IGNORECASE,
    )

    padrao_linha_fres = re.compile(
        r"^(.+?)\s+([A-Z]{2,6}\s*-\s*\d{3,6})\s+([A-Za-z0-9\-]+)\s+(\d{2}/\d{2}/\d{4})\s+(\d{2}/\d{2}/\d{4})\s+([A-Z0-9\s\-/]+)$",
        flags=re.IGNORECASE,
    )

    for linha in bloco.splitlines():
        l_clean = linha.strip()
        if not l_clean:
            continue

        m = padrao_linha_lrm.search(l_clean)
        if m:
            codigo = m.group(1).strip().upper()
            if codigo in codigos_vistos:
                continue
            codigos_vistos.add(codigo)
            descricao = m.group(2).strip()
            certificado = m.group(3).strip()
            orgao = m.group(4).strip()
            validade_str = m.group(5).strip()
        else:
            m_f = padrao_linha_fres.match(l_clean)
            if not m_f:
                continue
            descricao = m_f.group(1).strip()
            codigo = re.sub(r"\s+", "", m_f.group(2).strip().upper())
            if codigo in codigos_vistos:
                continue
            codigos_vistos.add(codigo)
            orgao = m_f.group(3).strip()
            validade_str = m_f.group(5).strip()
            certificado = m_f.group(6).strip()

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
        r"certificado(?:\s+de\s+calibra[çc][ãa]o)?(?:\s+n[º°\.]*)?\s*[:\-]?\s*([A-Z0-9\-/]{4,})",
        texto,
        flags=re.IGNORECASE,
    )
    num_certificado = ""
    if m_cert and m_cert.group(1).lower() not in {"de", "calibracao", "calibração"}:
        num_certificado = m_cert.group(1).strip()

    m_data_cal = re.search(
        r"data\s+da\s+(?:calibra[çc][ãa]o|emiss[ãa]o)\s*[:\-]\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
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

    if not equipamento_certificado:
        m_desc = re.search(r"\bdescri[çc][ãa]o\s*[:\-]\s*([^\n]+)", texto, flags=re.IGNORECASE)
        if m_desc:
            equipamento_certificado = _limpar_campo_inline(m_desc.group(1))

    if not equipamento_certificado:
        m_eq_fres = re.search(r"\bequipamento\s*[:\-]\s*([^\n]+)", texto, flags=re.IGNORECASE)
        if m_eq_fres:
            cand_f = _limpar_campo_inline(m_eq_fres.group(1))
            if cand_f and cand_f.lower() not in {"identificação", "identificacao"}:
                equipamento_certificado = cand_f

    padroes_campos = {
        "Cliente": r"(?:cliente|contratante)\s*[:\-]\s*(.+)",
        "Endereço": r"endere[çc]o\s*[:\-]\s*(.+)",
        "CNPJ": r"CNPJ(?:/CPF)?\s*[:\-]\s*([\d./\-]+)",
        "Fabricante": r"(?:fabricante|marca)\s*[:\-]\s*(.+)",
        "Modelo": r"\bmodelo\s*[:\-]\s*(.+)",
        "Faixa nominal": r"faixa\s+nominal\s*[:\-]\s*(.+)",
        "Número de série": r"(?:n[úu]mero\s+de\s+s[ée]rie|n[º°\.]?\s*s[ée]rie|serial)\s*[:\-]\s*(.+)",
        "Identificação / Tag": r"(?:identifica[çc][ãa]o|tag)\s*[:\-]\s*(.+)",
        "Capacidade Máxima": r"Capacidade\s+M[aá]xima\s*[:\-]\s*([\d,\.]+\s*[kKgG]+)",
    }

    brutos = {}
    for nome, padrao in padroes_campos.items():
        for i, linha in enumerate(linhas):
            m = re.search(padrao, linha, re.IGNORECASE)
            if m:
                valor_limpo = _limpar_campo_inline(m.group(1))
                if not valor_limpo and i + 1 < len(linhas):
                    valor_limpo = _limpar_campo_inline(linhas[i + 1])
                if nome == "Endereço":
                    valor_limpo = re.sub(r"\s*-\s*-\s*", " - ", valor_limpo)
                brutos[nome] = valor_limpo[:180]
                break

    if not brutos.get("Fabricante") and "fresenius" in texto[:350].lower():
        brutos["Fabricante"] = "Fresenius Kabi"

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
    if _valor_valido(brutos.get("Faixa nominal")):
        dados["Faixa nominal"] = brutos["Faixa nominal"]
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


def _categoria_equipamento(texto_norm):
    if not texto_norm:
        return ""
    if "pipeta" in texto_norm or "micropipeta" in texto_norm or "multipette" in texto_norm:
        return "micropipeta"
    if "bomba" in texto_norm or "agilia" in texto_norm or "injectomat" in texto_norm or "volumat" in texto_norm or "lf smart" in texto_norm:
        return "bomba_infusao"
    if "balanca" in texto_norm:
        return "balanca"
    if "termometro" in texto_norm or "termohigrometro" in texto_norm:
        return "termometro"
    if "esfigmomanometro" in texto_norm or "esfigmo" in texto_norm:
        return "esfigmomanometro"
    if "eletrocardiografo" in texto_norm:
        return "eletrocardiografo"
    if "oximetro" in texto_norm and "monitor" not in texto_norm:
        return "oximetro"
    if "triagem" in texto_norm or "sinais vitais" in texto_norm:
        return "monitor_triagem"
    if "multiparametro" in texto_norm or "multiparametrico" in texto_norm or "monitor" in texto_norm:
        return "monitor_multiparametros"
    if "dea" in texto_norm:
        return "dea"
    if "cardioversor" in texto_norm or "desfibrilador" in texto_norm:
        return "cardioversor"
    return ""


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

    cat_cert = _categoria_equipamento(normalizar(metadados.get("Equipamento (Certificado)", "")))
    cat_regra = _categoria_equipamento(normalizar(metadados.get("Regra aplicada (RQ.COR.111)", "")))
    if cat_cert and cat_regra and cat_cert != cat_regra:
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


def quadro_assinatura_opcional(uid):
    state_key = f"assinatura_b64_{uid}"
    if state_key not in st.session_state:
        st.session_state[state_key] = ""

    html_code = f"""
    <div style="font-family: sans-serif; display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 6px;">
      <div style="font-size: 13px; font-weight: 600; color: #334155;">
        Assinatura no quadro (opcional — você pode assinar aqui com o mouse ou liberar apenas com seu nome)
      </div>
      <canvas id="pad_{uid}" width="420" height="125"
              style="border: 1.5px solid #64748b; border-radius: 6px; background-color: #ffffff; cursor: crosshair; touch-action: none;">
      </canvas>
      <div style="display: flex; gap: 10px; align-items: center;">
        <button type="button" id="btn_limpar_{uid}"
                style="padding: 5px 12px; border: 1px solid #cbd5e1; border-radius: 5px; background: #f8fafc; cursor: pointer; font-size: 12px;">
          🧹 Limpar quadro
        </button>
        <button type="button" id="btn_aplicar_{uid}"
                style="padding: 5px 14px; border: 1px solid #0f766e; border-radius: 5px; background: #0f766e; color: #ffffff; cursor: pointer; font-size: 12px; font-weight: 600;">
          ✅ Anexar desenho ao PDF
        </button>
        <span id="status_{uid}" style="font-size: 12px; color: #475569;"></span>
      </div>
    </div>

    <script>
      (function() {{
        const canvas = document.getElementById("pad_{uid}");
        const ctx = canvas.getContext("2d");
        const statusEl = document.getElementById("status_{uid}");
        const btnLimpar = document.getElementById("btn_limpar_{uid}");
        const btnAplicar = document.getElementById("btn_aplicar_{uid}");
        let desenhando = false;
        let temTraco = false;

        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.strokeStyle = "#0b2545";
        ctx.lineWidth = 2.4;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";

        function getPos(e) {{
          const rect = canvas.getBoundingClientRect();
          const clientX = e.touches ? e.touches[0].clientX : e.clientX;
          const clientY = e.touches ? e.touches[0].clientY : e.clientY;
          return {{
            x: (clientX - rect.left) * (canvas.width / rect.width),
            y: (clientY - rect.top) * (canvas.height / rect.height)
          }};
        }}

        function iniciar(e) {{
          e.preventDefault();
          desenhando = true;
          const pos = getPos(e);
          ctx.beginPath();
          ctx.moveTo(pos.x, pos.y);
        }}

        function mover(e) {{
          if (!desenhando) return;
          e.preventDefault();
          const pos = getPos(e);
          ctx.lineTo(pos.x, pos.y);
          ctx.stroke();
          temTraco = true;
        }}

        function finalizar() {{
          desenhando = false;
        }}

        canvas.addEventListener("mousedown", iniciar);
        canvas.addEventListener("mousemove", mover);
        window.addEventListener("mouseup", finalizar);

        canvas.addEventListener("touchstart", iniciar, {{ passive: false }});
        canvas.addEventListener("touchmove", mover, {{ passive: false }});
        window.addEventListener("touchend", finalizar);

        btnLimpar.addEventListener("click", function() {{
          ctx.fillStyle = "#ffffff";
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          temTraco = false;
          statusEl.textContent = "Quadro limpo.";
          statusEl.style.color = "#475569";
          try {{
            const parentDoc = window.parent.document;
            const inputEl = parentDoc.querySelector('input[aria-label="dados_assinatura_{uid}"]');
            if (inputEl) {{
              const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
              nativeSetter.call(inputEl, "");
              inputEl.dispatchEvent(new Event("input", {{ bubbles: true }}));
              inputEl.dispatchEvent(new Event("change", {{ bubbles: true }}));
            }}
          }} catch (err) {{}}
        }});

        btnAplicar.addEventListener("click", function() {{
          if (!temTraco) {{
            statusEl.textContent = "Desenhe antes de anexar.";
            statusEl.style.color = "#b45309";
            return;
          }}
          const dataUrl = canvas.toDataURL("image/png");
          try {{
            const parentDoc = window.parent.document;
            const inputEl = parentDoc.querySelector('input[aria-label="dados_assinatura_{uid}"]');
            if (inputEl) {{
              const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
              nativeSetter.call(inputEl, dataUrl);
              inputEl.dispatchEvent(new Event("input", {{ bubbles: true }}));
              inputEl.dispatchEvent(new Event("change", {{ bubbles: true }}));
              statusEl.textContent = "✅ Desenho anexado ao PDF!";
              statusEl.style.color = "#0f766e";
            }}
          }} catch (err) {{
            statusEl.textContent = "Desenho capturado.";
          }}
        }});
      }})();
    </script>
    """
    components.html(html_code, height=195)

    st.markdown(
        f"""
        <style>
        div[data-testid="stTextInput"]:has(input[aria-label="dados_assinatura_{uid}"]) {{
            position: absolute;
            width: 1px;
            height: 1px;
            overflow: hidden;
            opacity: 0;
            pointer-events: none;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    data_url_atual = st.text_input(
        f"dados_assinatura_{uid}",
        key=state_key,
        label_visibility="collapsed",
    )

    if data_url_atual and data_url_atual.startswith("data:image/png;base64,"):
        try:
            return base64.b64decode(data_url_atual.split(",", 1)[1])
        except Exception:
            return None
    return None


def gerar_hash_assinatura(responsavel, matricula, numero_os, arquivo_nome, metadados, pontos, assinatura_bytes=None):
    hash_img = hashlib.sha256(assinatura_bytes).hexdigest()[:16] if assinatura_bytes else "NOME_ELETRONICO"
    payload = {
        "responsavel": responsavel,
        "matricula": matricula,
        "os": numero_os,
        "arquivo": arquivo_nome,
        "certificado": metadados.get("Nº do Certificado", ""),
        "qtd_pontos": len(pontos),
        "assinatura": hash_img,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16].upper()


def gerar_relatorio_pdf(nome_usuario, numero_os, arquivo_nome, metadados,
                        padroes_utilizados, pontos, status_geral, alertas_observacao,
                        fechamento_info):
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

    if fechamento_info:
        conteudo.extend([
            Spacer(1, 14),
            Paragraph("Dados de Fechamento e Liberação Técnica", estilos["Heading2"]),
        ])
        if fechamento_info.get("assinatura_bytes"):
            celula_assinatura = RLImage(
                BytesIO(fechamento_info["assinatura_bytes"]), width=140, height=40, kind="proportional"
            )
        else:
            celula_assinatura = Paragraph(
                f"<i>Assinado eletronicamente por<br/><b>{escape(fechamento_info.get('responsavel', ''))}</b></i>",
                estilos["Normal"],
            )

        dados_fech = [[
            "Data / Hora",
            "Responsável",
            "Matrícula",
            "Assinatura",
            "Cód. Verificação",
        ], [
            escape(f"{fechamento_info.get('data', '')} {fechamento_info.get('hora', '')}".strip()),
            escape(fechamento_info.get("responsavel", "")),
            escape(fechamento_info.get("matricula", "") or "Não informada"),
            celula_assinatura,
            escape(fechamento_info.get("hash", "")),
        ]]
        tab_fech = Table(dados_fech, colWidths=[115, 200, 100, 195, 140])
        tab_fech.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (3, 1), (3, 1), "CENTER"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        conteudo.append(tab_fech)

    doc.build(conteudo)
    buffer.seek(0)
    return buffer


# ==============================================================================
# FLUXO PRINCIPAL DA APLICAÇÃO
# ==============================================================================
usuario_atual = st.session_state.get("usuario_logado")
if not isinstance(usuario_atual, dict):
    tela_login()
    st.stop()

eh_adm = usuario_atual.get("perfil") == "ADM"

top_info, top_btn_adm, top_senha, top_sair = st.columns([2.9, 1.2, 0.9, 0.8])
with top_info:
    badge_perfil = "🛡️ ADM" if eh_adm else "🔧 Técnico"
    st.markdown(
        f"**{badge_perfil}:** {usuario_atual.get('nome')} "
        f"(`{usuario_atual.get('login')}` | Matrícula: `{usuario_atual.get('matricula') or 'N/I'}`)"
    )
with top_btn_adm:
    if eh_adm:
        mostrar_adm = st.toggle("⚙️ Painel ADM", value=False)
    else:
        mostrar_adm = False
with top_senha:
    popover_alterar_senha(usuario_atual)
with top_sair:
    if st.button("🚪 Sair", use_container_width=True):
        st.session_state.pop("usuario_logado", None)
        st.rerun()

st.title("📄 Validador de Certificados de Calibração")
st.write(
    "Sistema Validador de Calibração — Garantia de Conformidade com a ABNT NBR ISO/IEC 17025 e RQ.COR.111."
)

col_rec, col_anexo, _ = st.columns([1.4, 1.6, 2.0])
with col_rec:
    if st.button("🔄 Recarregar regras (RQ.COR.111)", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

with col_anexo:
    anexo_rq = obter_anexo_rq()
    if anexo_rq:
        st.download_button(
            f"📎 Anexo RQ.COR.111 ({anexo_rq.name})",
            data=anexo_rq.read_bytes(),
            file_name=anexo_rq.name,
            use_container_width=True,
        )
    else:
        st.button("📎 RQ.COR.111 (sem anexo)", disabled=True, use_container_width=True)

try:
    regras_rq111 = obter_regras()
except Exception as e:
    st.error(f"Erro ao carregar regras_rq111.json: {e}")
    st.stop()

if eh_adm and mostrar_adm:
    st.divider()
    painel_administracao(regras_rq111)
    st.stop()

st.divider()

col1, col2 = st.columns([1.4, 1.6])
with col1:
    nome_usuario = st.text_input(
        "Nome do técnico responsável",
        value=usuario_atual.get("nome", ""),
        placeholder="Digite seu nome",
    )
with col2:
    opcoes_equipamentos = ["Automático"] + list(regras_rq111.keys())
    tipo_forcado = st.selectbox(
        "Tipo de Equipamento (Lista carregada automaticamente da RQ.COR.111)",
        opcoes_equipamentos,
    )

pdf_files = st.file_uploader(
    "Envie os certificados de calibração (.pdf) — cada PDF terá seu próprio campo de OS",
    type=["pdf"],
    accept_multiple_files=True,
)

if pdf_files:
    for idx_pdf, pdf_file in enumerate(pdf_files):
        st.divider()
        nome_seguro = f"{idx_pdf}_{re.sub(r'[^A-Za-z0-9_-]', '_', pdf_file.name)}"

        cab_pdf, cab_os = st.columns([2.4, 1.2])
        with cab_pdf:
            st.subheader(f"📄 Certificado {idx_pdf + 1}: {pdf_file.name}")
        with cab_os:
            numero_os_pdf = st.text_input(
                f"Número da OS (Certificado {idx_pdf + 1}) *",
                placeholder="Ex.: 12875",
                key=f"os_pdf_{nome_seguro}",
            )

        try:
            texto = extrair_texto_pdf(pdf_file)
            metadados = extrair_metadados(texto, pdf_file.name, regras_rq111, tipo_forcado)
            if numero_os_pdf.strip():
                metadados["Ordem de Serviço (OS)"] = numero_os_pdf.strip()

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

            st.write("### ✍️ Dados de Fechamento Técnico")
            aprovado_geral = status_geral.startswith("APROVADO")
            dados_tecnico_ok = bool(nome_usuario.strip() and numero_os_pdf.strip())
            fechamento_info = None

            if not aprovado_geral:
                st.error(
                    "🚫 **Bloqueado:** O certificado possui não conformidade ou pendência. "
                    "O fechamento técnico e o download do PDF de aprovação só são liberados quando todos os pontos e padrões estiverem aprovados."
                )
            elif not dados_tecnico_ok:
                st.warning(
                    f"⚠️ **Preencha o Número da OS do Certificado {idx_pdf + 1}** (e o Nome do técnico responsável) para habilitar o fechamento técnico e o PDF."
                )
            else:
                with st.container(border=True):
                    agora = datetime.now()
                    f_col1, f_col2 = st.columns(2)
                    with f_col1:
                        data_fech = st.date_input(
                            "Data",
                            value=agora.date(),
                            format="DD/MM/YYYY",
                            key=f"data_fech_{nome_seguro}",
                        )
                    with f_col2:
                        hora_fech = st.text_input(
                            "Hora",
                            value=agora.strftime("%H:%M"),
                            key=f"hora_fech_{nome_seguro}",
                        )

                    f_col3, f_col4 = st.columns(2)
                    with f_col3:
                        resp_fech = st.text_input(
                            "Responsável",
                            value=nome_usuario.strip(),
                            key=f"resp_fech_{nome_seguro}",
                        )
                    with f_col4:
                        mat_fech = st.text_input(
                            "Matrícula",
                            value=usuario_atual.get("matricula", ""),
                            placeholder="Ex.: 6754",
                            key=f"mat_fech_{nome_seguro}",
                        )

                    confirmar = st.checkbox(
                        "Conferi os dados extraídos, a validade dos padrões e os limites calculados conforme RQ.COR.111.",
                        key=f"conferir_{nome_seguro}",
                    )

                    assinatura_bytes = quadro_assinatura_opcional(nome_seguro)

                    if confirmar and (resp_fech.strip() or assinatura_bytes):
                        responsavel_final = resp_fech.strip() or nome_usuario.strip()
                        hash_ass = gerar_hash_assinatura(
                            responsavel_final,
                            mat_fech.strip(),
                            numero_os_pdf.strip(),
                            pdf_file.name,
                            metadados,
                            pontos,
                            assinatura_bytes,
                        )
                        fechamento_info = {
                            "data": data_fech.strftime("%d/%m/%Y"),
                            "hora": hora_fech.strip(),
                            "responsavel": responsavel_final,
                            "matricula": mat_fech.strip(),
                            "assinatura_bytes": assinatura_bytes,
                            "hash": hash_ass,
                        }
                        modo_ass = "com desenho anexado" if assinatura_bytes else "por assinatura eletrônica (nome)"
                        st.success(
                            f"✅ **Fechamento validado ({modo_ass}) por {responsavel_final}** "
                            f"em {fechamento_info['data']} {fechamento_info['hora']} | Código: `{hash_ass}`"
                        )
                    else:
                        st.info("Marque a caixa de conferência acima (e preencha o Responsável ou desenhe no quadro) para liberar o PDF.")

            if aprovado_geral and fechamento_info:
                relatorio = gerar_relatorio_pdf(
                    fechamento_info["responsavel"],
                    numero_os_pdf.strip(),
                    pdf_file.name,
                    metadados,
                    padroes_utilizados,
                    pontos,
                    status_geral,
                    alertas_observacao,
                    fechamento_info,
                )
                st.download_button(
                    f"📥 Baixar relatório PDF assinado (OS {numero_os_pdf.strip()})",
                    data=relatorio,
                    file_name=f"relatorio_aprovado_OS_{numero_os_pdf.strip()}_{nome_seguro}.pdf",
                    mime="application/pdf",
                    key=f"relatorio_{nome_seguro}",
                )
            else:
                st.button(
                    "🔒 Baixar relatório PDF (somente após aprovação, OS e conferência)",
                    disabled=True,
                    key=f"relatorio_bloq_{nome_seguro}",
                )

        except Exception as e:
            st.error(f"Erro ao processar este certificado: {e}")

st.divider()
st.caption(
    "Validador de Certificados de Calibração — Atendimento à Norma ISO/IEC 17025 e RQ.COR.111."
)


import json
import re
from pathlib import Path
import pandas as pd


def normalizar(valor):
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass

    texto = str(valor).strip().lower()
    substituicoes = {
        "º": "o", "ª": "a", "µ": "u", "μ": "u", "ç": "c",
        "ã": "a", "á": "a", "à": "a", "â": "a", "é": "e",
        "ê": "e", "í": "i", "ó": "o", "ô": "o", "õ": "o", "ú": "u",
        "₂": "2", "₀": "0",
    }
    for antigo, novo in substituicoes.items():
        texto = texto.replace(antigo, novo)

    texto = re.sub(r"[^a-z0-9,./%°+\-∞]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def numero_ptbr(valor):
    if valor is None:
        return None
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return float(valor)

    s = str(valor).strip().replace("−", "-").replace("–", "-")
    if not s:
        return None

    s = re.sub(r"[^0-9,\.eE+\-]", "", s)
    if not s or not re.search(r"\d", s):
        return None

    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")

    try:
        return float(s)
    except ValueError:
        return None


def fmt_num(valor):
    if valor is None:
        return "Não identificado"
    try:
        if pd.isna(valor):
            return "Não identificado"
    except (TypeError, ValueError):
        pass
    return f"{float(valor):.8g}".replace(".", ",")


def carregar_regras(caminho="regras_rq111.json"):
    arq = Path(caminho)
    if not arq.exists():
        raise FileNotFoundError(f"Arquivo de regras não encontrado: {caminho}")
    with open(arq, "r", encoding="utf-8") as f:
        return json.load(f)


def _obter_parametros_equipamento(equipamento, regras):
    config_eq = regras.get(equipamento)
    if not config_eq:
        return []

    parametros = list(config_eq.get("parametros", []))
    base_monitor = config_eq.get("herdar_monitor_de")
    if base_monitor and base_monitor in regras:
        existentes = {normalizar(p.get("grandeza", "")) for p in parametros}
        for p_base in regras[base_monitor].get("parametros", []):
            if normalizar(p_base.get("grandeza", "")) not in existentes:
                parametros.append(p_base)
    return parametros


def _extrair_bloco_instrumento(texto):
    t_norm = normalizar(texto)
    m = re.search(
        r"dados\s+do\s+instrumento(.*?)(?:3\s*\.?\s*condi|condicoes\s+ambientais|4\s*\.?\s*procedimento|procedimento\s+de\s+calibracao|5\s*\.?\s*padrao)",
        t_norm,
        flags=re.DOTALL,
    )
    if m:
        return m.group(1).strip()

    m_fres = re.search(
        r"identificacao\s+do\s+equipamento(.*?)(?:equipamento\s*\(?s\)?\s+utilizado|medicoes\s+e\s+resultados)",
        t_norm,
        flags=re.DOTALL,
    )
    if m_fres:
        return m_fres.group(1).strip()

    return t_norm[:1200]


def _contem_termo(texto_norm, termo):
    if not termo:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(termo)}(?![a-z0-9])", texto_norm))


def _identificar_desfibrilador_especifico(alvo_principal, regras):
    regras_modelos = [
        (
            "Desfibrilador - ZOLL M2",
            lambda t: (_contem_termo(t, "zoll") and _contem_termo(t, "m2"))
            or _contem_termo(t, "zoll m2"),
        ),
        (
            "Desfibrilador - MINDRAY BeneHeart D3",
            lambda t: _contem_termo(t, "beneheart")
            or (_contem_termo(t, "mindray") and _contem_termo(t, "d3")),
        ),
        (
            "Desfibrilador - PHILIPS DFM100",
            lambda t: _contem_termo(t, "dfm100")
            or _contem_termo(t, "dfm 100")
            or (_contem_termo(t, "philips") and _contem_termo(t, "heartstart")),
        ),
        (
            "Desfibrilador - INSTRAMED Cardiomax",
            lambda t: _contem_termo(t, "cardiomax")
            or (_contem_termo(t, "instramed") and (_contem_termo(t, "desfibrilador") or _contem_termo(t, "cardioversor"))),
        ),
        (
            "Desfibrilador DEA - NIHON KOHDEN",
            lambda t: (_contem_termo(t, "nihon") or _contem_termo(t, "kohden"))
            and (_contem_termo(t, "dea") or _contem_termo(t, "cardiolife") or _contem_termo(t, "desfibrilador")),
        ),
    ]
    for eq_nome, matcher in regras_modelos:
        if eq_nome in regras and matcher(alvo_principal):
            return eq_nome
    return None


def _buscar_chave_regra(regras, candidatos):
    for cand in candidatos:
        if cand in regras:
            return cand
    cand_norm = {normalizar(c): c for c in candidatos}
    for chave_real in regras.keys():
        cn = normalizar(chave_real)
        if cn in cand_norm:
            return chave_real
    return None


def identificar_equipamento_dinamico(texto, nome_arquivo, regras, tipo_manual="Automático"):
    if tipo_manual and tipo_manual != "Automático":
        return tipo_manual

    texto_norm = normalizar(texto)
    bloco_inst = _extrair_bloco_instrumento(texto)
    alvo_principal = normalizar(f"{nome_arquivo} {bloco_inst}")

    m_res = re.search(r"resultados\s+da\s+calibracao(.*)", texto_norm, flags=re.DOTALL)
    texto_resultados = m_res.group(1) if m_res else texto_norm

    m_cap = re.search(r"capacidade\s*maxima\s*[:\-]?\s*([\d,\.]+)\s*(kg|g)\b", texto_norm)
    cap_kg = None
    if m_cap:
        val_cap = numero_ptbr(m_cap.group(1))
        unid_cap = m_cap.group(2)
        if val_cap is not None:
            cap_kg = val_cap / 1000.0 if unid_cap == "g" else val_cap

    # 0. Bombas de Infusão e de Seringa (Fresenius / Lifemed)
    eh_fresenius = _contem_termo(alvo_principal, "fresenius") or _contem_termo(texto_norm[:400], "fresenius")
    eh_lifemed = _contem_termo(alvo_principal, "lifemed") or _contem_termo(alvo_principal, "lf smart") or _contem_termo(alvo_principal, "lf line")
    eh_bomba_seringa = (
        _contem_termo(alvo_principal, "seringa")
        or _contem_termo(alvo_principal, "agilia sp")
        or _contem_termo(alvo_principal, "injectomat")
    )
    eh_bomba_infusao = (
        _contem_termo(alvo_principal, "bomba de infusao")
        or _contem_termo(alvo_principal, "agilia vp")
        or _contem_termo(alvo_principal, "volumat")
        or _contem_termo(alvo_principal, "agilia")
        or eh_lifemed
    )

    if eh_bomba_seringa and "Bomba de seringa - Fresenius" in regras:
        return "Bomba de seringa - Fresenius"
    if eh_bomba_infusao:
        if eh_lifemed and "Bomba de infusão - Lifemed" in regras:
            return "Bomba de infusão - Lifemed"
        if eh_fresenius and "Bomba de infusão - Fresenius" in regras:
            return "Bomba de infusão - Fresenius"
        if "Bomba de infusão - Lifemed" in regras:
            return "Bomba de infusão - Lifemed"
        if "Bomba de infusão - Fresenius" in regras:
            return "Bomba de infusão - Fresenius"

    # 1. Balanças
    if _contem_termo(alvo_principal, "balanca") or _contem_termo(alvo_principal, "balancas"):
        if _contem_termo(alvo_principal, "analitica") and "Balança analítica - Área de processamento" in regras:
            return "Balança analítica - Área de processamento"
        if (
            _contem_termo(alvo_principal, "neonatal")
            or _contem_termo(alvo_principal, "pediatrica")
            or (cap_kg is not None and cap_kg <= 30)
        ) and "Balança digital - Neonatal" in regras:
            return "Balança digital - Neonatal"
        if (cap_kg is not None and cap_kg >= 500) and "Balança plataforma 500Kg" in regras:
            return "Balança plataforma 500Kg"
        if "Balança digital e bioimpedância - Adultos" in regras:
            return "Balança digital e bioimpedância - Adultos"

    # 2. Termômetros e Termohigrômetros
    eh_termohigro = (
        _contem_termo(alvo_principal, "termohigrometro")
        or _contem_termo(alvo_principal, "termo higrometro")
        or _contem_termo(alvo_principal, "higrometro")
        or _contem_termo(alvo_principal, "termometro")
    )
    if eh_termohigro:
        if _contem_termo(alvo_principal, "infravermelho"):
            reg_pac = _buscar_chave_regra(regras, ["Termômetro infravermelho - Paciente"])
            reg_mal = _buscar_chave_regra(regras, ["Termômetro infravermelho - Maletas (amostras e medicamentos)"])
            if (
                re.search(r"(?<![\d,\.])(?:36|38|40)(?:[,\.]0+)?\b", texto_resultados)
                and not re.search(r"(?<![\d,\.])(?:2|5|8|15|20)(?:[,\.]0+)?\b", texto_resultados)
                and reg_pac
            ):
                return reg_pac
            if reg_mal:
                return reg_mal

        reg_freezer = _buscar_chave_regra(regras, ["Termômetro ou Termohigrômetro - Freezer"])
        reg_gelad = _buscar_chave_regra(regras, ["Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar"])
        reg_amb = _buscar_chave_regra(regras, [
            "Termohigrômetro - Temperatura Ambiente",
            "Termômetro ou Termohigrômetro - Temperatura Ambiente",
        ])

        if _contem_termo(alvo_principal, "freezer") or re.search(r"(?:°c|oc)\s*[-−]\s*(?:5|10|20)(?:[,\.]\d+)?\b", texto_resultados):
            if reg_freezer:
                return reg_freezer

        if _contem_termo(alvo_principal, "geladeira") or _contem_termo(alvo_principal, "frigobar"):
            if reg_gelad:
                return reg_gelad

        if (
            _contem_termo(alvo_principal, "ambiente")
            or _contem_termo(alvo_principal, "termohigrometro")
            or _contem_termo(alvo_principal, "termo higrometro")
            or _contem_termo(alvo_principal, "higrometro")
            or "sensor interno" in texto_resultados
            or "%ur" in texto_resultados
            or "umidade" in texto_resultados
        ):
            if reg_amb:
                return reg_amb

        if reg_gelad:
            return reg_gelad
        if reg_amb:
            return reg_amb

    # 3. Esfigmomanômetros
    if _contem_termo(alvo_principal, "esfigmomanometro") or _contem_termo(alvo_principal, "esfigmo"):
        if (_contem_termo(alvo_principal, "analogico") or _contem_termo(alvo_principal, "aneroide")) and "Esfigmomanômetro Analógico" in regras:
            return "Esfigmomanômetro Analógico"
        if "Esfigmomanômetro Digital" in regras:
            return "Esfigmomanômetro Digital"

    # 4. Eletrocardiógrafo
    if (
        _contem_termo(alvo_principal, "eletrocardiografo")
        or _contem_termo(alvo_principal, "eletrocardiografos")
        or (
            _contem_termo(alvo_principal, "ecg")
            and not _contem_termo(alvo_principal, "monitor")
            and not _contem_termo(alvo_principal, "desfibrilador")
            and not _contem_termo(alvo_principal, "cardioversor")
        )
    ) and "Eletrocardiógrafo" in regras:
        return "Eletrocardiógrafo"

    # 5. Oxímetro de pulso
    if (
        _contem_termo(alvo_principal, "oximetro")
        or _contem_termo(alvo_principal, "oximetros")
        or _contem_termo(alvo_principal, "oximetria")
    ) and not _contem_termo(alvo_principal, "monitor"):
        if "Oxímetro de pulso (leito ou portátil)" in regras:
            return "Oxímetro de pulso (leito ou portátil)"

    # 6. Monitor de triagem
    if (
        _contem_termo(alvo_principal, "triagem")
        or _contem_termo(alvo_principal, "sinais vitais")
        or _contem_termo(alvo_principal, "spot vital")
        or _contem_termo(alvo_principal, "connex")
    ) and "Monitores de triagem" in regras:
        return "Monitores de triagem"

    # 7. Monitor multiparâmetros
    if (
        _contem_termo(alvo_principal, "multiparametro")
        or _contem_termo(alvo_principal, "multiparametros")
        or _contem_termo(alvo_principal, "multiparametrico")
        or _contem_termo(alvo_principal, "multiparametricos")
        or re.search(r"\b(?:umec|imec|epm|benevision)\s*\d*\b", alvo_principal)
        or (
            _contem_termo(alvo_principal, "monitor")
            and not _contem_termo(alvo_principal, "desfibrilador")
            and not _contem_termo(alvo_principal, "cardioversor")
            and not _contem_termo(alvo_principal, "pressao")
        )
    ) and "Monitores multiparâmetros" in regras:
        return "Monitores multiparâmetros"

    # 8. Desfibriladores específicos / DEA / Cardioversores
    desfib_esp = _identificar_desfibrilador_especifico(alvo_principal, regras)
    if desfib_esp:
        return desfib_esp

    if (
        _contem_termo(alvo_principal, "dea")
        or _contem_termo(alvo_principal, "desfibrilador automatico")
        or _contem_termo(alvo_principal, "desfibrilador externo")
    ) and "Desfibrilador DEA - NIHON KOHDEN" in regras:
        return "Desfibrilador DEA - NIHON KOHDEN"

    if (
        _contem_termo(alvo_principal, "cardioversor")
        or _contem_termo(alvo_principal, "cardioversores")
        or _contem_termo(alvo_principal, "desfibrilador")
    ) and "Cardioversores" in regras:
        return "Cardioversores"

    # 9. Fallback ponderado por palavras-chave exatas
    melhor_eq = None
    melhor_score = 0

    for eq_nome, dados in regras.items():
        palavras = [normalizar(p) for p in dados.get("palavras_chave", []) if p]
        score = sum(len(p) for p in palavras if _contem_termo(alvo_principal, p))
        if score > melhor_score:
            melhor_score = score
            melhor_eq = eq_nome

    if melhor_eq and melhor_score > 0:
        return melhor_eq

    return next(iter(regras.keys()), "Não identificado")


def _linha_bate_chave(texto_norm, chaves):
    for k in chaves:
        if not k:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", texto_norm):
            return True
    return False


def _parametro_temperatura_padrao(parametros):
    for param in parametros:
        if "temperatura" in normalizar(param.get("grandeza", "")):
            return param
    return {
        "grandeza": "Temperatura",
        "unidade": "°C",
        "desvio_padrao": 1.5,
        "tipo_desvio_padrao": "fixo",
        "pontos": [],
    }


def _parametro_umidade_padrao(parametros):
    for param in parametros:
        if "umidade" in normalizar(param.get("grandeza", "")):
            return param
    return {
        "grandeza": "Umidade Relativa",
        "unidade": "%UR",
        "desvio_padrao": 7.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [],
    }


def _selecionar_parametro(parametros, linha_norm, contexto_norm, contexto_pressao):
    if re.match(r"^(?:%ur|%rh|ur|rh)\s+[−\-]?\d", linha_norm):
        return _parametro_umidade_padrao(parametros)

    if len(parametros) == 1:
        return parametros[0]

    mapa_unidades_inicio = [
        (r"^j\s+[−\-]?\d", "energia"),
        (r"^%spo2\s+[−\-]?\d", "oximetria"),
        (r"^bpm\s+[−\-]?\d", "frequencia cardiaca"),
        (r"^(?:brpm|rpm)\s+[−\-]?\d", "respiracao"),
        (r"^(?:°c|oc|c)\s+[−\-]?\d", "temperatura"),
    ]
    for padrao_unid, alvo_grandeza in mapa_unidades_inicio:
        if re.match(padrao_unid, linha_norm):
            for param in parametros:
                if alvo_grandeza in normalizar(param.get("grandeza", "")):
                    return param

    if re.match(r"^%\s+[−\-]?\d", linha_norm):
        for param in parametros:
            g_norm = normalizar(param.get("grandeza", ""))
            if "umidade" in g_norm:
                return param
        for param in parametros:
            g_norm = normalizar(param.get("grandeza", ""))
            if "oximetria" in g_norm:
                return param

    if re.match(r"^mmhg\s+[−\-]?\d", linha_norm):
        alvo_p = contexto_pressao or "sistolica"
        for param in parametros:
            g_norm = normalizar(param.get("grandeza", ""))
            if "pressao" in g_norm and alvo_p in g_norm:
                return param
        nomes_p = {
            "sistolica": "Pressão Não Invasiva - Sistólica",
            "diastolica": "Pressão Não Invasiva - Diastólica",
            "media": "Pressão Não Invasiva - Média",
        }
        return {
            "grandeza": nomes_p.get(alvo_p, "Pressão Não Invasiva"),
            "unidade": "mmHg",
            "desvio_padrao": 5.0,
            "tipo_desvio_padrao": "fixo",
            "pontos": [],
        }

    if "umidade" in linha_norm or "%ur" in linha_norm or "ur" in linha_norm.split():
        return _parametro_umidade_padrao(parametros)

    if "temperatura" in linha_norm or "°c" in linha_norm or "oc" in linha_norm.split():
        return _parametro_temperatura_padrao(parametros)

    for param in parametros:
        chaves = [normalizar(k) for k in param.get("palavras_grandeza", [])]
        if _linha_bate_chave(linha_norm, chaves):
            return param

    if "umidade" in contexto_norm or "%ur" in contexto_norm:
        return _parametro_umidade_padrao(parametros)

    if "temperatura" in contexto_norm:
        return _parametro_temperatura_padrao(parametros)

    for param in parametros:
        chaves = [normalizar(k) for k in param.get("palavras_grandeza", [])]
        if _linha_bate_chave(contexto_norm, chaves):
            return param

    return None


def _buscar_ou_calcular_regra_ponto(param, valor_referencia):
    pontos_config = param.get("pontos", [])
    for item in pontos_config:
        p = float(item["ponto"])
        if abs(valor_referencia - p) <= max(1.5, abs(p) * 0.05):
            return item, False

    desvio_padrao = float(param.get("desvio_padrao", 0.0))
    tipo_padrao = param.get("tipo_desvio_padrao", "fixo")

    if "energia" in normalizar(param.get("grandeza", "")) and valor_referencia < 20:
        tol = max(3.0, round(abs(valor_referencia) * (desvio_padrao / 100.0), 4))
        return {
            "ponto": valor_referencia,
            "desvio": tol,
            "tipo_desvio": "fixo",
            "min": round(valor_referencia - tol, 4),
            "max": round(valor_referencia + tol, 4),
        }, True

    if tipo_padrao == "percentual":
        tol = round(abs(valor_referencia) * (desvio_padrao / 100.0), 4)
    else:
        tol = desvio_padrao

    return {
        "ponto": valor_referencia,
        "desvio": desvio_padrao,
        "tipo_desvio": tipo_padrao,
        "min": round(valor_referencia - tol, 4),
        "max": round(valor_referencia + tol, 4),
    }, True


def _rotulo_grandeza_com_sensor(grandeza_base, sensor_atual):
    if not sensor_atual:
        return grandeza_base
    g_norm = normalizar(grandeza_base)
    if "umidade" in g_norm:
        return f"Umidade Relativa ({sensor_atual})"
    if "temperatura" in g_norm:
        return f"Temperatura ({sensor_atual})"
    return grandeza_base


def _avaliar_ponto(param, ponto_nominal, ponto_lido, erro_val, inc_val, sensor_atual=""):
    regra_ponto, ponto_antigo = _buscar_ou_calcular_regra_ponto(param, ponto_nominal)
    if not regra_ponto:
        return None

    desvio_cfg = float(regra_ponto["desvio"])
    if regra_ponto.get("tipo_desvio") == "percentual":
        tolerancia = abs(ponto_nominal) * (desvio_cfg / 100.0)
    else:
        tolerancia = desvio_cfg

    lim_min = regra_ponto.get("min")
    lim_max = regra_ponto.get("max")

    erro_real = erro_val if erro_val is not None else (ponto_lido - ponto_nominal)
    erro_total = abs(erro_real) + abs(inc_val)

    dentro_tolerancia = erro_total <= (tolerancia + 1e-6)
    dentro_limites = True
    if lim_min is not None and lim_max is not None:
        dentro_limites = ((float(lim_min) - 1.5) <= ponto_lido <= (float(lim_max) + 1.5))

    aprovado = dentro_tolerancia and dentro_limites
    grandeza_exibicao = _rotulo_grandeza_com_sensor(param.get("grandeza", ""), sensor_atual)

    return {
        "Grandeza": grandeza_exibicao,
        "Unidade": param.get("unidade", ""),
        "Ponto Nominal": fmt_num(ponto_nominal),
        "Ponto Lido": fmt_num(ponto_lido),
        "Limite Mínimo": fmt_num(lim_min) if lim_min is not None else "-",
        "Limite Máximo": fmt_num(lim_max) if lim_max is not None else "-",
        "Erro": erro_real,
        "Incerteza": abs(inc_val),
        "Erro Total": erro_total,
        "Desvio Aceitável": tolerancia,
        "Regra": "Ponto antigo (calculado)" if ponto_antigo else "RQ.COR.111",
        "CONCLUSAO": "Aprovado" if aprovado else "Reprovado",
    }


def _extrair_pontos_fresenius(texto_pdf, parametros):
    if not parametros:
        return []
    param = parametros[0]

    medicoes_t1 = {}
    incertezas_u95 = {}

    padrao_linha_fres = re.compile(
        r"^\s*(\d+(?:[,\.]\d+)?)\s*ml/h\s+(.+)$",
        flags=re.IGNORECASE,
    )

    for linha in texto_pdf.splitlines():
        m = padrao_linha_fres.match(linha.strip())
        if not m:
            continue

        nominal = numero_ptbr(m.group(1))
        resto = m.group(2)
        if nominal is None:
            continue

        resto_sem_unid = re.sub(r"ml/h", " ", resto, flags=re.IGNORECASE)
        nums = [numero_ptbr(x) for x in re.findall(r"[−\-]?\d+(?:[,\.]\d+)?", resto_sem_unid)]
        nums = [n for n in nums if n is not None]

        if re.search(r"\b(?:APROVADO|REPROVADO)\b", resto, flags=re.IGNORECASE) and len(nums) >= 6:
            media_lida = nums[3]
            erro_pm = nums[5]
            medicoes_t1[round(nominal, 4)] = (nominal, media_lida, erro_pm)
        elif len(nums) >= 6:
            u95 = nums[3]
            incertezas_u95[round(nominal, 4)] = u95

    itens = []
    for chave_nom, (nominal, media_lida, erro_pm) in medicoes_t1.items():
        u95 = incertezas_u95.get(chave_nom, 0.0)
        item = _avaliar_ponto(param, nominal, media_lida, erro_pm, u95)
        if item and item not in itens:
            itens.append(item)

    return itens


def _extrair_linhas_unidade_lrm(texto_norm, parametros):
    itens = []
    padrao_medicao = re.compile(
        r"(?:^|\s)(°c|oc|%ur|%rh|ur|rh)\s+([−\-]?\d+(?:[,\.]\d+)?)\s+([−\-]?\d+(?:[,\.]\d+)?)\s+([−\-]?\d+(?:[,\.]\d+)?)\s+([−\-]?\d+(?:[,\.]\d+)?)",
        flags=re.IGNORECASE,
    )
    for m in padrao_medicao.finditer(texto_norm):
        unid_raw = m.group(1).lower()
        val1 = numero_ptbr(m.group(2))
        val2 = numero_ptbr(m.group(3))
        erro_val = numero_ptbr(m.group(4))
        inc_val = numero_ptbr(m.group(5))

        if None in (val1, val2, inc_val):
            continue

        if "ur" in unid_raw or "rh" in unid_raw:
            param = _parametro_umidade_padrao(parametros)
        else:
            param = _parametro_temperatura_padrao(parametros)

        item = _avaliar_ponto(param, val1, val2, erro_val, inc_val)
        if item and item not in itens:
            itens.append(item)
    return itens


def _extrair_termohigrometro_linhas(texto_pdf, parametros):
    """Extrai pontos de temperatura e umidade de certificados de termohigrômetro em formatos variados."""
    itens = []
    sensor_atual = ""
    contexto_atual = ""

    for linha in texto_pdf.splitlines():
        l_low = linha.lower().strip()
        linha_norm = normalizar(linha)
        if not l_low:
            continue

        if any(amb in l_low for amb in [
            "temperatura do ar",
            "umidade relativa do ar",
            "pressão atmosférica",
            "pressao atmosferica",
            "hpa",
        ]):
            continue

        if "sensor interno" in linha_norm or "canal 1" in linha_norm or "int " in f"{linha_norm} ":
            sensor_atual = "Sensor Interno - IN"
        elif "sensor externo" in linha_norm or "canal 2" in linha_norm or "ext " in f"{linha_norm} ":
            sensor_atual = "Sensor Externo - OUT"

        if "umidade" in linha_norm or "%ur" in linha_norm or "%rh" in linha_norm:
            contexto_atual = "umidade"
        elif "temperatura" in linha_norm or "°c" in linha_norm or "oc" in linha_norm:
            contexto_atual = "temperatura"

        if any(spec in l_low for spec in [
            "resolução", "resolucao", "fator de abrangência", "fator de abrangencia",
            "grau de liberdade", "valor indicado", "incerteza de medição", "incerteza de medicao",
            "faixa de medição", "faixa de medicao", "condições ambientais", "condicoes ambientais",
        ]):
            continue

        # Caso 1: Linha dupla (ex.: Temperatura e Umidade no mesmo bloco/linha com unidades explícitas)
        m_dupla = re.search(
            r"([−\-]?\d+(?:[,\.]\d+)?)\s*(?:°\s*c|oc)?\s+([−\-]?\d+(?:[,\.]\d+)?)\s*(?:°\s*c|oc)?\s+"
            r"([−\-]?\d+(?:[,\.]\d+)?)\s*(?:°\s*c|oc)?\s+([−\-]?\d+(?:[,\.]\d+)?)\s*(?:°\s*c|oc)?\s+"
            r"([−\-]?\d+(?:[,\.]\d+)?)\s*(?:%ur|%rh|%)\s+([−\-]?\d+(?:[,\.]\d+)?)\s*(?:%ur|%rh|%)?",
            linha_norm,
            flags=re.IGNORECASE,
        )
        if m_dupla:
            t_nom = numero_ptbr(m_dupla.group(1))
            t_lid = numero_ptbr(m_dupla.group(2))
            t_err = numero_ptbr(m_dupla.group(3))
            t_inc = numero_ptbr(m_dupla.group(4))
            u_nom = numero_ptbr(m_dupla.group(5))
            u_lid = numero_ptbr(m_dupla.group(6))
            if None not in (t_nom, t_lid, t_inc):
                item_t = _avaliar_ponto(
                    _parametro_temperatura_padrao(parametros), t_nom, t_lid, t_err, t_inc, sensor_atual
                )
                if item_t and item_t not in itens:
                    itens.append(item_t)
            if None not in (u_nom, u_lid):
                item_u = _avaliar_ponto(
                    _parametro_umidade_padrao(parametros), u_nom, u_lid, None, 0.0, sensor_atual
                )
                if item_u and item_u not in itens:
                    itens.append(item_u)
            continue

        # Caso 2: Linha padrão com pelo menos 4 números (Nominal, Lido, Erro, Incerteza)
        if re.search(r"\b20[2-3]\d\b", linha):
            continue

        nums_raw = re.findall(r"[−\-]?\d+(?:[,\.]\d+)?", linha_norm)
        nums = [numero_ptbr(x) for x in nums_raw]
        nums = [n for n in nums if n is not None]

        if len(nums) >= 4:
            val1, val2, erro_val, inc_val = nums[0], nums[1], nums[2], nums[3]
            if "%ur" in linha_norm or "%rh" in linha_norm or "umidade" in linha_norm or contexto_atual == "umidade":
                param = _parametro_umidade_padrao(parametros)
            else:
                param = _parametro_temperatura_padrao(parametros)

            item = _avaliar_ponto(param, val1, val2, erro_val, inc_val, sensor_atual)
            if item and item not in itens:
                itens.append(item)

    return itens


def validar_pontos_dinamico(texto_pdf, equipamento, regras):
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return []

    texto_total_norm = normalizar(texto_pdf)

    if "incerteza (u95)" in texto_pdf.lower() or "medicoes e resultados" in texto_total_norm:
        pontos_fres = _extrair_pontos_fresenius(texto_pdf, parametros)
        if pontos_fres:
            return pontos_fres

    eh_bomba_fluxo = any("fluxo" in normalizar(p.get("grandeza", "")) for p in parametros)
    eh_regra_termo = any(
        "temperatura" in normalizar(p.get("grandeza", "")) or "umidade" in normalizar(p.get("grandeza", ""))
        for p in parametros
    )

    pos_padrao = texto_total_norm.find("indicado no padrao")
    pos_instrumento = texto_total_norm.find("indicado no instrumento")
    padrao_antes_instrumento = (
        pos_padrao != -1
        and pos_instrumento != -1
        and pos_padrao < pos_instrumento
        and "valor indicado no padrao valor indicado no instrumento" not in texto_total_norm
    )

    pontos_extraidos = []
    linhas = texto_pdf.splitlines()
    capturando_tabela = eh_regra_termo
    contexto_grandeza = ""
    contexto_pressao = ""
    sensor_atual = ""

    for linha in linhas:
        l_low = linha.lower().strip()
        linha_norm = normalizar(linha)

        if not l_low:
            continue

        if any(amb in l_low for amb in [
            "temperatura do ar",
            "umidade relativa do ar",
            "pressão atmosférica",
            "pressao atmosferica",
            "hpa",
        ]):
            continue

        if any(fim in l_low for fim in [
            "condições ambientais",
            "condicoes ambientais",
            "ensaio de excentricidade",
            "curva de calibração",
            "curva de calibracao",
            "***** fim",
            "observações",
            "observacoes",
            "legendas para interpretação",
            "legendas para interpretacao",
        ]):
            if not eh_regra_termo:
                capturando_tabela = False
            sensor_atual = ""
            continue

        if (
            "resultados da calibração" in l_low
            or "resultados da calibracao" in l_low
            or ("valor indicado" in l_low and ("padrão" in l_low or "padrao" in l_low or "instrumento" in l_low))
            or ("incerteza" in l_low and "erro" in l_low)
        ):
            capturando_tabela = True
            continue

        if not capturando_tabela:
            continue

        if eh_bomba_fluxo:
            if re.match(r"^volume\b", linha_norm):
                contexto_grandeza = "volume_ignorar"
                continue
            if re.match(r"^fluxo\b", linha_norm):
                contexto_grandeza = "fluxo ml/h"
                continue
            if contexto_grandeza == "volume_ignorar" and re.match(r"^ml\s+[\d,\.]", linha_norm):
                continue

        if "sensor interno" in linha_norm:
            sensor_atual = "Sensor Interno - IN"
        elif "sensor externo" in linha_norm:
            sensor_atual = "Sensor Externo - OUT"

        if "sistolica" in linha_norm:
            contexto_pressao = "sistolica"
            contexto_grandeza = linha_norm
            continue
        if "diastolica" in linha_norm:
            contexto_pressao = "diastolica"
            contexto_grandeza = linha_norm
            continue
        if "pressao media" in linha_norm or "pni media" in linha_norm:
            contexto_pressao = "media"
            contexto_grandeza = linha_norm
            continue

        if any(spec in l_low for spec in [
            "carga mínima",
            "carga minima",
            "capacidade máxima",
            "capacidade maxima",
            "resolução",
            "resolucao",
            "fator de abrangência",
            "fator de abrangencia",
            "grau de liberdade",
            "valor indicado",
            "incerteza de medição",
            "incerteza de medicao",
            "valor de uma divis",
            "faixa de medição",
            "faixa de medicao",
            "temperatura de referência",
            "temperatura de referencia",
        ]):
            continue

        linha_sem_siglas = re.sub(r"\b(spo2|etco2|co2|m2|d3|dfm100)\b", " ", linha_norm)
        match_nums = re.findall(r"([−\-\d,\.]+)", linha_sem_siglas)

        if len(match_nums) < 4:
            if any(w in linha_norm for w in [
                "frequencia cardiaca", "oximetria", "spo2",
                "respiratoria", "respiracao", "capnografia",
                "etco2", "energia", "temperatura", "umidade", "fluxo"
            ]):
                contexto_grandeza = linha_norm
            else:
                for p in parametros:
                    chaves_p = [normalizar(k) for k in p.get("palavras_grandeza", [])]
                    if _linha_bate_chave(linha_norm, chaves_p):
                        contexto_grandeza = linha_norm
                        break
            continue

        if re.search(r"\b20[2-3]\d\b", linha):
            continue

        val1 = numero_ptbr(match_nums[0])
        val2 = numero_ptbr(match_nums[1])
        erro_val = numero_ptbr(match_nums[2])
        inc_val = numero_ptbr(match_nums[3])

        if val1 is None or val2 is None or inc_val is None:
            continue

        param = _selecionar_parametro(parametros, linha_norm, contexto_grandeza, contexto_pressao)
        if not param:
            continue

        if padrao_antes_instrumento:
            ponto_nominal = val2
            ponto_lido = val1
        elif "energia" in normalizar(param.get("grandeza", "")) and (val2 % 5 == 0 and val1 % 5 != 0):
            ponto_nominal = val2
            ponto_lido = val1
        else:
            ponto_nominal = val1
            ponto_lido = val2

        item = _avaliar_ponto(param, ponto_nominal, ponto_lido, erro_val, inc_val, sensor_atual=sensor_atual)
        if item and item not in pontos_extraidos:
            pontos_extraidos.append(item)

    if eh_regra_termo:
        if not pontos_extraidos:
            pontos_extraidos = _extrair_linhas_unidade_lrm(texto_total_norm, parametros)
        if not pontos_extraidos:
            pontos_extraidos = _extrair_termohigrometro_linhas(texto_pdf, parametros)

    return pontos_extraidos


{
  "Balança digital e bioimpedância - Adultos": {
    "familia": "Balanças",
    "palavras_chave": ["balanca", "adulto", "bioimpedancia"],
    "parametros": [
      {
        "grandeza": "Massa",
        "unidade": "kg",
        "palavras_grandeza": ["massa", "peso", "kg"],
        "desvio_padrao": 0.3,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 20, "desvio": 0.3, "tipo_desvio": "fixo", "min": 19.70, "max": 20.30},
          {"ponto": 40, "desvio": 0.3, "tipo_desvio": "fixo", "min": 39.70, "max": 40.30},
          {"ponto": 60, "desvio": 0.3, "tipo_desvio": "fixo", "min": 59.70, "max": 60.30},
          {"ponto": 80, "desvio": 0.3, "tipo_desvio": "fixo", "min": 79.70, "max": 80.30},
          {"ponto": 100, "desvio": 0.3, "tipo_desvio": "fixo", "min": 99.70, "max": 100.30}
        ]
      }
    ]
  },
  "Balança digital - Neonatal": {
    "familia": "Balanças",
    "palavras_chave": ["balanca", "neonatal", "pediatrica"],
    "parametros": [
      {
        "grandeza": "Massa",
        "unidade": "kg",
        "palavras_grandeza": ["massa", "peso", "kg"],
        "desvio_padrao": 0.20,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 2, "desvio": 0.20, "tipo_desvio": "fixo", "min": 1.800, "max": 2.200},
          {"ponto": 5, "desvio": 0.20, "tipo_desvio": "fixo", "min": 4.800, "max": 5.200},
          {"ponto": 10, "desvio": 0.20, "tipo_desvio": "fixo", "min": 9.800, "max": 10.200},
          {"ponto": 20, "desvio": 0.20, "tipo_desvio": "fixo", "min": 19.800, "max": 20.200},
          {"ponto": 25, "desvio": 0.20, "tipo_desvio": "fixo", "min": 24.800, "max": 25.200}
        ]
      }
    ]
  },
  "Balança analítica - Área de processamento": {
    "familia": "Balanças",
    "palavras_chave": ["balanca", "analitica"],
    "parametros": [
      {
        "grandeza": "Massa",
        "unidade": "g",
        "palavras_grandeza": ["massa", "peso", "g"],
        "desvio_padrao": 0.5,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 10, "desvio": 0.5, "tipo_desvio": "percentual", "min": 9.950, "max": 10.050},
          {"ponto": 50, "desvio": 0.5, "tipo_desvio": "percentual", "min": 49.750, "max": 50.250},
          {"ponto": 100, "desvio": 0.5, "tipo_desvio": "percentual", "min": 99.500, "max": 100.500}
        ]
      }
    ]
  },
  "Balança plataforma 500Kg": {
    "familia": "Balanças",
    "palavras_chave": ["balanca", "500kg", "500 kg"],
    "parametros": [
      {
        "grandeza": "Massa",
        "unidade": "kg",
        "palavras_grandeza": ["massa", "peso", "kg"],
        "desvio_padrao": 0.3,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 20, "desvio": 0.3, "tipo_desvio": "fixo", "min": 19.70, "max": 20.30},
          {"ponto": 40, "desvio": 0.3, "tipo_desvio": "fixo", "min": 39.70, "max": 40.30},
          {"ponto": 60, "desvio": 0.3, "tipo_desvio": "fixo", "min": 59.70, "max": 60.30},
          {"ponto": 80, "desvio": 0.3, "tipo_desvio": "fixo", "min": 79.70, "max": 80.30},
          {"ponto": 100, "desvio": 0.3, "tipo_desvio": "fixo", "min": 99.70, "max": 100.30},
          {"ponto": 160, "desvio": 0.3, "tipo_desvio": "fixo", "min": 159.70, "max": 160.30}
        ]
      }
    ]
  },
  "Cardioversores": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["cardioversor", "cardioversores"],
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "cardioversao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 30, "desvio": 15.0, "tipo_desvio": "percentual", "min": 25.50, "max": 34.50},
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 100, "desvio": 15.0, "tipo_desvio": "percentual", "min": 85.00, "max": 115.00},
          {"ponto": 150, "desvio": 15.0, "tipo_desvio": "percentual", "min": 127.50, "max": 172.50},
          {"ponto": 200, "desvio": 15.0, "tipo_desvio": "percentual", "min": 170.00, "max": 230.00}
        ]
      },
      {
        "grandeza": "Oximetria (SpO2)",
        "unidade": "%",
        "palavras_grandeza": ["spo2", "oximetria", "saturacao", "oxigenio"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 70, "desvio": 3.0, "tipo_desvio": "percentual", "min": 67.9, "max": 72.1},
          {"ponto": 83, "desvio": 3.0, "tipo_desvio": "percentual", "min": 80.5, "max": 85.5},
          {"ponto": 97, "desvio": 3.0, "tipo_desvio": "percentual", "min": 94.1, "max": 99.9}
        ]
      },
      {
        "grandeza": "Frequência Cardíaca (FC)",
        "unidade": "BPM",
        "palavras_grandeza": ["bpm", "frequencia cardiaca", "ecg", "eletrocardiograma", "pulso", "batimentos"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 60, "desvio": 5.0, "tipo_desvio": "fixo", "min": 55.0, "max": 65.0},
          {"ponto": 100, "desvio": 5.0, "tipo_desvio": "fixo", "min": 95.0, "max": 105.0},
          {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0},
          {"ponto": 240, "desvio": 5.0, "tipo_desvio": "fixo", "min": 235.0, "max": 245.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Sistólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["sistolica", "pni sistolica", "nibp sistolica", "pas"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 60, "desvio": 5.0, "tipo_desvio": "fixo", "min": 55.0, "max": 65.0},
          {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0},
          {"ponto": 200, "desvio": 5.0, "tipo_desvio": "fixo", "min": 195.0, "max": 205.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Diastólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["diastolica", "pni diastolica", "nibp diastolica", "pad"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 80, "desvio": 5.0, "tipo_desvio": "fixo", "min": 75.0, "max": 85.0},
          {"ponto": 150, "desvio": 5.0, "tipo_desvio": "fixo", "min": 145.0, "max": 155.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Média",
        "unidade": "mmHg",
        "palavras_grandeza": ["pressao media", "pni media", "nibp media", "pam", "map"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 40, "desvio": 5.0, "tipo_desvio": "fixo", "min": 35.0, "max": 45.0},
          {"ponto": 93, "desvio": 5.0, "tipo_desvio": "fixo", "min": 88.0, "max": 98.0},
          {"ponto": 167, "desvio": 5.0, "tipo_desvio": "fixo", "min": 162.0, "max": 172.0}
        ]
      },
      {
        "grandeza": "Respiração (FR)",
        "unidade": "BRPM",
        "palavras_grandeza": ["respiracao", "brpm", "rpm", "frequencia respiratoria", "resp"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 15, "desvio": 3.0, "tipo_desvio": "fixo", "min": 12.0, "max": 18.0},
          {"ponto": 20, "desvio": 3.0, "tipo_desvio": "fixo", "min": 17.0, "max": 23.0},
          {"ponto": 30, "desvio": 3.0, "tipo_desvio": "fixo", "min": 27.0, "max": 33.0}
        ]
      },
      {
        "grandeza": "Capnografia (ETCO2)",
        "unidade": "mmHg",
        "palavras_grandeza": ["capnografia", "etco2", "co2"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 35, "desvio": 5.0, "tipo_desvio": "fixo", "min": 30.00, "max": 40.00}
        ]
      }
    ]
  },
  "Desfibrilador - ZOLL M2": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["zoll", "m2"],
    "herdar_monitor_de": "Cardioversores",
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "cardioversao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 70, "desvio": 15.0, "tipo_desvio": "percentual", "min": 59.50, "max": 80.50},
          {"ponto": 85, "desvio": 15.0, "tipo_desvio": "percentual", "min": 72.25, "max": 97.75},
          {"ponto": 120, "desvio": 15.0, "tipo_desvio": "percentual", "min": 102.00, "max": 138.00},
          {"ponto": 150, "desvio": 15.0, "tipo_desvio": "percentual", "min": 127.50, "max": 172.50},
          {"ponto": 200, "desvio": 15.0, "tipo_desvio": "percentual", "min": 170.00, "max": 230.00}
        ]
      }
    ]
  },
  "Desfibrilador - MINDRAY BeneHeart D3": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["mindray", "beneheart", "d3"],
    "herdar_monitor_de": "Cardioversores",
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "cardioversao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 70, "desvio": 15.0, "tipo_desvio": "percentual", "min": 59.50, "max": 80.50},
          {"ponto": 100, "desvio": 15.0, "tipo_desvio": "percentual", "min": 85.00, "max": 115.00},
          {"ponto": 200, "desvio": 15.0, "tipo_desvio": "percentual", "min": 170.00, "max": 230.00}
        ]
      }
    ]
  },
  "Desfibrilador - PHILIPS DFM100": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["philips", "dfm100", "dfm 100"],
    "herdar_monitor_de": "Cardioversores",
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "cardioversao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 150, "desvio": 15.0, "tipo_desvio": "percentual", "min": 127.50, "max": 172.50}
        ]
      }
    ]
  },
  "Desfibrilador - INSTRAMED Cardiomax": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["instramed", "cardiomax"],
    "herdar_monitor_de": "Cardioversores",
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "cardioversao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 150, "desvio": 15.0, "tipo_desvio": "percentual", "min": 127.50, "max": 172.50},
          {"ponto": 200, "desvio": 15.0, "tipo_desvio": "percentual", "min": 170.00, "max": 230.00}
        ]
      }
    ]
  },
  "Desfibrilador DEA - NIHON KOHDEN": {
    "familia": "Cardioversor e Desfibrilador Automático (DEA)",
    "palavras_chave": ["nihon", "kohden", "dea"],
    "parametros": [
      {
        "grandeza": "Energia Descarregada",
        "unidade": "J",
        "palavras_grandeza": ["energia", "joule", "desfibrilacao", "carga"],
        "desvio_padrao": 15.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 50, "desvio": 15.0, "tipo_desvio": "percentual", "min": 42.50, "max": 57.50},
          {"ponto": 70, "desvio": 15.0, "tipo_desvio": "percentual", "min": 59.50, "max": 80.50},
          {"ponto": 150, "desvio": 15.0, "tipo_desvio": "percentual", "min": 127.50, "max": 172.50},
          {"ponto": 200, "desvio": 15.0, "tipo_desvio": "percentual", "min": 170.00, "max": 230.00}
        ]
      }
    ]
  },
  "Monitores multiparâmetros": {
    "familia": "Monitores multiparâmetros",
    "palavras_chave": ["monitor multiparametro", "monitor multiparametrico", "multiparametro", "multiparametrico"],
    "parametros": [
      {
        "grandeza": "Oximetria (SpO2)",
        "unidade": "%",
        "palavras_grandeza": ["spo2", "oximetria", "saturacao", "oxigenio"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 70, "desvio": 3.0, "tipo_desvio": "percentual", "min": 67.9, "max": 72.1},
          {"ponto": 83, "desvio": 3.0, "tipo_desvio": "percentual", "min": 80.5, "max": 85.5},
          {"ponto": 97, "desvio": 3.0, "tipo_desvio": "percentual", "min": 94.1, "max": 99.9}
        ]
      },
      {
        "grandeza": "Frequência Cardíaca (FC)",
        "unidade": "BPM",
        "palavras_grandeza": ["bpm", "frequencia cardiaca", "ecg", "eletrocardiograma", "pulso", "batimentos"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 100, "desvio": 5.0, "tipo_desvio": "fixo", "min": 95.0, "max": 105.0},
          {"ponto": 240, "desvio": 5.0, "tipo_desvio": "fixo", "min": 235.0, "max": 245.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Sistólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["sistolica", "pni sistolica", "nibp sistolica", "pas"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 60, "desvio": 5.0, "tipo_desvio": "fixo", "min": 55.0, "max": 65.0},
          {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0},
          {"ponto": 200, "desvio": 5.0, "tipo_desvio": "fixo", "min": 195.0, "max": 205.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Diastólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["diastolica", "pni diastolica", "nibp diastolica", "pad"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 80, "desvio": 5.0, "tipo_desvio": "fixo", "min": 75.0, "max": 85.0},
          {"ponto": 150, "desvio": 5.0, "tipo_desvio": "fixo", "min": 145.0, "max": 155.0}
        ]
      },
      {
        "grandeza": "Respiração (FR)",
        "unidade": "BRPM",
        "palavras_grandeza": ["respiracao", "brpm", "rpm", "frequencia respiratoria", "resp"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 15, "desvio": 3.0, "tipo_desvio": "fixo", "min": 12.0, "max": 18.0},
          {"ponto": 20, "desvio": 3.0, "tipo_desvio": "fixo", "min": 17.0, "max": 23.0},
          {"ponto": 30, "desvio": 3.0, "tipo_desvio": "fixo", "min": 27.0, "max": 33.0}
        ]
      }
    ]
  },
  "Monitores de triagem": {
    "familia": "Monitores de triagem",
    "palavras_chave": ["monitor de triagem", "triagem"],
    "parametros": [
      {
        "grandeza": "Oximetria (SpO2)",
        "unidade": "%",
        "palavras_grandeza": ["spo2", "oximetria", "saturacao", "oxigenio"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 70, "desvio": 3.0, "tipo_desvio": "percentual", "min": 67.9, "max": 72.1},
          {"ponto": 83, "desvio": 3.0, "tipo_desvio": "percentual", "min": 80.5, "max": 85.5},
          {"ponto": 97, "desvio": 3.0, "tipo_desvio": "percentual", "min": 94.1, "max": 99.9}
        ]
      },
      {
        "grandeza": "Frequência Cardíaca da Oximetria (FC)",
        "unidade": "BPM",
        "palavras_grandeza": ["bpm", "frequencia cardiaca", "frequencia de pulso", "pulso", "batimentos"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 100, "desvio": 5.0, "tipo_desvio": "fixo", "min": 95.0, "max": 105.0},
          {"ponto": 240, "desvio": 5.0, "tipo_desvio": "fixo", "min": 235.0, "max": 245.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Sistólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["sistolica", "pni sistolica", "nibp sistolica", "pas"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 60, "desvio": 5.0, "tipo_desvio": "fixo", "min": 55.0, "max": 65.0},
          {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0},
          {"ponto": 200, "desvio": 5.0, "tipo_desvio": "fixo", "min": 195.0, "max": 205.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Diastólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["diastolica", "pni diastolica", "nibp diastolica", "pad"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 80, "desvio": 5.0, "tipo_desvio": "fixo", "min": 75.0, "max": 85.0},
          {"ponto": 150, "desvio": 5.0, "tipo_desvio": "fixo", "min": 145.0, "max": 155.0}
        ]
      },
      {
        "grandeza": "Temperatura",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "temp"],
        "desvio_padrao": 0.8,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 36, "desvio": 0.8, "tipo_desvio": "fixo", "min": 35.2, "max": 36.8},
          {"ponto": 38, "desvio": 0.8, "tipo_desvio": "fixo", "min": 37.2, "max": 38.8},
          {"ponto": 40, "desvio": 0.8, "tipo_desvio": "fixo", "min": 39.2, "max": 40.8}
        ]
      }
    ]
  },
  "Oxímetro de pulso (leito ou portátil)": {
    "familia": "Oxímetro de pulso (leito ou portátil)",
    "palavras_chave": ["oximetro de pulso", "oximetro portatil", "oximetro de leito", "oximetro"],
    "parametros": [
      {
        "grandeza": "Oximetria (SpO2)",
        "unidade": "%",
        "palavras_grandeza": ["spo2", "oximetria", "saturacao", "oxigenio"],
        "desvio_padrao": 3.0,
        "tipo_desvio_padrao": "percentual",
        "pontos": [
          {"ponto": 70, "desvio": 3.0, "tipo_desvio": "percentual", "min": 67.9, "max": 72.1},
          {"ponto": 83, "desvio": 3.0, "tipo_desvio": "percentual", "min": 80.5, "max": 85.5},
          {"ponto": 97, "desvio": 3.0, "tipo_desvio": "percentual", "min": 94.1, "max": 99.9}
        ]
      },
      {
        "grandeza": "Frequência Cardíaca da Oximetria (FC)",
        "unidade": "BPM",
        "palavras_grandeza": ["bpm", "frequencia cardiaca", "frequencia de pulso", "pulso", "batimentos"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 100, "desvio": 5.0, "tipo_desvio": "fixo", "min": 95.0, "max": 105.0},
          {"ponto": 240, "desvio": 5.0, "tipo_desvio": "fixo", "min": 235.0, "max": 245.0}
        ]
      }
    ]
  },
  "Esfigmomanômetro Digital": {
    "familia": "Esfigmomanômetro Digital",
    "palavras_chave": ["esfigmomanometro digital", "esfigmo digital", "monitor de pressao arterial digital"],
    "parametros": [
      {
        "grandeza": "Pressão Não Invasiva - Sistólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["sistolica", "pni sistolica", "nibp sistolica", "pas"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 60, "desvio": 5.0, "tipo_desvio": "fixo", "min": 55.0, "max": 65.0},
          {"ponto": 120, "desvio": 5.0, "tipo_desvio": "fixo", "min": 115.0, "max": 125.0},
          {"ponto": 200, "desvio": 5.0, "tipo_desvio": "fixo", "min": 195.0, "max": 205.0}
        ]
      },
      {
        "grandeza": "Pressão Não Invasiva - Diastólica",
        "unidade": "mmHg",
        "palavras_grandeza": ["diastolica", "pni diastolica", "nibp diastolica", "pad"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 80, "desvio": 5.0, "tipo_desvio": "fixo", "min": 75.0, "max": 85.0},
          {"ponto": 150, "desvio": 5.0, "tipo_desvio": "fixo", "min": 145.0, "max": 155.0}
        ]
      }
    ]
  },
  "Esfigmomanômetro Analógico": {
    "familia": "Esfigmomanômetro Analógico",
    "palavras_chave": ["esfigmomanometro analogico", "esfigmo analogico", "esfigmomanometro aneroide"],
    "parametros": [
      {
        "grandeza": "Pressão",
        "unidade": "mmHg",
        "palavras_grandeza": ["pressao", "mmhg", "manometro"],
        "desvio_padrao": 4.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 40, "desvio": 4.0, "tipo_desvio": "fixo", "min": 36.0, "max": 44.0},
          {"ponto": 80, "desvio": 4.0, "tipo_desvio": "fixo", "min": 76.0, "max": 84.0},
          {"ponto": 120, "desvio": 4.0, "tipo_desvio": "fixo", "min": 116.0, "max": 124.0},
          {"ponto": 240, "desvio": 4.0, "tipo_desvio": "fixo", "min": 236.0, "max": 244.0},
          {"ponto": 280, "desvio": 4.0, "tipo_desvio": "fixo", "min": 276.0, "max": 284.0}
        ]
      }
    ]
  },
  "Eletrocardiógrafo": {
    "familia": "Eletrocardiógrafo",
    "palavras_chave": ["eletrocardiografo", "eletrocardiograma"],
    "parametros": [
      {
        "grandeza": "Frequência Cardíaca (FC)",
        "unidade": "BPM",
        "palavras_grandeza": ["bpm", "frequencia cardiaca", "ecg", "eletrocardiograma", "pulso", "batimentos"],
        "desvio_padrao": 5.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 30, "desvio": 5.0, "tipo_desvio": "fixo", "min": 25.0, "max": 35.0},
          {"ponto": 100, "desvio": 5.0, "tipo_desvio": "fixo", "min": 95.0, "max": 105.0},
          {"ponto": 240, "desvio": 5.0, "tipo_desvio": "fixo", "min": 235.0, "max": 245.0}
        ]
      }
    ]
  },
  "Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar": {
    "familia": "Termômetros e Termohigrômetros",
    "palavras_chave": ["termometro", "termohigrometro", "geladeira", "frigobar", "sensor externo", "out"],
    "parametros": [
      {
        "grandeza": "Temperatura (Sensor Externo - OUT)",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "sensor externo", "out", "geladeira", "frigobar"],
        "desvio_padrao": 1.5,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 2, "desvio": 1.5, "tipo_desvio": "fixo", "min": 0.50, "max": 3.50},
          {"ponto": 5, "desvio": 1.5, "tipo_desvio": "fixo", "min": 3.50, "max": 6.50},
          {"ponto": 8, "desvio": 1.5, "tipo_desvio": "fixo", "min": 6.50, "max": 9.50}
        ]
      },
      {
        "grandeza": "Umidade Relativa",
        "unidade": "%UR",
        "palavras_grandeza": ["umidade", "umidade relativa", "%ur", "ur", "rh"],
        "desvio_padrao": 7.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 50, "desvio": 7.0, "tipo_desvio": "fixo", "min": 43.00, "max": 57.00},
          {"ponto": 60, "desvio": 7.0, "tipo_desvio": "fixo", "min": 53.00, "max": 67.00},
          {"ponto": 70, "desvio": 7.0, "tipo_desvio": "fixo", "min": 63.00, "max": 77.00}
        ]
      }
    ]
  },
  "Termômetro ou Termohigrômetro - Freezer": {
    "familia": "Termômetros e Termohigrômetros",
    "palavras_chave": ["termometro", "termohigrometro", "freezer", "sensor externo", "out"],
    "parametros": [
      {
        "grandeza": "Temperatura (Sensor Externo - OUT)",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "sensor externo", "out", "freezer"],
        "desvio_padrao": 1.5,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": -5, "desvio": 1.5, "tipo_desvio": "fixo", "min": -6.50, "max": -3.50},
          {"ponto": -10, "desvio": 1.5, "tipo_desvio": "fixo", "min": -11.50, "max": -8.50},
          {"ponto": -20, "desvio": 1.5, "tipo_desvio": "fixo", "min": -21.50, "max": -18.50}
        ]
      },
      {
        "grandeza": "Umidade Relativa",
        "unidade": "%UR",
        "palavras_grandeza": ["umidade", "umidade relativa", "%ur", "ur", "rh"],
        "desvio_padrao": 7.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 52, "desvio": 7.0, "tipo_desvio": "fixo", "min": 45.00, "max": 59.00},
          {"ponto": 62, "desvio": 7.0, "tipo_desvio": "fixo", "min": 55.00, "max": 69.00},
          {"ponto": 72, "desvio": 7.0, "tipo_desvio": "fixo", "min": 65.00, "max": 79.00}
        ]
      }
    ]
  },
  "Termohigrômetro - Temperatura Ambiente": {
    "familia": "Termômetros e Termohigrômetros",
    "palavras_chave": ["termohigrometro", "temperatura ambiente", "ambiente", "umidade"],
    "parametros": [
      {
        "grandeza": "Temperatura Ambiente",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "ambiente", "temperatura ambiente"],
        "desvio_padrao": 1.5,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 20, "desvio": 1.5, "tipo_desvio": "fixo", "min": 18.50, "max": 21.50},
          {"ponto": 22, "desvio": 1.5, "tipo_desvio": "fixo", "min": 20.50, "max": 23.50},
          {"ponto": 24, "desvio": 1.5, "tipo_desvio": "fixo", "min": 22.50, "max": 25.50}
        ]
      },
      {
        "grandeza": "Umidade",
        "unidade": "%UR",
        "palavras_grandeza": ["umidade", "ur", "rh", "%"],
        "desvio_padrao": 7.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 50, "desvio": 7.0, "tipo_desvio": "fixo", "min": 43.00, "max": 57.00},
          {"ponto": 60, "desvio": 7.0, "tipo_desvio": "fixo", "min": 53.00, "max": 67.00},
          {"ponto": 70, "desvio": 7.0, "tipo_desvio": "fixo", "min": 63.00, "max": 77.00}
        ]
      }
    ]
  },
  "Termômetro infravermelho - Maletas (amostras e medicamentos)": {
    "familia": "Termômetros e Termohigrômetros",
    "palavras_chave": ["termometro infravermelho", "infravermelho", "maleta", "maletas", "amostras", "medicamentos"],
    "parametros": [
      {
        "grandeza": "Temperatura",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "infravermelho", "maleta", "maletas", "amostras", "medicamentos"],
        "desvio_padrao": 1.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 2, "desvio": 1.0, "tipo_desvio": "fixo", "min": 1.00, "max": 3.00},
          {"ponto": 5, "desvio": 1.0, "tipo_desvio": "fixo", "min": 4.00, "max": 6.00},
          {"ponto": 8, "desvio": 1.0, "tipo_desvio": "fixo", "min": 7.00, "max": 9.00},
          {"ponto": 15, "desvio": 1.0, "tipo_desvio": "fixo", "min": 14.00, "max": 16.00},
          {"ponto": 20, "desvio": 1.0, "tipo_desvio": "fixo", "min": 19.00, "max": 21.00}
        ]
      }
    ]
  },
  "Termômetro infravermelho - Paciente": {
    "familia": "Termômetros e Termohigrômetros",
    "palavras_chave": ["termometro infravermelho", "infravermelho", "paciente", "clinico"],
    "parametros": [
      {
        "grandeza": "Temperatura",
        "unidade": "°C",
        "palavras_grandeza": ["temperatura", "infravermelho", "paciente"],
        "desvio_padrao": 0.5,
        "tipo_desvio_padrao": "fixo",
        "pontos": [
          {"ponto": 36, "desvio": 0.5, "tipo_desvio": "fixo", "min": 35.50, "max": 36.50},
          {"ponto": 38, "desvio": 0.5, "tipo_desvio": "fixo", "min": 37.50, "max": 38.50},
          {"ponto": 40, "desvio": 0.5, "tipo_desvio": "fixo", "min": 39.50, "max": 40.50}
        ]
      }
    ]
  }
}