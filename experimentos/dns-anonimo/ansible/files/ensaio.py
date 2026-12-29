#!/usr/bin/env python3
"""Mede o DNS anonimizado e derruba as rotas dele, uma parte por vez.

Roda como root na VM, ao lado do compose. Leva uns dois minutos. As quedas são
regras de firewall dentro da rede do container, desfeitas no fim.
"""

import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import os
import random
import re
import socket
import statistics
import struct
import subprocess
import sys
import time

ADGUARD, DNSCRYPT, UNBOUND = "172.30.53.2", "172.30.53.3", "172.30.53.4"
REDE = "172.30.53."
DOH = "unfiltered.joindns4.eu"
SITES = """wikipedia.org debian.org kernel.org archlinux.org python.org mozilla.org
eff.org torproject.org gnu.org openstreetmap.org archive.org ietf.org w3.org
postgresql.org nginx.org sqlite.org rust-lang.org golang.org videolan.org
libreoffice.org inkscape.org blender.org gimp.org krita.org kde.org gnome.org
fsf.org isc.org ripe.net lacnic.net""".split()


def sh(*comando, falha=True):
    r = subprocess.run(comando, capture_output=True, text=True)
    if falha and r.returncode:
        raise RuntimeError(f"{' '.join(comando)}: {r.stderr.strip()}")
    return r.stdout + r.stderr


def compose(*args, **kw):
    return sh("docker", "compose", *args, **kw)


def pid():
    return sh("docker", "inspect", "-f", "{{.State.Pid}}", container()).strip()


def container():
    return compose("ps", "-aq", "dnscrypt").strip()


def na_rede(*comando, **kw):
    return sh("nsenter", "-t", pid(), "-n", *comando, **kw)


def pacote(nome):
    rotulos = b"".join(bytes([len(p)]) + p.encode() for p in nome.split("."))
    return struct.pack(">6H", random.getrandbits(16), 0x0100, 1, 0, 0, 0) + rotulos + b"\0\0\1\0\1"


def valida(resposta):
    # NOERROR e NXDOMAIN são respostas; SERVFAIL e REFUSED, não.
    return bool(resposta) and len(resposta) >= 12 and resposta[3] & 15 in (0, 3)


def consultar(ip, nome, prazo=8):
    """Milissegundos até a resposta, ou None."""
    pergunta = pacote(nome)
    inicio = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(prazo)
        try:
            s.sendto(pergunta, (ip, 53))
            resposta = s.recv(4096)
        except OSError:
            return None
    return (time.monotonic() - inicio) * 1000 if valida(resposta) else None


def novos(n):
    """Nomes que ninguém tem em cache."""
    return [f"{random.getrandbits(40):x}.{random.choice(SITES)}" for _ in range(n)]


def na_reserva():
    saida = compose("exec", "-T", "unbound", "unbound-control", "stats_noreset")
    return int(re.search(r"total\.num\.queries=(\d+)", saida)[1])


def resumo(tempos):
    bons = sorted(t for t in tempos if t is not None)
    if not bons:
        return f"0/{len(tempos)} respondidas"
    p95 = bons[int(len(bons) * 0.95) - 1] if len(bons) > 1 else bons[0]
    return (f"{len(bons)}/{len(tempos)} respondidas, mediana {statistics.median(bons):.0f} ms, "
            f"p95 {p95:.0f} ms, máximo {bons[-1]:.0f} ms")


def pelo_adguard(n, juntas=5):
    antes = na_reserva()
    with ThreadPoolExecutor(juntas) as grupo:
        tempos = list(grupo.map(lambda nome: consultar(ADGUARD, nome), novos(n)))
    return f"{resumo(tempos)}; pela reserva: {na_reserva() - antes}"


def lista(arquivo):
    """Nome => IP, tirado dos stamps da lista baixada."""
    texto = compose("exec", "-T", "dnscrypt", "cat", f"/cache/{arquivo}")
    enderecos = {}
    for trecho in texto.split("\n## ")[1:]:
        nome = trecho.split("\n", 1)[0].strip()
        for selo in re.findall(r"sdns://([\w-]+)", trecho):
            cru = base64.urlsafe_b64decode(selo + "=" * (-len(selo) % 4))
            # 0x81 é relay (só o endereço); 0x01, DNSCrypt (8 bytes de flags antes).
            inicio = {0x81: 1, 0x01: 9}.get(cru[0])
            if inicio:
                endereco = cru[inicio + 1:inicio + 1 + cru[inicio]].decode()
                if not endereco.startswith("["):
                    enderecos[nome] = endereco.split(":")[0]
    return enderecos


