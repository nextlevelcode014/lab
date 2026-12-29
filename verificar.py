#!/usr/bin/env python3
"""Executa verificações locais sobre o conteúdo de um commit."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile

REPO = Path(__file__).resolve().parent
TAILNET = re.compile(r"(?<![\w-])[a-zA-Z0-9-]+\.ts\.net\b", re.IGNORECASE)
IP_TAILSCALE = re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+\b")
IPS_GENERICOS = {"100.100.100.100", "100.127.255.255"}

FIXTURES_DNS = {"b/experimentos/lxc-dns/ansible/roles/lxc_dns/tests/integracao.py"}
EXPERIMENTOS = Path("experimentos")
ROADMAP = EXPERIMENTOS / "roadmap-terraform"
# Módulo => experimentos que o usam, verificados junto quando ele muda.
CONSUMIDORES = {
    Path("modules/aws-rede"): {
        EXPERIMENTOS / "aws-base",
        EXPERIMENTOS / "k3s",
    },
    Path("modules/proxmox-vm"): {
        EXPERIMENTOS / "audiobookshelf",
        EXPERIMENTOS / "coolify",
        EXPERIMENTOS / "dns-anonimo",
        EXPERIMENTOS / "docker-mailserver",
        EXPERIMENTOS / "nostr-vpn",
        EXPERIMENTOS / "observabilidade",
    },
}
DNS = EXPERIMENTOS / "lxc-dns"
EXEMPLO_CI = EXPERIMENTOS / "coolify-hetzner/exemplo-ci"
INICIO_AWS = Path("bootstrap/aws.sh")
WORKFLOWS = Path(".forgejo/workflows")
DIRETORIOS_TERRAFORM = {"terraform", "terraform-backup", "bootstrap", "consumidor"}
# Arquivos que rodam na estação, fora do Terraform e do Ansible (o
# investigador da observabilidade).
CLIENTE = "investigacao"
# O que vai para a API do Kubernetes: valores de charts e ajustes de manifestos.
KUBERNETES = ("helm", "kustomize")
# Material de estudo feito à mão (roteiro, achados, regras de um teste):
# nada do lab o executa, então não há o que verificar.
ESTUDO = "estudo"


def git(*args):
    return subprocess.check_output(["git", "-C", REPO, *args])


def conferir_privacidade(base, head):
    arquivo = ""
    suspeitos = set()
    patch = git(
        "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
        "--src-prefix=a/", "--dst-prefix=b/", "-U0", base, head, "--",
    )
    em_bloco = False
    for linha in patch.decode(errors="replace").splitlines():
        if linha.startswith("diff --git "):
            em_bloco = False
        elif linha.startswith("+++ ") and not em_bloco:
            arquivo = linha[4:].removesuffix("\t")
        elif linha.startswith("@@ "):
            em_bloco = True
        elif em_bloco and linha.startswith("+"):
            texto = linha[1:].replace("100.64.0.0/10", "")
            dominios = set(TAILNET.findall(texto.lower()))
            if arquivo in FIXTURES_DNS:
                dominios.discard("test-tailnet" + ".ts.net")
            if dominios or set(IP_TAILSCALE.findall(texto)) - IPS_GENERICOS:
                suspeitos.add(arquivo)
    if suspeitos:
        raise ValueError("Possível valor privado em " + ", ".join(sorted(suspeitos)))


def executar(comando, pasta, ambiente):
    print(f"[{pasta}] {shlex.join(map(str, comando))}", flush=True)
    subprocess.run(comando, cwd=pasta, env=ambiente, check=True)


def terraform(copia, roots, formatar, ambiente, espelho):
    if not roots and not formatar:
        return

    config = Path(ambiente["HOME"]) / "terraform.rc"
    if espelho:
        config.write_text(
            "provider_installation {\n"
            f"  filesystem_mirror {{ path = {json.dumps(str(espelho))} }}\n"
            "}\n"
        )
    else:
        cache = Path(ambiente["HOME"]) / "terraform-plugin-cache"
        cache.mkdir()
        config.write_text(f"plugin_cache_dir = {json.dumps(str(cache))}\n")
    ambiente = {
        **ambiente,
        "TF_CLI_CONFIG_FILE": str(config),
        "TF_IN_AUTOMATION": "1",
        "TF_REGISTRY_DISCOVERY_RETRY": "4",
    }
    # O init baixa os providers. No sandbox do agente, a rede só libera o
    # registry pelo proxy; sem proxy no ambiente, nada é repassado.
    for nome in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
        for chave in (nome, nome.lower()):
            if chave in os.environ:
                ambiente[chave] = os.environ[chave]
    executar(["tofu", "version"], copia, ambiente)
    for pasta in sorted(formatar):
        executar(["tofu", "fmt", "-check", "-diff", "-no-color"], copia / pasta, ambiente)
    for pasta in sorted(roots):
        executar(
            ["tofu", "init", "-backend=false", "-input=false", "-lockfile=readonly", "-no-color"],
            copia / pasta, ambiente,
        )
        executar(["tofu", "validate", "-no-color"], copia / pasta, ambiente)


def ambiente_ansible(ambiente, temporario, pasta, colecoes):
    config = temporario / "ansible.cfg"
    config.write_text("[defaults]\n")
    return {
        **ambiente,
        "ANSIBLE_CONFIG": str(config),
        "ANSIBLE_ROLES_PATH": str(pasta / "roles"),
        "ANSIBLE_COLLECTIONS_PATH": str(colecoes),
        "ANSIBLE_LOCAL_TEMP": str(temporario / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(temporario / "ansible-remote"),
        "ANSIBLE_INVENTORY_ENABLED": "host_list",
        "ANSIBLE_NOCOLOR": "1",
    }


def sintaxe(pasta, playbooks, ambiente):
    executar(["ansible-playbook", "--version"], pasta, ambiente)
    comando = ["ansible-playbook", "-i", "localhost,", "--syntax-check"]
    for playbook in sorted(playbooks):
        executar([*comando, playbook], pasta, ambiente)


def selecionar(copia, caminhos, perfil):
    experimentos = set()
    modulos = set()
    exemplo_ci = False
    inicio_aws = False
    todos = perfil == "completo"
    for caminho in caminhos:
        modulo = next((m for m in CONSUMIDORES if caminho.is_relative_to(m)), None)
        if caminho == Path("verificar.py") or caminho.is_relative_to(WORKFLOWS):
            todos = True
            continue
        if (
            caminho.suffix == ".md" or caminho.name == ".gitignore"
            or caminho == Path("vault.yml.example")
            or (caminho.is_relative_to(EXPERIMENTOS) and len(caminho.parts) > 3
                and caminho.parts[2] == ESTUDO)
        ):
            continue
        if caminho == INICIO_AWS:
            inicio_aws = True
        elif modulo:
            modulos.add(modulo)
            experimentos.update(CONSUMIDORES[modulo])
        elif caminho.is_relative_to(EXEMPLO_CI):
            exemplo_ci = True
        elif caminho.is_relative_to(ROADMAP) and len(caminho.parts) > 4:
            if caminho.parts[3] not in DIRETORIOS_TERRAFORM:
                raise ValueError(f"Caminho sem regra de seleção: {caminho}")
            experimentos.add(Path(*caminho.parts[:3]))
        elif caminho.is_relative_to(DNS / "scripts") or caminho.is_relative_to(DNS / "legado"):
            experimentos.add(DNS)
        elif caminho.is_relative_to(EXPERIMENTOS) and len(caminho.parts) > 3:
            if caminho.is_relative_to(ROADMAP) or caminho.parts[2] not in DIRETORIOS_TERRAFORM | {"ansible", CLIENTE, *KUBERNETES}:
                raise ValueError(f"Caminho sem regra de seleção: {caminho}")
            experimentos.add(Path(*caminho.parts[:2]))
        else:
            raise ValueError(f"Caminho sem regra de seleção: {caminho}")
    if todos:
        experimentos.update(
            pasta.relative_to(copia) for pasta in (copia / EXPERIMENTOS).iterdir()
            if pasta.is_dir() and pasta.name != ROADMAP.name
        )
        experimentos.update(pasta.relative_to(copia) for pasta in (copia / ROADMAP).iterdir() if pasta.is_dir())
        return experimentos, set(CONSUMIDORES), True, True
    return experimentos, modulos, exemplo_ci, inicio_aws


def verificar(copia, caminhos, args, temporario, ambiente):
    experimentos, modulos, exemplo_ci, inicio_aws = selecionar(copia, caminhos, args.perfil)
    print("Experimentos:", ", ".join(map(str, sorted(experimentos))) or "sem alteração", flush=True)
    roots = set()
    formatos = {modulo for modulo in modulos if (copia / modulo).is_dir()}
    for experimento in sorted(experimentos):
        pasta = copia / experimento
        if not pasta.exists():
            print(f"Experimento removido: {experimento}", flush=True)
            continue
        if not (pasta / "README.md").is_file():
            raise ValueError(f"Experimento sem README: {experimento}")
        configuracoes = {
            tf.parent.relative_to(copia) for tf in pasta.rglob("*")
            if tf.name.endswith((".tf", ".tf.json"))
        }
        roots_experimento = {
            diretorio for diretorio in configuracoes
            if diretorio.parent == experimento
            and diretorio.name in DIRETORIOS_TERRAFORM
        }
        for diretorio in configuracoes:
            if not any(diretorio.is_relative_to(root) for root in roots_experimento):
                raise ValueError(f"Configuração Terraform sem root reconhecido: {diretorio}")
        roots.update(roots_experimento)
        formatos.update(configuracoes)
        if (pasta / "terraform/main.tf.example").is_file() and not configuracoes:
            print(f"Revisão manual do exercício com erros intencionais: {experimento}", flush=True)

        ansible = pasta / "ansible"
        if ansible.is_dir():
            env = ambiente_ansible(ambiente, temporario, ansible, args.colecoes.resolve())
            playbooks = [
                p.name for p in ansible.iterdir()
                if p.is_file() and p.suffix in {".yml", ".yaml"}
                and p.name not in {"inventory.yml", "inventory.yaml"}
            ]
            # alvo.yml é uma lista de tarefas importada pelos playbooks DNS.
            if experimento == DNS and "alvo.yml" in playbooks:
                playbooks.remove("alvo.yml")
            sintaxe(ansible, playbooks, env)

        if experimento == DNS:
            executar(["systemctl", "--version"], pasta, ambiente)
            executar(
                [sys.executable, "ansible/roles/lxc_dns/tests/test_estado.py", "-v"],
                pasta, ambiente,
            )
            for script in sorted((pasta / "scripts").glob("*.py")):
                executar(
                    [sys.executable, "-c", "import ast,sys; ast.parse(open(sys.argv[1], 'rb').read())",
                     str(script.relative_to(pasta))],
                    pasta, ambiente,
                )

        # Arquivos que o playbook copia para a VM: um erro de sintaxe só
        # apareceria lá, no build da imagem ou na partida do serviço.
        arquivos = pasta / "ansible/files"
        for script in sorted(arquivos.rglob("*.py")):
            executar(
                [sys.executable, "-c", "import ast,sys; ast.parse(open(sys.argv[1], 'rb').read())",
                 str(script.relative_to(pasta))],
                pasta, ambiente,
            )
        for dado in sorted(arquivos.rglob("*.json")):
            executar(
                [sys.executable, "-c", "import json,sys; json.load(open(sys.argv[1], 'rb'))",
                 str(dado.relative_to(pasta))],
                pasta, ambiente,
            )

        # Só a sintaxe YAML: montar os manifestos pediria o Helm, o kubectl e
        # baixar o que eles citam. Quem lê é o Ansible, porque o Python puro não
        # traz um leitor de YAML.
        for valores in sorted(v for origem in KUBERNETES for v in (pasta / origem).rglob("*.yaml")):
            executar(
                ["ansible", "localhost", "-i", "localhost,", "-c", "local", "-m", "ansible.builtin.debug", "-a",
                 f"msg={{{{ lookup('ansible.builtin.file', '{valores}') | from_yaml | list }}}}"],
                pasta, ambiente_ansible(ambiente, temporario, pasta / "ansible", args.colecoes.resolve()),
            )

        cliente = pasta / CLIENTE
        for script in sorted(cliente.glob("*.sh")):
            executar(["bash", "-n", str(script.relative_to(pasta))], pasta, ambiente)
        for script in sorted(cliente.glob("*.py")):
            executar(
                [sys.executable, "-c", "import ast,sys; ast.parse(open(sys.argv[1], 'rb').read())",
                 str(script.relative_to(pasta))],
                pasta, ambiente,
            )
        for dado in sorted(cliente.glob("*.json")):
            executar(
                [sys.executable, "-c", "import json,sys; json.load(open(sys.argv[1], 'rb'))",
                 str(dado.relative_to(pasta))],
                pasta, ambiente,
            )

    if inicio_aws and (copia / INICIO_AWS).is_file():
        executar(["bash", "-n", str(INICIO_AWS)], copia, ambiente)
    if exemplo_ci:
        print(f"Revisão manual do exemplo de CI: {EXEMPLO_CI}", flush=True)
    print("Terraform:", ", ".join(map(str, sorted(roots))) or "sem roots selecionados", flush=True)
    terraform(copia, roots, formatos, ambiente, args.espelho_providers and args.espelho_providers.resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("perfil", choices=["pr", "completo"])
    parser.add_argument("base", help="Revisão de destino do PR")
    parser.add_argument("head", help="Revisão proposta, igual ao HEAD do checkout")
    parser.add_argument("--espelho-providers", type=Path, help="Espelho local exclusivo do Terraform")
    parser.add_argument(
        "--colecoes", type=Path, default=Path.home() / ".ansible/collections",
        help="Diretório pai de ansible_collections para coleções adicionais",
    )
    args = parser.parse_args()

    try:
        head = git("rev-parse", "--verify", "--end-of-options", f"{args.head}^{{commit}}").decode().strip()
        base = git("rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}").decode().strip()
        if head != git("rev-parse", "HEAD").decode().strip():
            raise ValueError("A revisão proposta deve estar no HEAD do checkout.")
        if Path(__file__).read_bytes() != git("show", f"{head}:verificar.py"):
            raise ValueError("verificar.py precisa corresponder à versão do HEAD.")
        comum = git("merge-base", base, head).decode().strip()
        print(f"Perfil {args.perfil} | base {base} | head {head} | ancestral comum {comum}", flush=True)
        conferir_privacidade(comum, head)
        alterados = git("diff", "--name-only", "--no-renames", "-z", comum, head, "--")
        caminhos = [Path(os.fsdecode(nome)) for nome in alterados.split(b"\0") if nome]
        if args.espelho_providers and not args.espelho_providers.is_dir():
            raise ValueError("O diretório do espelho de providers não existe.")

        with tempfile.TemporaryDirectory(prefix="verificar-") as diretorio:
            temporario = Path(diretorio)
            copia = temporario / "checkout"
            copia.mkdir()
            print("Verificando cópia exclusiva dos arquivos versionados no head.", flush=True)
            with subprocess.Popen(["git", "-C", REPO, "archive", head], stdout=subprocess.PIPE) as arquivo:
                with tarfile.open(fileobj=arquivo.stdout, mode="r|") as tar:
                    tar.extractall(copia, filter="data")
                if arquivo.wait():
                    raise ValueError("Falha ao extrair o commit.")
            casa = temporario / "home"
            casa.mkdir()
            tmp = temporario / "tmp"
            tmp.mkdir()
            ambiente = {
                "PATH": os.environ["PATH"],
                "HOME": str(casa),
                "TMPDIR": str(tmp),
                "CHECKPOINT_DISABLE": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            verificar(copia, caminhos, args, temporario, ambiente)
        print("Verificações selecionadas concluídas.")
    except (ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError) as erro:
        print(f"Verificação interrompida. {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
