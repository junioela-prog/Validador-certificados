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

EMPRESAS_CALIBRACAO: Dict[str, Dict[str, Any]] = {
    "LRM": {
        "nome": "LRM Metrologia / Calibração",
        "palavras_chave": ["lrm", "rastreabilidade lrm", "certificado lrm"],
    },
    "FRESENIUS": {
        "nome": "Fresenius Kabi",
        "palavras_chave": ["fresenius", "fresenius kabi", "agilia", "injectomat", "volumat"],
    },
    "PCSULMEDUPCA": {
        "nome": "PC Sul Med UPCA",
        "palavras_chave": ["pcsulmdupc", "pcsulmedupca", "pc sul", "upca"],
    },
}


def detectar_empresa_certificado(texto: str, nome_arquivo: str = "") -> str:
    alvo = normalizar(f"{nome_arquivo} {texto[:2500]}")
    for codigo, cfg in EMPRESAS_CALIBRACAO.items():
        for kw in cfg.get("palavras_chave", []):
            kw_norm = normalizar(kw)
            if kw_norm and re.search(rf"(?<![a-z0-9]){re.escape(kw_norm)}(?![a-z0-9])", alvo):
                return codigo
    return "PADRAO"


def _extrair_linhas_pdfplumber(arquivo: Any) -> List[str]:
    if not arquivo or not hasattr(arquivo, "seek"):
        return []
    try:
        arquivo.seek(0)
        linhas = []
        with pdfplumber.open(arquivo) as pdf:
            for pagina in pdf.pages:
                txt = pagina.extract_text() or ""
                linhas.extend(txt.splitlines())
        return linhas
    except Exception:
        return []


def _validar_fresenius(texto_pdf: str, equipamento: str, regras: Dict[str, Any]) -> List[Dict[str, Any]]:
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return validar_pontos_dinamico(texto_pdf, equipamento, regras)

    param = parametros[0]
    medicoes_t1: Dict[float, tuple] = {}
    incertezas_u95: Dict[float, float] = {}

    padrao_linha = re.compile(
        r"^\s*(\d+(?:[,\.]\d+)?)\s*ml/h\s+(.+)$",
        flags=re.IGNORECASE,
    )

    for linha in texto_pdf.splitlines():
        m = padrao_linha.match(linha.strip())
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

    itens: List[Dict[str, Any]] = []
    for chave_nom, (nominal, media_lida, erro_pm) in medicoes_t1.items():
        u95 = incertezas_u95.get(chave_nom, 0.0)
        item = _avaliar_ponto(param, nominal, media_lida, erro_pm, u95)
        if item and item not in itens:
            itens.append(item)

    return itens or validar_pontos_dinamico(texto_pdf, equipamento, regras)


def _validar_lrm(texto_pdf: str, equipamento: str, regras: Dict[str, Any]) -> List[Dict[str, Any]]:
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return validar_pontos_dinamico(texto_pdf, equipamento, regras)

    texto_norm = normalizar(texto_pdf)
    itens: List[Dict[str, Any]] = []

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

        param = (
            _parametro_umidade_padrao(parametros)
            if ("ur" in unid_raw or "rh" in unid_raw)
            else _parametro_temperatura_padrao(parametros)
        )
        item = _avaliar_ponto(param, val1, val2, erro_val, inc_val)
        if item and item not in itens:
            itens.append(item)

    return itens or validar_pontos_dinamico(texto_pdf, equipamento, regras)


def _validar_pcsulmedupca(texto_pdf: str, equipamento: str, regras: Dict[str, Any]) -> List[Dict[str, Any]]:
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return validar_pontos_dinamico(texto_pdf, equipamento, regras)

    itens: List[Dict[str, Any]] = []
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

        if re.search(r"\b20[2-3]\d\b", linha):
            continue

        nums = [
            numero_ptbr(x)
            for x in re.findall(r"[−\-]?\d+(?:[,\.]\d+)?", linha_norm)
        ]
        nums = [n for n in nums if n is not None]

        if len(nums) >= 4:
            val1, val2, erro_val, inc_val = nums[0], nums[1], nums[2], nums[3]
            param = (
                _parametro_umidade_padrao(parametros)
                if ("%ur" in linha_norm or "%rh" in linha_norm or "umidade" in linha_norm or contexto_atual == "umidade")
                else _parametro_temperatura_padrao(parametros)
            )
            item = _avaliar_ponto(param, val1, val2, erro_val, inc_val, sensor_atual=sensor_atual)
            if item and item not in itens:
                itens.append(item)

    return itens or validar_pontos_dinamico(texto_pdf, equipamento, regras)


def validar_pontos_por_laboratorio(
    texto_pdf: str,
    equipamento: str,
    regras: Dict[str, Any],
    nome_arquivo: str = "",
    arquivo_pdf: Any = None,
) -> List[Dict[str, Any]]:
    _extrair_linhas_pdfplumber(arquivo_pdf)
    empresa = detectar_empresa_certificado(texto_pdf, nome_arquivo)

    if empresa == "FRESENIUS":
        return _validar_fresenius(texto_pdf, equipamento, regras)
    if empresa == "LRM":
        return _validar_lrm(texto_pdf, equipamento, regras)
    if empresa == "PCSULMEDUPCA":
        return _validar_pcsulmedupca(texto_pdf, equipamento, regras)

    return validar_pontos_dinamico(texto_pdf, equipamento, regras)