def rotas():
    """Resolvedor => relay, só das rotas que responderam desde a última partida."""
    sorteado, vivas = {}, {}
    for linha in compose("logs", "--no-log-prefix", "dnscrypt").splitlines():
        if "dnscrypt-proxy 2." in linha:
            sorteado, vivas = {}, {}
        elif m := re.search(r"Anonymizing queries for \[(.+?)\] via \[(.+?)\]", linha):
            sorteado[m[1]] = m[2]
        elif (m := re.search(r"\[(\S+)\] OK \(", linha)) and m[1] in sorteado:
            vivas[m[1]] = sorteado[m[1]]
    return vivas


def bloquear(*destinos):
    for d in destinos:
        na_rede("iptables", "-I", "OUTPUT", "-d", d, "-j", "DROP")


def bloquear_tudo():
    # A rede do compose continua, senão nem o AdGuard falaria com ele.
    na_rede("iptables", "-A", "OUTPUT", "!", "-d", f"{REDE}0/24", "!", "-o", "lo", "-j", "DROP")


def liberar():
    na_rede("iptables", "-F", "OUTPUT")


def esperar(condicao, prazo):
    inicio = time.monotonic()
    while time.monotonic() - inicio < prazo:
        if condicao():
            return f"{time.monotonic() - inicio:.0f} s"
        time.sleep(1)
    return f"não aconteceu em {prazo} s"


def saude():
    """Estado e falhas seguidas."""
    formato = "{{.State.Health.Status}} {{.State.Health.FailingStreak}}"
    return sh("docker", "inspect", "-f", formato, container()).strip()


def pronto():
    return consultar(DNSCRYPT, novos(1)[0], 3) is not None


def parte_rotas():
    print("dnscrypt-proxy respondeu em", esperar(pronto, 40))
    for resolvedor, relay in rotas().items():
        print(f"  {resolvedor} via {relay}")
    log = compose("logs", "--no-log-prefix", "dnscrypt")
    for linha in sorted(set(re.findall(r"\[\S+\] OK \(.*?rtt: \d+ms", log))):
        print(" ", linha)


def parte_latencia():
    def doh(conexao, nome):
        inicio = time.monotonic()
        conexao.request("POST", "/dns-query", pacote(nome),
                        {"Content-Type": "application/dns-message"})
        resposta = conexao.getresponse().read()
        return (time.monotonic() - inicio) * 1000 if valida(resposta) else None

    sites = random.sample(SITES, len(SITES))
    print("Nomes reais, sem cache nosso, um por vez:")
    print("  dnscrypt-proxy (com relay):", resumo([consultar(DNSCRYPT, s) for s in sites]))
    try:
        conexao = http.client.HTTPSConnection(DOH, timeout=5)
        doh(conexao, "example.com")  # abre a conexão, que o AdGuard também reaproveita
        print("  DoH direto ao DNS4EU:", resumo([doh(conexao, s) for s in sites]))
    except OSError as erro:
        print("  DoH direto ao DNS4EU: sem conexão:", erro)
    print("  Unbound (cache vazio):", resumo([consultar(UNBOUND, s) for s in sites]))
    for s in sites:
        consultar(ADGUARD, s)
    print("  AdGuard, já em cache:", resumo([consultar(ADGUARD, s) for s in sites]))


