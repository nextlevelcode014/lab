#!/usr/bin/env python3
"""Chama uma ferramenta do MCP do lab sem modelo no meio (etapa 2.2).

Serve para provar o que o MCP deixa ou não ver, de forma repetível: a
mesma consulta, pelo Prometheus ou pelo Loki direto e pelo MCP, comparadas.

    export LAB_MCP_TOKEN=$(ssh -J root@proxmox lab@10.60.0.105 sudo cat /srv/observabilidade/segredos/mcp-token)
    ./consultar.py --listar
    ./consultar.py query_prometheus '{"datasourceUid": "prometheus", "expr": "lab_injecao_latencia_seconds", "queryType": "instant", "startTime": "now"}'

Só a biblioteca padrão. Fala o transporte streamable-http do MCP: abre a
sessão (initialize), avisa que terminou (notifications/initialized) e faz
uma chamada. A resposta pode vir em JSON ou em SSE; as duas são lidas.
"""

import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("LAB_MCP_URL", "http://lab-observabilidade:8000/mcp")
VERSAO = "2025-06-18"


def postar(corpo, sessao=None):
    cabecalhos = {
        "Authorization": f"Bearer {os.environ['LAB_MCP_TOKEN']}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": VERSAO,
    }
    if sessao:
        cabecalhos["Mcp-Session-Id"] = sessao
    pedido = urllib.request.Request(URL, json.dumps(corpo).encode(), cabecalhos)
    with urllib.request.urlopen(pedido, timeout=60) as resposta:
        texto = resposta.read().decode()
        return resposta.headers.get("Mcp-Session-Id"), ler(texto)


def ler(texto):
    """Devolve a mensagem JSON-RPC com `id`, venha em JSON puro ou em SSE."""
    if not texto.strip():
        return None
    if texto.lstrip().startswith("{"):
        return json.loads(texto)
    for linha in texto.splitlines():
        if linha.startswith("data:"):
            mensagem = json.loads(linha[5:])
            if "id" in mensagem:
                return mensagem
    return None


def main():
    if "LAB_MCP_TOKEN" not in os.environ:
        raise SystemExit("defina LAB_MCP_TOKEN (veja o começo deste arquivo)")
    if len(sys.argv) == 2 and sys.argv[1] == "--listar":
        metodo, parametros = "tools/list", {}
    elif len(sys.argv) == 3:
        metodo = "tools/call"
        parametros = {"name": sys.argv[1], "arguments": json.loads(sys.argv[2])}
    else:
        raise SystemExit(__doc__)

    sessao, _ = postar({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": VERSAO,
            "capabilities": {},
            "clientInfo": {"name": "consultar-lab", "version": "1"},
        },
    })
    postar({"jsonrpc": "2.0", "method": "notifications/initialized"}, sessao)
    _, resposta = postar({"jsonrpc": "2.0", "id": 2, "method": metodo, "params": parametros}, sessao)

    if resposta is None or "error" in resposta:
        print(json.dumps(resposta, ensure_ascii=False, indent=2))
        raise SystemExit(1)
    resultado = resposta["result"]
    if metodo == "tools/list":
        for ferramenta in resultado["tools"]:
            print(ferramenta["name"])
        return
    for bloco in resultado.get("content", []):
        print(bloco.get("text", bloco))
    if resultado.get("isError"):
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as erro:
        raise SystemExit(f"HTTP {erro.code}: {erro.read().decode()[:500]}")
