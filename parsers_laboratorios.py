import re
from typing import Any, Dict, List
import pdfplumber

from motor_rq111 import (
    _avaliar_ponto,
    _obter_parametros_equipamento,
    _parametro_temperatura_padrao,
    _parametro_umidade_padrao,
    normalizar,
    numero_ptbr,
    validar_pontos_dinamico,
)

EMPRESAS_CALIBRACAO = [
    "Automático (Detectar Empresa)",
    "LRM",
    "Masertec",
    "Metroqualite",
    "Outra / Genérico",
]


def detectar_empresa_certificado(texto: str, nome_arquivo: str = "") -> str:
    """Identifica o laboratório emissor pelo cabeçalho/rodapé/CNPJ ou nome do arquivo."""
    alvo = normalizar(f"{nome_arquivo} {texto[:1800]} {texto[-1000:]}")

    if "masertec" in alvo:
        return "Masertec"
    if "metroqualite" in alvo:
        return "Metroqualite"
    if "lrm" in alvo or "laboratorio regional de metrologia" in alvo:
        return "LRM"
    return "Outra / Genérico"


def extrair_tabelas_pdf(arquivo_pdf) -> List[List[List[str]]]:
    """Extrai tabelas estruturadas de todas as páginas do PDF para parsers dedicados."""
    arquivo_pdf.seek(0)
    tabelas = []
    with pdfplumber.open(arquivo_pdf) as pdf:
        for pagina in pdf.pages:
            tabs_pag = pagina.extract_tables() or []
            tabelas.extend(tabs_pag)
    arquivo_pdf.seek(0)
    return tabelas


def _parser_lrm(texto_pdf: str, tabelas: list, equipamento: str, regras: dict) -> List[Dict[str, Any]]:
    """Parser especializado para layout LRM (usa o motor dinâmico calibrado para LRM)."""
    return validar_pontos_dinamico(texto_pdf, equipamento, regras)


def _parser_masertec(texto_pdf: str, tabelas: list, equipamento: str, regras: dict) -> List[Dict[str, Any]]:
    """
    Parser especializado para certificados Masertec.
    Primeiro tenta extrair via tabelas estruturadas; se necessário, complementa com o motor dinâmico.
    """
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return []

    pontos_extraidos = []
    eh_termo = any(
        "temperatura" in normalizar(p.get("grandeza", "")) or "umidade" in normalizar(p.get("grandeza", ""))
        for p in parametros
    )

    if eh_termo and tabelas:
        contexto_grandeza = "temperatura"
        for tab in tabelas:
            for linha_celulas in tab:
                celulas = [str(c or "").replace("\n", " ").strip() for c in linha_celulas if str(c or "").strip()]
                if not celulas:
                    continue
                linha_str = " ".join(celulas)
                linha_norm = normalizar(linha_str)

                if "umidade" in linha_norm or "%ur" in linha_norm or "%rh" in linha_norm:
                    contexto_grandeza = "umidade"
                elif "temperatura" in linha_norm or "°c" in linha_norm:
                    contexto_grandeza = "temperatura"

                if any(
                    cab in linha_norm
                    for cab in ["valor indicado", "valor convencional", "incerteza", "tendencia", "erro", "padrao"]
                ):
                    continue

                nums = [numero_ptbr(x) for x in re.findall(r"[−\-]?\d+(?:[,\.]\d+)?", linha_norm)]
                nums = [n for n in nums if n is not None]

                if len(nums) >= 4:
                    val1, val2, erro_val, inc_val = nums[0], nums[1], nums[2], nums[3]
                    if "%ur" in linha_norm or "%rh" in linha_norm or contexto_grandeza == "umidade":
                        param = _parametro_umidade_padrao(parametros)
                    else:
                        param = _parametro_temperatura_padrao(parametros)

                    item = _avaliar_ponto(param, val1, val2, erro_val, inc_val)
                    if item and item not in pontos_extraidos:
                        pontos_extraidos.append(item)

    if not pontos_extraidos:
        pontos_extraidos = validar_pontos_dinamico(texto_pdf, equipamento, regras)

    return pontos_extraidos


def _parser_metroqualite(texto_pdf: str, tabelas: list, equipamento: str, regras: dict) -> List[Dict[str, Any]]:
    """
    Parser especializado para certificados Metroqualite.
    Trata tabelas de medição e fallback pelo motor dinâmico.
    """
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return []

    pontos_extraidos = []
    eh_termo = any(
        "temperatura" in normalizar(p.get("grandeza", "")) or "umidade" in normalizar(p.get("grandeza", ""))
        for p in parametros
    )

    if eh_termo and tabelas:
        contexto_grandeza = "temperatura"
        for tab in tabelas:
            for linha_celulas in tab:
                celulas = [str(c or "").replace("\n", " ").strip() for c in linha_celulas if str(c or "").strip()]
                if not celulas:
                    continue
                linha_str = " ".join(celulas)
                linha_norm = normalizar(linha_str)

                if "umidade" in linha_norm or "%ur" in linha_norm or "%rh" in linha_norm:
                    contexto_grandeza = "umidade"
                elif "temperatura" in linha_norm or "°c" in linha_norm:
                    contexto_grandeza = "temperatura"

                if any(
                    cab in linha_norm
                    for cab in ["valor nominal", "valor medido", "incerteza", "tendencia", "erro", "fator k"]
                ):
                    continue

                nums = [numero_ptbr(x) for x in re.findall(r"[−\-]?\d+(?:[,\.]\d+)?", linha_norm)]
                nums = [n for n in nums if n is not None]

                if len(nums) >= 4:
                    val1, val2, erro_val, inc_val = nums[0], nums[1], nums[2], nums[3]
                    if "%ur" in linha_norm or "%rh" in linha_norm or contexto_grandeza == "umidade":
                        param = _parametro_umidade_padrao(parametros)
                    else:
                        param = _parametro_temperatura_padrao(parametros)

                    item = _avaliar_ponto(param, val1, val2, erro_val, inc_val)
                    if item and item not in pontos_extraidos:
                        pontos_extraidos.append(item)

    if not pontos_extraidos:
        pontos_extraidos = validar_pontos_dinamico(texto_pdf, equipamento, regras)

    return pontos_extraidos


def _parser_generico(texto_pdf: str, tabelas: list, equipamento: str, regras: dict) -> List[Dict[str, Any]]:
    """Fallback padrão para demais laboratórios."""
    return validar_pontos_dinamico(texto_pdf, equipamento, regras)


def validar_pontos_por_empresa(
    pdf_file,
    texto_pdf: str,
    equipamento: str,
    regras: dict,
    empresa_selecionada: str = "Automático (Detectar Empresa)",
) -> tuple[str, List[Dict[str, Any]]]:
    """
    Identifica a empresa emissora e roteia o PDF para o parser correspondente.
    Retorna (nome_empresa_aplicada, lista_de_pontos_validados).
    """
    if empresa_selecionada == "Automático (Detectar Empresa)":
        empresa_final = detectar_empresa_certificado(texto_pdf, getattr(pdf_file, "name", ""))
    else:
        empresa_final = empresa_selecionada

    tabelas = extrair_tabelas_pdf(pdf_file) if empresa_final in {"Masertec", "Metroqualite"} else []

    roteador = {
        "LRM": _parser_lrm,
        "Masertec": _parser_masertec,
        "Metroqualite": _parser_metroqualite,
    }
    func_parser = roteador.get(empresa_final, _parser_generico)
    pontos = func_parser(texto_pdf, tabelas, equipamento, regras)
    return empresa_final, pontos