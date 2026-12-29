#!/usr/bin/env python3
"""Mede o DNS anonimizado e derruba as rotas dele, uma parte por vez.

Roda como root na VM, ao lado do compose. Leva uns cinco minutos. As quedas são
regras de firewall dentro da rede do container, desfeitas no fim.
"""

import base64
from concurrent.futures import ThreadPoolExecutor
import os
import random
import re
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time

ADGUARD, DNSCRYPT, UNBOUND = "172.30.53.2", "172.30.53.3", "172.30.53.4"
REDE = "172.30.53."
# De onde o dnscrypt-proxy baixa as listas assinadas.
LISTAS = ("raw.githubusercontent.com", "download.dnscrypt.info")
SITES = """wikipedia.org debian.org kernel.org archlinux.org python.org mozilla.org
eff.org torproject.org gnu.org openstreetmap.org archive.org ietf.org w3.org
postgresql.org nginx.org sqlite.org rust-lang.org golang.org videolan.org
libreoffice.org inkscape.org blender.org gimp.org krita.org kde.org gnome.org
fsf.org isc.org ripe.net lacnic.net""".split()
# O que uma casa consulta: quase tudo sem assinatura DNSSEC, resposta pequena.
COMUNS = """www.google.com www.youtube.com www.whatsapp.com www.instagram.com
www.facebook.com www.netflix.com open.spotify.com www.amazon.com.br www.reddit.com
github.com www.microsoft.com www.apple.com play.googleapis.com fonts.gstatic.com
www.globo.com www.uol.com.br www.mercadolivre.com.br www.twitch.tv discord.com
telegram.org www.linkedin.com www.bing.com x.com stackoverflow.com www.steampowered.com
i.ytimg.com connectivitycheck.gstatic.com graph.facebook.com api.github.com
www.cloudflare.com""".split()


def sh(*comando, falha=True):
    r = subprocess.run(comando, capture_output=True, text=True)
    if falha and r.returncode:
        raise RuntimeError(f"{' '.join(comando)}: {r.stderr.strip()}")
    return r.stdout + r.stderr


def compose(*args, **kw):
    return sh("docker", "compose", *args, **kw)


def pid(alvo=None):
    return sh("docker", "inspect", "-f", "{{.State.Pid}}", alvo or container()).strip()


def container():
    return compose("ps", "-aq", "dnscrypt").strip()


def na_rede(*comando, alvo=None):
    return sh("nsenter", "-t", pid(alvo), "-n", *comando)


def pacote(nome, dnssec=False):
    """Pergunta A. Com dnssec, pede as assinaturas, como o AdGuard faz."""
    rotulos = b"".join(bytes([len(p)]) + p.encode() for p in nome.split("."))
    opt = b"\0" + struct.pack(">HHIH", 41, 4096, 0x8000, 0) if dnssec else b""
    cabecalho = struct.pack(">6H", random.getrandbits(16), 0x0100, 1, 0, 0, bool(opt))
    return cabecalho + rotulos + b"\0\0\1\0\1" + opt


def valida(resposta):
    # NOERROR e NXDOMAIN são respostas; SERVFAIL e REFUSED, não.
    return bool(resposta) and len(resposta) >= 12 and resposta[3] & 15 in (0, 3)


def consultar(ip, nome, prazo=8, dnssec=False):
    """Milissegundos até a resposta, ou None."""
    pergunta = pacote(nome, dnssec)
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


def bloquear_tudo(alvo=None):
    # A rede do compose continua, senão nem o AdGuard falaria com ele.
    na_rede("iptables", "-A", "OUTPUT", "!", "-d", f"{REDE}0/24", "!", "-o", "lo", "-j", "DROP",
            alvo=alvo)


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


def avulso(nome, pasta, imagem, *montagens):
    """Container a mais na rede do ensaio, sem cache nem estado dos três fixos."""
    sh("docker", "rm", "-f", nome, falha=False)
    sh("docker", "run", "-d", "--name", nome, "--network", "dns-anonimo_dns",
       "--tmpfs", "/log:mode=1777", *(p for m in montagens for p in ("-v", f"{pasta}/{m}")), imagem)
    formato = '{{(index .NetworkSettings.Networks "dns-anonimo_dns").IPAddress}}'
    ip = sh("docker", "inspect", "-f", formato, nome).strip()
    esperar(lambda: consultar(ip, "example.com", 2) is not None, 25)
    return ip


def parte_latencia():
    sites = random.sample(SITES, len(SITES))
    print("Nomes reais, sem cache nosso, um por vez:")
    print("  dnscrypt-proxy (com relay):", resumo([consultar(DNSCRYPT, s) for s in sites]))
    print("  Unbound (cache vazio):", resumo([consultar(UNBOUND, s) for s in sites]))
    for s in sites:
        consultar(ADGUARD, s)
    print("  AdGuard, já em cache:", resumo([consultar(ADGUARD, s) for s in sites]))


