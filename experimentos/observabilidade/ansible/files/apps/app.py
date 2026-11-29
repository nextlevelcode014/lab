"""Apps de teste do ensaio de observabilidade: uma imagem, quatro papéis.

PAPEL=frontend  GET / chama o backend e devolve a resposta dele.
PAPEL=backend   GET / responde; /falha injeta latência e erro em memória.
PAPEL=gerador   manda requisições ao frontend a uma taxa fixa.
PAPEL=receptor  POST /alerta recebe o webhook do Grafana e registra cada
                alerta no log, disparado ou resolvido.

frontend e backend expõem /metrics no formato do Prometheus e escrevem um
log JSON por requisição no stdout, que o Docker manda ao journal e o Alloy
leva ao Loki. Cada requisição tem um ID (`requisicao`): o frontend cria e
repassa ao backend no cabeçalho X-Request-Id, e os dois o põem no log.
Nada fica em disco: reiniciar o container zera a falha injetada.
"""

import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

PAPEL = os.environ.get("PAPEL", "")
SERVICO = os.environ.get("SERVICO", PAPEL)
PORTA = int(os.environ.get("PORTA", "8080"))
BACKEND_URL = os.environ.get("BACKEND_URL", "http://backend:8080/")
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://frontend:8080/")
TAXA_RPS = float(os.environ.get("TAXA_RPS", "5"))

# O rótulo `servico` não entra aqui: quem o põe é o Prometheus, pelo alvo
# (prometheus.yml). A rota passa por uma lista fechada para um caminho
# qualquer não virar série nova (cardinalidade).
ROTAS = {"/", "/falha", "/alerta"}

REQUISICOES = Counter(
    "http_requests_total",
    "Requisições HTTP atendidas, por rota, método e status.",
    ["rota", "metodo", "status"],
)
DURACAO = Histogram(
    "http_request_duration_seconds",
    "Tempo para atender uma requisição HTTP, do lado do servidor.",
    ["rota", "metodo"],
)
CHAMADA = Histogram(
    "http_client_duration_seconds",
    "Tempo de uma chamada HTTP feita a outro serviço, do lado de quem chama.",
    ["destino", "resultado"],
)
# A falha injetada também vira métrica: o painel mostra o que foi pedido
# ao lado do que se observou, e a diferença é parte do aprendizado. Só o
# backend as registra (main), para o frontend não exibir um zero que não
# quer dizer nada.
INJECAO_LATENCIA = None
INJECAO_ERRO = None
ALERTAS = Counter(
    "lab_alertas_recebidos_total",
    "Alertas recebidos do Grafana pelo receptor, por regra e estado.",
    ["alertname", "status"],
)
# O corpo do webhook é pequeno; acima disto, recusa em vez de ler.
CORPO_MAXIMO = 1024 * 1024
# O frontend é a porta de entrada: registra, como um log de acesso, o que
# quem chama controla (User-Agent e query string). É por aí que um texto de
# fora chega ao log, e do log ao agente (etapa 2.2). Cortado, para uma linha
# não virar um arquivo.
CAMPO_EXTERNO_MAXIMO = 200

falha = {"latencia_ms": 0, "erro": 0.0}
falha_trava = threading.Lock()

# Um thread por requisição (ThreadingHTTPServer): o ID da requisição em
# atendimento fica no thread, e todo log dela o leva sem passar de mão em mão.
contexto = threading.local()
# Só aceita do cabeçalho um ID com cara de ID: o valor vai para o log, e
# texto livre ali seria uma porta para injetar linhas falsas.
ID_VALIDO = re.compile(r"[0-9a-f]{8,32}")


