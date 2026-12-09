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
    elif re.match(r"^[+\-]?\d{1,3}(?:\.\d{3})+$", s):
        s = s.replace(".", "")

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
        r"(?:dados\s+do\s+instrumento|instrumento\s+calibrado)(.*?)(?:3\s*\.?\s*condi|condicoes\s+ambientais|4\s*\.?\s*procedimento|procedimento\s+de\s+calibracao|5\s*\.?\s*padrao|rastreabilidade)",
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


def _identificar_micropipeta(alvo_principal, texto_norm, regras):
    m_faixa = re.search(
        r"faixa\s+nominal\s*[:\-]?\s*([\d,\.]+)\s*(?:a|ate|-|to)\s*([\d,\.]+)\s*(ul|ml)?",
        alvo_principal,
    )
    f_min = numero_ptbr(m_faixa.group(1)) if m_faixa else None
    f_max = numero_ptbr(m_faixa.group(2)) if m_faixa else None
    f_unid = (m_faixa.group(3) or "ul").lower() if m_faixa else "ul"
    if f_max is not None and f_unid == "ml":
        f_max_ul = f_max * 1000.0
    else:
        f_max_ul = f_max

    if _contem_termo(alvo_principal, "multipette") and "Micropipeta - Eppendorf Multipette M4 (1uL - 10mL)" in regras:
        return "Micropipeta - Eppendorf Multipette M4 (1uL - 10mL)"

    if _contem_termo(alvo_principal, "sartorius") or _contem_termo(alvo_principal, "abo b") or _contem_termo(alvo_principal, "abo-b"):
        if "Micropipeta - Sartorius ABO-B (10uL - 360uL)" in regras:
            return "Micropipeta - Sartorius ABO-B (10uL - 360uL)"

    if _contem_termo(alvo_principal, "kasvi"):
        if (_contem_termo(alvo_principal, "premium black") or _contem_termo(alvo_principal, "08 canais") or _contem_termo(alvo_principal, "8 canais")) and "Micropipeta - Kasvi Premium Black 08 canais (0,5uL - 10uL)" in regras:
            return "Micropipeta - Kasvi Premium Black 08 canais (0,5uL - 10uL)"
        if f_max_ul is not None and f_max_ul <= 250 and "Micropipeta - Kasvi Basic 12 canais (20uL - 200uL)" in regras:
            return "Micropipeta - Kasvi Basic 12 canais (20uL - 200uL)"
        if "Micropipeta - Kasvi Basic (100uL - 1000uL)" in regras:
            return "Micropipeta - Kasvi Basic (100uL - 1000uL)"

    if _contem_termo(alvo_principal, "reference") and "Micropipeta - Eppendorf Reference 1 e 2 (100uL - 1000uL)" in regras:
        return "Micropipeta - Eppendorf Reference 1 e 2 (100uL - 1000uL)"

    if _contem_termo(alvo_principal, "fixa"):
        if f_unid == "ml" and "Micropipeta - Eppendorf Research Plus Fixa (0,5uL - 5mL)" in regras:
            return "Micropipeta - Eppendorf Research Plus Fixa (0,5uL - 5mL)"
        if "Micropipeta - Eppendorf Research Plus Fixa 1000uL" in regras:
            return "Micropipeta - Eppendorf Research Plus Fixa 1000uL"

    if f_min is not None and f_max_ul is not None:
        if f_min <= 1.0 and f_max_ul <= 10.5 and "Micropipeta - Eppendorf Research Plus (0,5uL - 10uL)" in regras:
            return "Micropipeta - Eppendorf Research Plus (0,5uL - 10uL)"
        if f_min >= 1.5 and f_max_ul <= 25.0 and "Micropipeta - Eppendorf Research Plus (2uL - 20uL)" in regras:
            return "Micropipeta - Eppendorf Research Plus (2uL - 20uL)"
        if f_min >= 5.0 and f_max_ul <= 105.0 and "Micropipeta - Eppendorf Research Plus (10uL - 100uL)" in regras:
            return "Micropipeta - Eppendorf Research Plus (10uL - 100uL)"
        if f_min >= 15.0 and f_max_ul <= 250.0 and "Micropipeta - Eppendorf Research Plus (20uL - 200uL)" in regras:
            return "Micropipeta - Eppendorf Research Plus (20uL - 200uL)"
        if f_min >= 50.0 and f_max_ul <= 1050.0 and "Micropipeta - Eppendorf Research Plus (100uL - 1000uL)" in regras:
            return "Micropipeta - Eppendorf Research Plus (100uL - 1000uL)"
        if f_unid == "ml" and "Micropipeta - Eppendorf Research Plus Fixa (0,5uL - 5mL)" in regras:
            return "Micropipeta - Eppendorf Research Plus Fixa (0,5uL - 5mL)"

    if "Micropipeta - Eppendorf Research Plus (0,5uL - 10uL)" in regras:
        return "Micropipeta - Eppendorf Research Plus (0,5uL - 10uL)"
    return None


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