def parte_doh():
    """O caminho direto, para comparar: outro AdGuard, com DoH e sem relay."""
    with tempfile.TemporaryDirectory() as pasta:
        with open("AdGuardHome-doh.yaml") as origem, open(f"{pasta}/AdGuardHome.yaml", "w") as copia:
            copia.write(origem.read())
        try:
            ip = avulso("ensaio-doh", pasta, "adguard/adguardhome:v0.107.80", ":/opt/adguardhome/conf")
            antes = na_reserva()
            print("DoH direto, um por vez:", resumo([consultar(ip, s) for s in SITES]))
            # Achar o endereço do DNS4EU também passa pelo Unbound.
            print("  consultas ao Unbound no período:", na_reserva() - antes)
            bloquear_tudo("ensaio-doh")
            print("Sem rede, com prazo de 3 s:", resumo([consultar(ip, n, 15) for n in novos(3)]))
        finally:
            sh("docker", "rm", "-f", "ensaio-doh", falha=False)


# Um defeito de cada vez. Não há variante com fragments_blocked: com relay, essa
# opção faz o programa ignorar o resolvedor.
VARIANTES = {
    "como está": lambda c: c,
    "sem pós-quântica": lambda c: "pqdnscrypt = false\n" + c,
    "só TCP": lambda c: "force_tcp = true\n" + c,
    "desiste mais cedo do UDP": lambda c: re.sub(r"(?m)^timeout = .*", "timeout = 700", c),
}


def contagem(container_):
    """(resolvedor, código) => consultas, do log do dnscrypt-proxy."""
    contas = {}
    for linha in sh("docker", "exec", container_, "cat", "/log/consultas").splitlines():
        campos = linha.split("\t")
        if len(campos) >= 7:
            chave = campos[6], campos[4]
            contas[chave] = contas.get(chave, 0) + 1
    return contas


def medir_variante(numero, nome, pasta, vivas):
    with open("dnscrypt-proxy.toml") as arquivo:
        config = VARIANTES[nome](arquivo.read())
    # O mesmo relay em todas, senão o sorteio se confunde com a variante.
    for resolvedor, relay in vivas.items():
        config = re.sub(rf"(server_name = '{re.escape(resolvedor)}', via = )\[.*?\]",
                        lambda m: f"{m[1]}['{relay}']", config)
    config = re.sub(r"server_names = .*", f"server_names = {list(vivas)}", config)
    config += "\n[query_log]\nfile = '/log/consultas'\nformat = 'tsv'\n"
    with open(f"{pasta}/{numero}.toml", "w") as arquivo:
        arquivo.write(config)
    container_ = f"ensaio-variante-{numero}"
    ip = avulso(container_, pasta, "dns-anonimo-dnscrypt", f"{numero}.toml:/etc/dnscrypt-proxy.toml:ro",
                "listas:/cache")
    linhas = [f"{nome}:"]
    for tipo, nomes in (("nomes comuns", COMUNS), ("nomes assinados", novos(40)),
                        ("comuns, depois dos assinados", COMUNS)):
        with ThreadPoolExecutor(5) as grupo:
            tempos = list(grupo.map(lambda n: consultar(ip, n, dnssec=True), nomes))
        tarde = sum(t is None or t > 1500 for t in tempos)
        linhas.append(f"  {tipo}: {resumo(tempos)}; além de 1,5 s ou sem resposta: {tarde}")
    for (servidor, codigo), quantas in sorted(contagem(container_).items()):
        linhas.append(f"    {servidor} {codigo}: {quantas}")
    return "\n".join(linhas)


def parte_perdas():
    """Mede as variantes ao mesmo tempo, pelos mesmos relays, direto no dnscrypt-proxy."""
    vivas = rotas()
    print("Relays:", ", ".join(vivas.values()))
    with tempfile.TemporaryDirectory() as pasta:
        # Legível pelo usuário nobody do container.
        os.chmod(pasta, 0o755)
        os.mkdir(f"{pasta}/listas")
        sh("docker", "cp", f"{container()}:/cache/.", f"{pasta}/listas")
        os.chmod(f"{pasta}/listas", 0o777)
        try:
            with ThreadPoolExecutor() as grupo:
                for saida in grupo.map(lambda v: medir_variante(v[0], v[1], pasta, vivas),
                                       enumerate(VARIANTES)):
                    print(saida)
            with ThreadPoolExecutor(5) as grupo:
                tempos = list(grupo.map(lambda n: consultar(UNBOUND, n, dnssec=True), novos(40)))
            print("Unbound, para saber se os nomes assinados é que são lentos:", resumo(tempos))
        finally:
            for numero in range(len(VARIANTES)):
                sh("docker", "rm", "-f", f"ensaio-variante-{numero}", falha=False)


