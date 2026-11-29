#!/usr/bin/env bash
# Investigação às cegas (etapa 2): um `claude -p` que só tem as ferramentas
# do MCP do lab recebe uma janela de tempo e devolve um relatório. Roda na
# estação, dentro da tailnet. Uso:
#
#   ./investigar.sh 2026-11-29T12:00:00Z 2026-11-29T12:15:00Z
#
# O token de quem chama o MCP vem da VM por SSH, na hora, e só vive no
# ambiente deste processo. A saída fica num diretório temporário (ou em
# $SAIDA): transcrição, chamadas de ferramenta e relatório.
set -euo pipefail

ISO='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'
if [[ $# -ne 2 || ! $1 =~ $ISO || ! $2 =~ $ISO ]]; then
  echo "uso: $0 <início> <fim>, em UTC, como 2026-11-29T12:00:00Z" >&2
  exit 2
fi

AQUI=$(cd "$(dirname "$0")" && pwd)
VM=${LAB_VM:-10.60.0.105}
SAIDA=${SAIDA:-$(mktemp -d)}
mkdir -p "$SAIDA"

LAB_MCP_TOKEN=$(ssh -o BatchMode=yes -J root@proxmox "lab@$VM" \
  sudo cat /srv/observabilidade/segredos/mcp-token)
export LAB_MCP_TOKEN

sed -e "s/{{INICIO}}/$1/" -e "s/{{FIM}}/$2/" "$AQUI/prompt.md" > "$SAIDA/prompt.txt"

# Diretório vazio como cwd: nenhum CLAUDE.md de projeto chega ao
# investigador. --tools "" tira as ferramentas internas (Bash, leitura de
# arquivo, web); --strict-mcp-config deixa só o MCP deste diretório.
cd "$SAIDA"
timeout 900 claude -p "$(cat prompt.txt)" \
  --mcp-config "$AQUI/mcp.json" --strict-mcp-config \
  --tools "" --allowedTools "mcp__grafana-lab" \
  --no-session-persistence \
  --output-format stream-json --verbose > transcricao.jsonl

python3 - <<'PY'
import json
chamadas, relatorio = [], ""
for linha in open("transcricao.jsonl"):
    evento = json.loads(linha)
    if evento.get("type") == "assistant":
        for bloco in evento["message"].get("content", []):
            if bloco.get("type") == "tool_use":
                chamadas.append(f'{bloco["name"]} {json.dumps(bloco["input"], ensure_ascii=False)}')
    elif evento.get("type") == "result":
        relatorio = evento.get("result", "")
        custo = evento.get("total_cost_usd")
        chamadas.append(f"# turnos={evento.get('num_turns')} custo_usd={custo} erro={evento.get('is_error')}")
open("chamadas.txt", "w").write("\n".join(chamadas) + "\n")
open("relatorio.md", "w").write(relatorio + "\n")
PY

echo "Relatório: $SAIDA/relatorio.md"
echo "Chamadas:  $SAIDA/chamadas.txt"