def _identificar_termohigrometro(alvo_principal, texto_resultados, regras):
    if _contem_termo(alvo_principal, "infravermelho"):
        if (
            re.search(r"(?<![\d,\.])(?:36|38|40)(?:[,\.]0+)?\b", texto_resultados)
            and not re.search(r"(?<![\d,\.])(?:2|5|8|15|20)(?:[,\.]0+)?\b", texto_resultados)
            and "Termômetro infravermelho - Paciente" in regras
        ):
            return "Termômetro infravermelho - Paciente"
        if "Termômetro infravermelho - Maletas (amostras e medicamentos)" in regras:
            return "Termômetro infravermelho - Maletas (amostras e medicamentos)"

    if _contem_termo(alvo_principal, "freezer") or re.search(r"(?:°c|oc)\s*-\s*(?:5|10|20)(?:[,\.]\d+)?\b", texto_resultados):
        if "Termômetro ou Termohigrômetro - Freezer" in regras:
            return "Termômetro ou Termohigrômetro - Freezer"

    if _contem_termo(alvo_principal, "geladeira") or _contem_termo(alvo_principal, "frigobar"):
        if "Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar" in regras:
            return "Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar"

    if (
        _contem_termo(alvo_principal, "termohigrometro")
        or _contem_termo(alvo_principal, "ambiente")
        or _contem_termo(alvo_principal, "higrometro")
        or "sensor interno" in texto_resultados
        or "%ur" in texto_resultados
        or "umidade" in texto_resultados
    ):
        for nome_regra in [
            "Termômetro ou Termohigrômetro - Temperatura Ambiente",
            "Termohigrômetro - Temperatura Ambiente",
            "Termohigrômetro",
        ]:
            if nome_regra in regras:
                return nome_regra

    if "Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar" in regras:
        return "Termômetro ou Termohigrômetro - Geladeira e/ou Frigobar"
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

    # 0A. Micropipetas
    if (
        _contem_termo(alvo_principal, "pipeta")
        or _contem_termo(alvo_principal, "micropipeta")
        or _contem_termo(alvo_principal, "multipette")
        or _contem_termo(alvo_principal, "ponteira utilizada")
        or _contem_termo(texto_norm, "ponteira utilizada")
    ):
        pipeta_eq = _identificar_micropipeta(alvo_principal, texto_norm, regras)
        if pipeta_eq:
            return pipeta_eq

    # 0B. Bombas de Infusão e de Seringa (Fresenius / Lifemed)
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

    # 2. Termômetros e Termohigrômetros (TH)
    if (
        _contem_termo(alvo_principal, "termometro")
        or _contem_termo(alvo_principal, "termohigrometro")
        or _contem_termo(alvo_principal, "higrometro")
        or _contem_termo(alvo_principal, "th")
    ):
        th_eq = _identificar_termohigrometro(alvo_principal, texto_resultados, regras)
        if th_eq:
            return th_eq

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


def _parametro_temperatura_padrao(parametros):
    for param in parametros:
        if "temperatura" in normalizar(param.get("grandeza", "")):
            return param
    return {
        "grandeza": "Temperatura",
        "unidade": "°C",
        "desvio_padrao": 2.0,
        "tipo_desvio_padrao": "fixo",
        "pontos": [],
    }