PARES = [
    ("plan9dns-fl", "anon-cs-fl"),
    ("plan9dns-fl", "dnscry.pt-anon-miami-ipv4"),
    ("scaleway-fr", "anon-cs-pt"),
    ("scaleway-fr", "dnscry.pt-anon-lisbon-ipv4"),
    ("dnscrypt.ca-ipv4", "anon-cs-montreal"),
    ("dnscrypt.ca-ipv4", "anon-cs-nyc"),
    ("dnscrypt.ca-ipv4", "dnscry.pt-anon-montreal-ipv4"),
    ("dnscrypt.ca-ipv4", "dnscry.pt-anon-toronto-ipv4"),
]


def medir_par(numero, pasta):
    resolvedor, relay = PARES[numero]
    with open("dnscrypt-proxy.toml") as arquivo:
        config = arquivo.read()
    config = re.sub(r"server_names = .*", f"server_names = ['{resolvedor}']", config)
    config = re.sub(r"(?s)routes = \[\n.*?\n\]",
                    f"routes = [{{ server_name = '{resolvedor}', via = ['{relay}'] }}]", config)
    config += "\n[query_log]\nfile = '/log/consultas'\nformat = 'tsv'\n"
    with open(f"{pasta}/{numero}.toml", "w") as arquivo:
        arquivo.write(config)
    container_ = f"ensaio-par-{numero}"
    titulo = f"{resolvedor} por {relay}"
    ip = avulso(container_, pasta, "dns-anonimo-dnscrypt", f"{numero}.toml:/etc/dnscrypt-proxy.toml:ro",
                "listas:/cache")
    if not any(consultar(ip, "example.com", 2) for _ in range(2)):
        return f"{titulo}: não respondeu"
    # Uma por vez e com folga, como uma casa: rajada mediria o limite do relay.
    tempos = []
    for nome in novos(80):
        tempos.append(consultar(ip, nome, 1.5, dnssec=True))
        time.sleep(0.4)
    falhas = "".join("x" if t is None else "." for t in tempos)
    codigos = ", ".join(f"{c} {n}" for (_, c), n in sorted(contagem(container_).items()))
    return (f"{titulo}: {falhas.count('x')} perdidas; {resumo(tempos)}\n"
            f"    {falhas}\n    {codigos}")


def parte_pares():
    """Mede cada relay com o seu resolvedor, sozinho: qual par perde consultas."""
    with tempfile.TemporaryDirectory() as pasta:
        os.chmod(pasta, 0o755)
        os.mkdir(f"{pasta}/listas")
        sh("docker", "cp", f"{container()}:/cache/.", f"{pasta}/listas")
        os.chmod(f"{pasta}/listas", 0o777)
        try:
            with ThreadPoolExecutor(len(PARES)) as grupo:
                for saida in grupo.map(lambda n: medir_par(n, pasta), range(len(PARES))):
                    print(saida, flush=True)
        finally:
            for numero in range(len(PARES)):
                sh("docker", "rm", "-f", f"ensaio-par-{numero}", falha=False)


def parte_captura():
    captura = subprocess.Popen(
        ["nsenter", "-t", pid(), "-n", "timeout", "8", "tcpdump", "-nn", "-l", "-i", "any",
         "-Q", "out", "ip and not net 127.0.0.0/8"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    time.sleep(1.5)
    print("AdGuard durante a captura:", pelo_adguard(40))
    pacotes = {}
    # Sem porta é fragmento de um pacote grande, ou ICMP.
    padrao = r"IP [\d.]+ > (\d+\.\d+\.\d+\.\d+)(?:\.(\d+))?:"
    for destino, porta in re.findall(padrao, captura.communicate()[0]):
        # As respostas ao AdGuard e a esta máquina não saem da VM.
        if not destino.startswith(REDE) or destino == UNBOUND:
            pacotes[destino, porta] = pacotes.get((destino, porta), 0) + 1
    relays = {ip: nome for nome, ip in lista("relays.md").items()}
    resolvedores = {ip: nome for nome, ip in lista("public-resolvers.md").items()}
    listas = {}
    for host in LISTAS:
        try:
            listas.update({a[4][0]: host for a in socket.getaddrinfo(host, 443, socket.AF_INET)})
        except OSError:
            print("  não resolveu", host)
    ruins = 0
    for (destino, porta), quantos in sorted(pacotes.items()):
        # Relay antes: um mesmo IP pode oferecer os dois serviços.
        em_uso = relays.get(destino)
        if em_uso in rotas().values() and porta != "53":
            nota = f"relay {em_uso}" + ("" if porta else ", fragmento ou ICMP")
        elif destino in listas and porta == "443":
            nota = f"atualização das listas ({listas[destino]})"
        else:
            nota, ruins = f"INESPERADO: {resolvedores.get(destino, 'desconhecido')}", ruins + 1
        print(f"  {destino}:{porta or '-'}  {quantos} pacotes  {nota}")
    print("RESULTADO:", "nenhuma consulta fora dos relays" if pacotes and not ruins else "saída inesperada ou captura vazia")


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
    "doh": parte_doh,
    "captura": parte_captura,
    "perdas": parte_perdas,
    "pares": parte_pares,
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