def parte_captura():
    captura = subprocess.Popen(
        ["nsenter", "-t", pid(), "-n", "timeout", "8", "tcpdump", "-nn", "-l", "-i", "any",
         "-Q", "out", "ip and not net 127.0.0.0/8"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    time.sleep(1.5)
    print("AdGuard durante a captura:", pelo_adguard(40))
    pacotes = {}
    for destino, porta in re.findall(r"IP [\d.]+ > ([\d.]+)\.(\d+):", captura.communicate()[0]):
        # As respostas ao AdGuard e a esta máquina não saem da VM.
        if not destino.startswith(REDE) or destino == UNBOUND:
            pacotes[destino, porta] = pacotes.get((destino, porta), 0) + 1
    relays = {ip: nome for nome, ip in lista("relays.md").items()}
    resolvedores = {ip: nome for nome, ip in lista("public-resolvers.md").items()}
    ruins = 0
    for (destino, porta), quantos in sorted(pacotes.items()):
        # Relay antes: um mesmo IP pode oferecer os dois serviços.
        em_uso = relays.get(destino)
        if em_uso in rotas().values() and porta != "53":
            nota = f"relay {em_uso}"
        else:
            nota, ruins = f"INESPERADO: {resolvedores.get(destino, 'desconhecido')}", ruins + 1
        print(f"  {destino}:{porta}  {quantos} pacotes  {nota}")
    print("RESULTADO:", "só relays" if pacotes and not ruins else "saída inesperada ou captura vazia")


def parte_queda_de_um_relay():
    ips = lista("relays.md")
    resolvedor, relay = next(iter(rotas().items()))
    print(f"Fora do ar: {relay}, a rota de {resolvedor}")
    bloquear(ips[relay])
    try:
        for rodada in (1, 2):
            print(f"  rodada {rodada}:", pelo_adguard(20))
    finally:
        liberar()


def parte_queda_das_rotas_em_uso():
    ips = lista("relays.md")
    em_uso = rotas()
    print("Fora do ar:", ", ".join(em_uso.values()), "(os outros relays seguem no ar)")
    bloquear(*(ips[relay] for relay in em_uso.values()))
    try:
        print(" ", pelo_adguard(10))
        print("  trocou de relay sozinho:", esperar(lambda: rotas() != em_uso, 15))
    finally:
        liberar()


def parte_queda_de_todas():
    esperar(lambda: saude() == "healthy 0", 40)
    inicio = time.monotonic()
    bloquear_tudo()
    try:
        print("Todas fora do ar:", pelo_adguard(10))
        esperar(lambda: saude().startswith("unhealthy"), 60)
        print(f"  healthcheck {time.monotonic() - inicio:.0f} s depois da queda: {saude()} falhas")
    finally:
        liberar()
    print("Rotas de volta: o dnscrypt-proxy respondeu em", esperar(pronto, 60))
    print("  AdGuard:", pelo_adguard(20))


def parte_listas():
    """Partida sem rede, em containers à parte, com e sem as listas em disco."""
    base = ["docker", "run", "--rm", "--network", "none", "--entrypoint", "timeout",
            "-v", f"{os.getcwd()}/dnscrypt-proxy.toml:/etc/dnscrypt-proxy.toml:ro"]
    comando = ["dns-anonimo-dnscrypt", "6", "dnscrypt-proxy", "-config", "/etc/dnscrypt-proxy.toml"]
    com = ["-v", "dns-anonimo_dnscrypt-cache:/cache:ro"]
    with ThreadPoolExecutor() as grupo:
        saidas = grupo.map(lambda extra: sh(*base, *extra, *comando, falha=False), (com, []))
        for nome, saida in zip(("com as listas em disco", "sem as listas"), saidas):
            fatal = re.search(r"\[FATAL\].*", saida)
            print(f"Sem rede, {nome}:", f"não sobe: {fatal[0]}" if fatal else "sobe e espera uma rota")


def parte_reinicio():
    # Morte do processo, não `docker stop`: é a que a política de restart cobre.
    os.kill(int(pid()), 9)
    time.sleep(1)
    print("Processo morto: respondeu de novo em", esperar(pronto, 40))
    compose("stop", "-t", "1", "dnscrypt")
    print("Container parado:", pelo_adguard(10))
    compose("start", "dnscrypt")
    print("Container de volta: respondeu em", esperar(pronto, 40))


PARTES = {
    "rotas": parte_rotas,
    "latencia": parte_latencia,
    "captura": parte_captura,
    "queda-de-um-relay": parte_queda_de_um_relay,
    "queda-das-rotas-em-uso": parte_queda_das_rotas_em_uso,
    "queda-de-todas": parte_queda_de_todas,
    "listas": parte_listas,
    "reinicio": parte_reinicio,
}


def main():
    escolhidas = sys.argv[1:] or list(PARTES)
    if set(escolhidas) - set(PARTES):
        sys.exit(f"Partes: {' '.join(PARTES)}")
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    falhou = False
    for nome in escolhidas:
        print(f"\n== {nome}", flush=True)
        try:
            PARTES[nome]()
        except Exception as erro:
            falhou = True
            print(f"FALHOU: {type(erro).__name__}: {erro}")
    sys.exit(falhou)


if __name__ == "__main__":
    main()
