import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import requests

GENESIS_API_BASE = "https://api.genesis-s.com:7826/HUPAPI"
DEFAULT_GENESIS_TOKEN = (
    "WlBrg01R/Br1IN247xAnMizDz5Ioo0RFSId3e7o4mdz/7xVb4EodljSup67lQTYRL4PGM1RcKYHly8bjtL3ox7FMpKSAOQRJKJh3P5umQmI="
)
CACHE_FILE = "cache_os_genesis.json"
CACHE_TTL_SECONDS = 300
MAX_PAGINAS_VARREDURA = 10
PAUSA_ENTRE_REQUISICOES_SEG = 0.6


def _normalizar_base_url(base_url: Optional[str]) -> str:
    url = (base_url or GENESIS_API_BASE).strip().rstrip("/")
    return url if url else GENESIS_API_BASE


def _montar_headers(token: Optional[str]) -> Dict[str, str]:
    tok = (token or DEFAULT_GENESIS_TOKEN).strip()
    headers: Dict[str, str] = {
        "Accept": "application/json",
    }
    if tok:
        headers["token"] = tok
    return headers


def janela_corte_genesis(
    dias: int = 30,
    dt_alteracao: Optional[int] = None,
) -> int:
    if dt_alteracao is not None:
        return int(dt_alteracao)
    segundos = max(1, int(dias)) * 86400
    return int((time.time() - segundos) * 1000)


def _carregar_cache(caminho: str = CACHE_FILE) -> Optional[Dict[str, Any]]:
    if not os.path.exists(caminho):
        return None
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        timestamp = float(data.get("timestamp", 0))
        if (time.time() - timestamp) <= CACHE_TTL_SECONDS:
            return data
    except Exception:
        return None
    return None


def _salvar_cache(payload: Dict[str, Any], caminho: str = CACHE_FILE) -> None:
    try:
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _extrair_lista_os(dados: Any) -> Tuple[List[Dict[str, Any]], Optional[bool], Optional[int]]:
    if isinstance(dados, list):
        itens = [item for item in dados if isinstance(item, dict)]
        return itens, None, None
    if isinstance(dados, dict):
        eh_ultima = dados.get("last") if isinstance(dados.get("last"), bool) else None
        total_paginas = dados.get("totalPages") if isinstance(dados.get("totalPages"), int) else None
        for chave in ("content", "data", "itens", "items", "oss", "ordensServico"):
            valor = dados.get(chave)
            if isinstance(valor, list):
                return [item for item in valor if isinstance(item, dict)], eh_ultima, total_paginas
        if "id" in dados or "sequencial" in dados or "motivoOs" in dados:
            return [dados], True, 1
    return [], True, 0


def _coletar_valores_texto(obj: Any, destino: List[str], profundidade: int = 0) -> None:
    if obj is None or profundidade > 3:
        return
    if isinstance(obj, (str, int, float, bool)):
        texto = str(obj).strip()
        if texto:
            destino.append(texto)
        return
    if isinstance(obj, dict):
        for chave, valor in obj.items():
            chave_lower = str(chave).lower()
            if chave_lower in ("imgassinatura", "assinaturatecnico", "foto_base64"):
                continue
            _coletar_valores_texto(valor, destino, profundidade + 1)
        return
    if isinstance(obj, (list, tuple)):
        for elem in obj[:20]:
            _coletar_valores_texto(elem, destino, profundidade + 1)


def _item_corresponde_palavra_chave(item: Dict[str, Any], palavra_chave: Optional[str]) -> bool:
    if not palavra_chave or not palavra_chave.strip():
        return True
    termo = palavra_chave.strip().lower()
    partes: List[str] = []
    _coletar_valores_texto(item, partes, 0)
    texto_unificado = " ".join(partes).lower()
    return termo in texto_unificado


def _requisitar_endpoint(
    base_url: str,
    endpoint: str,
    headers: Dict[str, str],
    params: Dict[str, Any],
    timeout: int = 30,
) -> Tuple[int, Any, str]:
    rota = endpoint if endpoint.startswith("/") else f"/{endpoint}"
    url = f"{base_url}{rota}"
    resp = requests.get(url, headers=headers, params=params, timeout=timeout)
    texto = resp.text or ""
    if resp.status_code >= 400:
        raise requests.HTTPError(
            f"{resp.status_code} {resp.reason} em {url}: {texto[:400]}",
            response=resp,
        )
    try:
        corpo = resp.json()
    except ValueError:
        corpo = texto
    return resp.status_code, corpo, url


def buscar_os_por_id(
    os_id: Any,
    token: Optional[str] = None,
    base_url: Optional[str] = None,
    endpoint: str = "/api/v1/oss",
    timeout: int = 30,
) -> Dict[str, Any]:
    os_limpo = re.sub(r"\D+", "", str(os_id or ""))
    if not os_limpo:
        raise ValueError("Informe um número/ID de OS válido (apenas dígitos).")

    base = _normalizar_base_url(base_url)
    headers = _montar_headers(token)
    rota_base = endpoint.rstrip("/")
    if rota_base.endswith("/page"):
        rota_base = rota_base[: -len("/page")]

    rotas_id = (
        [f"{rota_base}/{os_limpo}"]
        if rota_base.endswith("/oss")
        else [f"{rota_base}/{os_limpo}", f"/api/v1/oss/{os_limpo}"]
    )

    ultimo_erro: Optional[Exception] = None
    for rota_id in rotas_id:
        try:
            _, corpo, _ = _requisitar_endpoint(base, rota_id, headers, params={}, timeout=timeout)
            if isinstance(corpo, dict):
                return corpo
            return {"dados": corpo}
        except Exception as exc:
            ultimo_erro = exc

    assert ultimo_erro is not None
    raise ultimo_erro