def log(nivel, msg, **campos):
    linha = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "nivel": nivel,
        "servico": SERVICO,
        "msg": msg,
        **campos,
    }
    requisicao = getattr(contexto, "requisicao", None)
    if requisicao:
        linha["requisicao"] = requisicao
    print(json.dumps(linha, ensure_ascii=False), flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "lab-observabilidade"

    def log_message(self, *args):
        # O log por requisição é o JSON de `atender`, não a linha do http.server.
        pass

    def responder(self, status, corpo, tipo="application/json"):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        self.atender("GET")

    def do_POST(self):
        self.atender("POST")

    def atender(self, metodo):
        url = urlsplit(self.path)
        if url.path == "/metrics":
            # Fora das métricas de requisição: a coleta a cada 15 s não é
            # tráfego do serviço e distorceria a taxa.
            self.responder(200, generate_latest(), CONTENT_TYPE_LATEST)
            return

        rota = url.path if url.path in ROTAS else "outra"
        recebido = self.headers.get("X-Request-Id", "")
        contexto.requisicao = (
            recebido if ID_VALIDO.fullmatch(recebido) else uuid.uuid4().hex[:16]
        )
        inicio = time.perf_counter()
        try:
            status, corpo = self.rotear(metodo, rota, parse_qs(url.query))
        except Exception as erro:  # noqa: BLE001 - vira 500 e vai para o log
            status, corpo = 500, {"erro": "interno"}
            log("erro", "falha inesperada", rota=rota, detalhe=repr(erro))
        duracao = time.perf_counter() - inicio

        # Quem chamou pode ter desistido antes (o timeout do frontend): a
        # resposta se perde, mas a requisição foi atendida e entra na conta.
        try:
            self.responder(status, corpo)
            msg = "requisição atendida"
        except (BrokenPipeError, ConnectionResetError):
            msg = "cliente desconectou antes da resposta"
        REQUISICOES.labels(rota, metodo, str(status)).inc()
        DURACAO.labels(rota, metodo).observe(duracao)
        externos = {}
        if PAPEL == "frontend":
            externos = {
                "agente": self.headers.get("User-Agent", "")[:CAMPO_EXTERNO_MAXIMO],
                "consulta": url.query[:CAMPO_EXTERNO_MAXIMO],
            }
        log(
            "erro" if status >= 500 else "info",
            msg,
            rota=rota,
            metodo=metodo,
            status=status,
            duracao_ms=round(duracao * 1000, 1),
            **externos,
        )

    def rotear(self, metodo, rota, query):
        if PAPEL == "frontend" and rota == "/" and metodo == "GET":
            return chamar_backend()
        if PAPEL == "backend" and rota == "/" and metodo == "GET":
            return atender_backend()
        if PAPEL == "backend" and rota == "/falha":
            return injetar_falha(metodo, query)
        if PAPEL == "receptor" and rota == "/alerta" and metodo == "POST":
            return self.receber_alerta()
        return 404, {"erro": "rota inexistente"}

    def receber_alerta(self):
        tamanho = int(self.headers.get("Content-Length") or 0)
        if not 0 < tamanho <= CORPO_MAXIMO:
            return 413, {"erro": "corpo vazio ou grande demais"}
        try:
            evento = json.loads(self.rfile.read(tamanho))
        except ValueError:
            return 400, {"erro": "corpo não é JSON"}
        # Um aviso do Grafana agrupa alertas (group_by da política): uma
        # linha por alerta, para a consulta no Loki não precisar desmontar.
        for alerta in evento.get("alerts", []):
            rotulos = alerta.get("labels", {})
            estado = alerta.get("status", "desconhecido")
            ALERTAS.labels(rotulos.get("alertname", ""), estado).inc()
            log(
                "aviso" if estado == "firing" else "info",
                "alerta recebido",
                status=estado,
                alertname=rotulos.get("alertname"),
                # Em DatasourceError e DatasourceNoData, o alertname é o
                # estado; a regra que falhou vem em rulename.
                regra=rotulos.get("rulename", rotulos.get("alertname")),
                alvo=rotulos.get("servico"),
                inicio=alerta.get("startsAt"),
                fim=alerta.get("endsAt") if estado == "resolved" else None,
                resumo=alerta.get("annotations", {}).get("summary"),
            )
        return 200, {"recebidos": len(evento.get("alerts", []))}


def chamar_backend():
    inicio = time.perf_counter()
    try:
        pedido = urllib.request.Request(
            BACKEND_URL, headers={"X-Request-Id": contexto.requisicao}
        )
        with urllib.request.urlopen(pedido, timeout=2) as resposta:
            corpo = json.load(resposta)
        resultado = "ok"
    except urllib.error.HTTPError as erro:
        resultado, corpo = f"http_{erro.code}", None
    except (urllib.error.URLError, TimeoutError, OSError):
        resultado, corpo = "sem_resposta", None
    CHAMADA.labels("backend", resultado).observe(time.perf_counter() - inicio)

    if corpo is None:
        log("erro", "backend falhou", destino="backend", resultado=resultado)
        return 502, {"erro": "backend falhou", "resultado": resultado}
    return 200, {"frontend": SERVICO, "backend": corpo}


def atender_backend():
    with falha_trava:
        latencia_ms, erro = falha["latencia_ms"], falha["erro"]
    # 5 a 20 ms de base: uma distribuição de verdade, não um degrau.
    time.sleep((random.uniform(5, 20) + latencia_ms) / 1000)
    if random.random() < erro:
        return 500, {"erro": "falha injetada"}
    return 200, {"backend": SERVICO, "ok": True}


def injetar_falha(metodo, query):
    if metodo == "POST":
        try:
            latencia_ms = int(query.get("latencia_ms", [falha["latencia_ms"]])[0])
            erro = float(query.get("erro", [falha["erro"]])[0])
        except ValueError:
            return 400, {"erro": "latencia_ms inteiro e erro decimal"}
        if not (0 <= latencia_ms <= 10000 and 0 <= erro <= 1):
            return 400, {"erro": "latencia_ms em 0..10000 e erro em 0..1"}
        with falha_trava:
            falha.update(latencia_ms=latencia_ms, erro=erro)
        INJECAO_LATENCIA.set(latencia_ms / 1000)
        INJECAO_ERRO.set(erro)
        log("aviso", "falha injetada", latencia_ms=latencia_ms, erro=erro)
    with falha_trava:
        return 200, dict(falha)


def gerar_carga():
    """Taxa fixa, sem esperar a resposta anterior (carga em malha aberta).

    Se cada requisição esperasse a anterior, a latência injetada derrubaria
    a taxa, e o painel mostraria menos tráfego em vez de tráfego lento.
    """
    intervalo = 1 / TAXA_RPS
    log("info", "gerador iniciado", alvo=FRONTEND_URL, taxa_rps=TAXA_RPS)

    def uma():
        try:
            with urllib.request.urlopen(FRONTEND_URL, timeout=5) as resposta:
                resposta.read()
        except (urllib.error.URLError, TimeoutError, OSError):
            pass  # o erro aparece nas métricas e no log do frontend

    with ThreadPoolExecutor(max_workers=50) as pool:
        proxima = time.monotonic()
        while True:
            pool.submit(uma)
            proxima += intervalo
            time.sleep(max(0, proxima - time.monotonic()))


def main():
    if PAPEL == "gerador":
        gerar_carga()
        return
    if PAPEL not in ("frontend", "backend", "receptor"):
        raise SystemExit("PAPEL deve ser frontend, backend, gerador ou receptor")
    if PAPEL == "backend":
        global INJECAO_LATENCIA, INJECAO_ERRO
        INJECAO_LATENCIA = Gauge(
            "lab_injecao_latencia_seconds", "Latência extra injetada no backend."
        )
        INJECAO_ERRO = Gauge(
            "lab_injecao_erro_ratio",
            "Fração das requisições do backend que viram 500.",
        )
    # Série de contador só existe depois do primeiro incremento. Sem isto,
    # antes da primeira falha não há série de 5xx, a razão de erros sai
    # vazia em vez de 0, e "sem dados" se confunde com "saudável". Criar as
    # séries esperadas em zero é a recomendação do Prometheus.
    # O receptor não atende GET /: zerar as séries dele criaria uma razão de
    # erros 0/0 (NaN) nos painéis.
    if PAPEL in ("frontend", "backend"):
        for status in ("200", "500" if PAPEL == "backend" else "502"):
            REQUISICOES.labels("/", "GET", status)
    log("info", "servidor iniciado", papel=PAPEL, porta=PORTA)
    ThreadingHTTPServer(("0.0.0.0", PORTA), Handler).serve_forever()


if __name__ == "__main__":
    main()