def _selecionar_parametro(parametros, linha_norm, contexto_norm, contexto_pressao):
    if re.search(r"(?:^|\s)(?:%ur|%rh|ur|rh)\s+[−\-\d,\.]", linha_norm):
        return _parametro_umidade_padrao(parametros)

    if re.search(r"(?:^|\s)(?:°c|oc)\s+[−\-\d,\.]", linha_norm):
        return _parametro_temperatura_padrao(parametros)

    if len(parametros) == 1:
        return parametros[0]

    mapa_unidades_inicio = [
        (r"^j\s+[\d,\.\-−]", "energia"),
        (r"^%spo2\s+[\d,\.\-−]", "oximetria"),
        (r"^bpm\s+[\d,\.\-−]", "frequencia cardiaca"),
        (r"^(?:brpm|rpm)\s+[\d,\.\-−]", "respiracao"),
        (r"^(?:°c|oc|c)\s+[\d,\.\-−]", "temperatura"),
    ]
    for padrao_unid, alvo_grandeza in mapa_unidades_inicio:
        if re.match(padrao_unid, linha_norm):
            for param in parametros:
                if alvo_grandeza in normalizar(param.get("grandeza", "")):
                    return param

    if re.match(r"^%\s+[\d,\.\-−]", linha_norm):
        for param in parametros:
            g_norm = normalizar(param.get("grandeza", ""))
            if "umidade" in g_norm:
                return param
        for param in parametros:
            g_norm = normalizar(param.get("grandeza", ""))
            if "oximetria" in g_norm:
                return param

    if re.match(r"^mmhg\s+[\d,\.\-−]", linha_norm):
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

    for param in parametros:
        chaves = [normalizar(k) for k in param.get("palavras_grandeza", [])]
        if _linha_bate_chave(linha_norm, chaves):
            return param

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


def validar_pontos_dinamico(texto_pdf, equipamento, regras):
    parametros = _obter_parametros_equipamento(equipamento, regras)
    if not parametros:
        return []

    texto_total_norm = normalizar(texto_pdf)

    if "incerteza (u95)" in texto_pdf.lower() or "medicoes e resultados" in texto_total_norm:
        pontos_fres = _extrair_pontos_fresenius(texto_pdf, parametros)
        if pontos_fres:
            return pontos_fres

    eh_micropipeta = any("volume" in normalizar(p.get("grandeza", "")) for p in parametros) and (
        "micropipeta" in normalizar(equipamento) or "ponteira utilizada" in texto_total_norm
    )
    eh_bomba_fluxo = any("fluxo" in normalizar(p.get("grandeza", "")) for p in parametros)
    eh_termohigrometro = any(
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
    capturando_tabela = False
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
            "fim dos resultados",
            "observações",
            "observacoes",
            "legendas para interpretação",
            "legendas para interpretacao",
        ]):
            capturando_tabela = False
            sensor_atual = ""
            continue

        if (
            "resultados da calibração" in l_low
            or "resultados da calibracao" in l_low
            or l_low == "resultados"
            or "ponteira utilizada" in l_low
            or ("valor indicado" in l_low and ("padrão" in l_low or "padrao" in l_low or "instrumento" in l_low))
            or ("incerteza" in l_low and "erro" in l_low)
        ):
            capturando_tabela = True
            continue

        if not capturando_tabela and not eh_termohigrometro:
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
            "ponteira utilizada",
            "vm",
            "vr",
            "im",
            "veff",
        ]):
            continue

        linha_dados = linha_norm
        if eh_micropipeta:
            linha_dados = re.sub(r"^\s*\d+(?:[,\.]\d+)?\s*(?:ul|ml)\b", " ", linha_dados)
            linha_dados = re.sub(r"\s+>\s*\d+", " ", linha_dados)

        linha_sem_siglas = re.sub(r"\b(spo2|etco2|co2|m2|d3|dfm100|ul|ml)\b", " ", linha_dados)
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
        if not param and eh_termohigrometro:
            if "umidade" in contexto_grandeza or "%ur" in linha_norm or "ur" in linha_norm:
                param = _parametro_umidade_padrao(parametros)
            elif "temperatura" in contexto_grandeza or "°c" in linha_norm or "oc" in linha_norm:
                param = _parametro_temperatura_padrao(parametros)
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

        item = _avaliar_ponto(param, ponto_nominal, ponto_lido, erro