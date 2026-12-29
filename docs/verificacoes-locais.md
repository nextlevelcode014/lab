# Verificações locais

Na raiz do repositório, com a revisão proposta em checkout:

```bash
python3 verificar.py pr origin/main HEAD
python3 verificar.py completo origin/main HEAD
```

Use como base a referência atual do destino do PR. O perfil `pr` seleciona
os checks pelo diff do ancestral comum com a base até o head. O perfil
`completo` roda todos os checks locais. O comando imprime os SHAs e testa
uma cópia temporária dos arquivos versionados no head. Faça um commit para
incluir alterações locais no ensaio. Um caminho fora das regras de seleção
exige classificação, e qualquer falha de ferramenta interrompe o comando.

| Alteração | Check | Efeito e dependências |
|---|---|---|
| Código de experimento | Formatação com `tofu fmt` no root e nos módulos internos, `tofu init -backend=false -input=false -lockfile=readonly` e `tofu validate` em cada root do experimento | Providers fixados pelo lock. Inicialização pode baixar providers para a cópia temporária |
| Código em `modules/proxmox-vm` | Formatação do módulo e checks de `audiobookshelf`, `coolify`, `dns-anonimo`, `docker-mailserver`, `nostr-vpn` e `observabilidade` | Acrescente novos consumidores em `verificar.py` |
| Código em `modules/aws-rede` | Formatação do módulo e checks de `aws-base` e `k3s` | Acrescente novos consumidores em `verificar.py` |
| Experimento com Ansible | Sintaxe dos playbooks com `ansible-playbook -i localhost, --syntax-check`; sintaxe dos `.py` e `.json` em `ansible/files/` | Inventário fictício e configuração isolada; os arquivos só são lidos, não executados |
| `investigacao/` de um experimento | `bash -n` dos `.sh` e sintaxe dos `.py` e `.json` | Os arquivos só são lidos, não executados |
| `helm/` e `kustomize/` de um experimento | Sintaxe YAML dos arquivos, lida pelo Ansible | Não baixa nem monta os manifestos: chave errada só aparece no `helm upgrade` ou no `kubectl apply` |
| Código no `lxc-dns` | Também roda `test_estado.py` e verifica a sintaxe Python dos scripts do experimento | O teste usa `systemctl --root` numa árvore temporária |
| `bootstrap/aws.sh` | `bash -n` | Checa a sintaxe sem executar o script |
| `verificar.py` ou `.forgejo/workflows/` | Todos os checks locais | Mesmo efeito dos checks individuais |
| Markdown, `.gitignore`, template do vault e exemplo de CI do Coolify | Conferência de valores privados no diff | Revisão do exemplo de CI é manual |

O exercício `10-formatar-e-validar` contém erros intencionais em
`main.tf.example`, que o participante corrige durante o exercício. Outros
exercícios são selecionados pelo diretório numerado. Os roots `terraform`,
`terraform-backup`, `bootstrap` e `consumidor` são validados isoladamente.

A conferência de privacidade roda nos dois perfis. Ela busca nomes de
tailnet e IPv4 Tailscale nas linhas acrescentadas, com exceções para os
endereços genéricos e para o domínio fictício do teste DNS. Mostra apenas os
caminhos suspeitos. Revise também os demais dados sensíveis antes de publicar.

## Execução em pull requests

O workflow `.forgejo/workflows/pull-request.yml` inicia quando o PR é
aberto, reaberto ou recebe novos commits. Ele usa o Git HTTPS público do
`lab` para buscar a base e a ref do PR no mesmo fetch, confere os dois SHAs
e executa
`python3 verificar.py pr <base> <head> --colecoes /usr/share/ansible/collections`.
O check **Verificações de PR** também roda para mudanças documentais.
Um evento mais recente do mesmo PR cancela o anterior. O resumo registra o
checkout, a seleção dos checks, a imagem do executor e o resultado.

Se a base `main` avançar, rode na branch do PR:

```bash
git fetch origin
git merge origin/main
git push
```

A atualização dispara `synchronize`. Antes do merge, compare os dois SHAs
do resumo com o head do PR e a ponta da branch de destino. O comando
“Re-run” de uma execução antiga usa o evento daquela execução.

## Dependências

Referência para reprodução em Linux: Git, Bash, Python **3.14.8**,
OpenTofu **1.13.10**, Ansible **14.5.0** (core **2.21.5**),
`artis3n.tailscale` **1.2.1** e systemd (`systemctl`). O pacote Ansible
inclui as demais coleções citadas pelos playbooks. A coleção adicional é
procurada em `~/.ansible/collections`, com alternativa explícita em
`--colecoes /caminho/collections`. O diretório deve conter
`ansible_collections/artis3n/tailscale`. Confira as versões antes do ensaio
e registre diferenças no PR.

Para usar apenas providers disponíveis num espelho local:

```bash
python3 verificar.py completo origin/main HEAD --espelho-providers /caminho/espelho
```

O espelho deve ter a estrutura de um
[filesystem mirror do OpenTofu](https://opentofu.org/docs/cli/config/config-file/).
Se faltar uma versão do lock, a inicialização falha. Quando usa o registry,
cada execução reaproveita os providers entre os roots em um cache temporário
e o OpenTofu tenta novamente erros transitórios de conexão. Os locks
ficam em modo somente leitura. O ambiente temporário descarta configuração
e variáveis da sessão, incluindo credenciais
e inventário operacional. As variáveis de proxy (`HTTP_PROXY`, `HTTPS_PROXY` e
`NO_PROXY`) são a exceção: a etapa do OpenTofu as recebe, para baixar os
providers.

Para integração DNS por namespaces e ensaios com ambientes, siga o
[procedimento do experimento](../experimentos/lxc-dns/README.md).