def buscar_os_em_aberto(
    token: Optional[str] = None,
    endpoint: str = "/api/v1/oss/page",
    page: int = 0,
    dt_alteracao: Optional[int] = None,
    palavra_chave: Optional[str] = "Calibração",
    forcar_atualizar: bool = False,
    base_url: Optional[str] = None,
    size: int = 50,
    timeout: int = 30,
    max_paginas: int = MAX_PAGINAS_VARREDURA,
) -> List[Dict[str, Any]]:
    corte = janela_corte_genesis(dt_alteracao=dt_alteracao)
    termo = (palavra_chave or "").strip()
    cache_key = f"varredura|{endpoint}|{corte}|{termo}|{size}|{max_paginas}"

    if not forcar_atualizar:
        cached = _carregar_cache()
        if cached and cached.get("cache_key") == cache_key:
            itens_cache = cached.get("itens")
            if isinstance(itens_cache, list):
                return itens_cache

    base = _normalizar_base_url(base_url)
    headers = _montar_headers(token)

    if termo.isdigit():
        os_detalhe = buscar_os_por_id(
            os_id=int(termo),
            token=token,
            base_url=base,
            endpoint=endpoint,
            timeout=timeout,
        )
        itens = [os_detalhe] if isinstance(os_detalhe, dict) else []
        _salvar_cache({"timestamp": time.time(), "cache_key": cache_key, "itens": itens})
        return itens

    rota_limpa = endpoint.strip()
    if not rota_limpa or rota_limpa.rstrip("/").endswith("/oss"):
        rota_alvo = "/api/v1/oss/page"
    else:
        rota_alvo = rota_limpa if rota_limpa.startswith("/") else f"/{rota_limpa}"

    rotas_tentativa = [rota_alvo]
    for padrao in ("/api/v1/oss/page", "/api/v2/oss/page"):
        if padrao not in [r.rstrip("/") for r in rotas_tentativa]:
            rotas_tentativa.append(padrao)

    acumulados: List[Dict[str, Any]] = []
    ids_vistos = set()
    ultimo_erro: Optional[Exception] = None
    limite_pags = max(1, min(25, int(max_paginas)))
    tamanho_pag = max(1, min(50, int(size)))

    for rota in rotas_tentativa:
        acumulados = []
        ids_vistos = set()
        ultimo_erro = None
        sucesso_rota = False

        for pag_atual in range(max(0, int(page)), max(0, int(page)) + limite_pags):
            if pag_atual > max(0, int(page)):
                time.sleep(PAUSA_ENTRE_REQUISICOES_SEG)

            params: Dict[str, Any] = {
                "page": pag_atual,
                "size": tamanho_pag,
                "dtAlteracao": corte,
            }
            try:
                _, corpo_resposta, _ = _requisitar_endpoint(
                    base_url=base,
                    endpoint=rota,
                    headers=headers,
                    params=params,
                    timeout=timeout,
                )
                sucesso_rota = True
            except Exception as exc:
                ultimo_erro = exc
                if acumulados:
                    sucesso_rota = True
                break

            itens_pag, eh_ultima, total_pags = _extrair_lista_os(corpo_resposta)
            if not itens_pag:
                break

            for item in itens_pag:
                ident = item.get("id") or item.get("sequencial")
                chave_dedup = ident if ident is not None else json.dumps(item, sort_keys=True, default=str)
                if chave_dedup in ids_vistos:
                    continue
                ids_vistos.add(chave_dedup)
                if _item_corresponde_palavra_chave(item, termo):
                    acumulados.append(item)

            if eh_ultima is True:
                break
            if isinstance(total_pags, int) and (pag_atual + 1) >= total_pags:
                break
            if len(itens_pag) < tamanho_pag:
                break

        if sucesso_rota:
            break

    if not acumulados and ultimo_erro is not None:
        raise ultimo_erro

    _salvar_cache(
        {
            "timestamp": time.time(),
            "cache_key": cache_key,
            "itens": acumulados,
        }
    )
    return acumulados


def buscar_oss_calibracao(
    token: Optional[str] = None,
    endpoint: str = "/api/v1/oss/page",
    page: int = 0,
    dt_alteracao: Optional[int] = None,
    palavra_chave: Optional[str] = "Calibração",
    forcar_atualizar: bool = False,
    base_url: Optional[str] = None,
    size: int = 50,
    timeout: int = 30,
) -> List[Dict[str, Any]]:
    return buscar_os_em_aberto(
        token=token,
        endpoint=endpoint,
        page=page,
        dt_alteracao=dt_alteracao,
        palavra_chave=palavra_chave,
        forcar_atualizar=forcar_atualizar,
        base_url=base_url,
        size=size,
        timeout=timeout,
    )