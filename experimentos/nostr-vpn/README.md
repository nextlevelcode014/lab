# nostr-vpn

Segundo nó de uma rede [nostr-vpn](https://github.com/mmalmi/nostr-vpn)
(`nvpn`): o desktop é o admin, esta VM pede para entrar. Serve para testar
o join-request, a aprovação e o ping entre os dois, e depois a convivência
com o Tailscale na mesma máquina.

Roda numa **VM** (904, `lab-nostr-vpn`, `10.60.0.104`), não em LXC: o nvpn
cria a interface pelo `/dev/net/tun`, que LXC só ganha com flag que exige
`root@pam`. A VM fica na `vmbr2`, atrás do NAT do Proxmox: o nvpn tem de
atravessar esse NAT (relays Nostr por wss, STUN em udp 3478, peers em udp
51820), o que é um caso real, não um obstáculo.

O playbook deixa a VM **pronta, mas fora de qualquer rede nvpn**:

- `nvpn` 4.1.27 em `/usr/local/bin/nvpn`, do tarball musl estático, baixado
  só se o sha256 bater (`2c5c3fc8…bca58`). O `install.sh` do tarball não roda;
- `iproute2`, `nftables`, `tcpdump` e `iperf3` para as fases seguintes;
- Tailscale com `tag:lab` e auth key efêmera, como nos outros experimentos
  (ter os dois na mesma VM faz parte do teste de conflito).

`nvpn init`, `start`, `service install` e a entrada na rede ficam para você,
à mão: são o exercício.

O mesmo Terraform e o mesmo playbook sobem também uma **rede nvpn só do
lab** (VMs 906–908, com admin próprio), para os testes destrutivos que não
podem tocar na rede real: veja [Rede só do lab](#rede-só-do-lab-vms-906908).

## Antes, uma vez

- Proxmox preparado: [docs/proxmox.md](../../docs/proxmox.md)
- `tag:lab` na ACL, auth key e `vault.yml`: [docs/tailscale.md](../../docs/tailscale.md)
- Rede do lab no Proxmox (`vmbr2`): `ansible/docs/proxmox.md` do repo `infra`, "Rede do lab".
- SSH até as VMs do lab: [docs/proxmox.md](../../docs/proxmox.md), seção 5
  (o Ansible e o `ssh` daqui saltam pelo Proxmox).
- Tailscale SSH do Proxmox autenticado: `ssh root@proxmox true`.

## Subir

```bash
cd experimentos/nostr-vpn/terraform
cp terraform.tfvars.example terraform.tfvars   # token do lab@pve + sua chave pública
terraform init
terraform plan
terraform apply
```

O `apply` espera o qemu-guest-agent responder (até 15 min no primeiro boot).
Confira: `terraform output ip` mostra `10.60.0.104` (o IP sai do VMID).

```bash
cd ../ansible
ansible-playbook playbook.yml   # pede a senha do vault do lab
```

Confira:

```bash
ssh 10.60.0.104 'nvpn --version; ls -l /dev/net/tun; tcpdump --version | head -1; iperf3 --version | head -1'
```

- `nvpn --version` mostra `nvpn 4.1.27`;
- `/dev/net/tun` é um dispositivo de caractere (`crw-rw-rw-`);
- `lab-nostr-vpn` aparece na tailnet com `tag:lab` e *Ephemeral*;
- `ssh 10.60.0.104 'ip -br link'` **não** mostra interface do nvpn ainda.

## Snapshot antes do primeiro uso

Tire o snapshot **antes** do primeiro `nvpn init`: é o ponto para onde
voltar a cada tentativa do exercício, sem recriar a VM.

```bash
ssh root@proxmox qm snapshot 904 antes-nvpn
```

Confira: `ssh root@proxmox qm listsnapshot 904` lista `antes-nvpn`.

Roda como root no Proxmox, à mão: o snapshot é do exercício, não da
criação da VM, e o momento dele é escolha sua.

Para voltar:

```bash
ssh root@proxmox qm rollback 904 antes-nvpn
ssh root@proxmox qm start 904   # snapshot sem RAM: a VM volta desligada
```

Confira: `ssh 10.60.0.104 'ip -br link'` sem a interface do nvpn. Se a VM ficou parada tempo bastante para o nó efêmero sair
da tailnet, rode o playbook de novo para ela voltar a ele.

## Testar

O roteiro completo do estudo está em [estudo/roteiro-nostr-vpn.md](estudo/roteiro-nostr-vpn.md),
e o que foi descoberto em cada fase, em [estudo/achados.md](estudo/achados.md).
As regras do teste sem relays estão em [estudo/bloqueio-relays.nft](estudo/bloqueio-relays.nft).
Os logs brutos ficam em `.private/`, fora do git, porque trazem IPs públicos
e chaves dos aparelhos. Pontos de partida:

1. **Entrar na rede.** Na VM, `nvpn init` e o pedido de entrada
   (join-request) para a rede do desktop; no desktop, a aprovação. Confira:
   os dois lados listam o outro como peer.
2. **Ping.** Do desktop para o IP da VM na rede nvpn, e o contrário.
   Confira com `sudo tcpdump -ni any udp port 51820 or udp port 3478` na
   VM: o tráfego sai pelo NAT da `vmbr2`.
3. **Desempenho.** `iperf3 -s` de um lado, `iperf3 -c <ip nvpn>` do outro.
4. **Conflito com o Tailscale (Fase 2.4).** Compare `ip route`, `ip rule` e
   `nft list ruleset` antes e depois do `nvpn start`, com o Tailscale no ar.

## Rede só do lab (VMs 906–908)

Rede nvpn com admin próprio, para os testes que estragam uma rede:
relógio adiantado ou atrasado, remoção de aparelho, roster forjado com
`nak`, subnet route e exit node. Ela **não** inclui o desktop, o celular nem
a 904, e nenhuma das três entra na rede real.

| VM | VMID | IP na `vmbr2` | Papel |
|---|---|---|---|
| `lab-nvpn-admin` | 906 | `10.60.0.106` | admin da rede do lab |
| `lab-nvpn-membro` | 907 | `10.60.0.107` | membro comum |
| `lab-nvpn-alvo` | 908 | `10.60.0.108` | o aparelho removido ou "malicioso" nos testes |

A 905 é do experimento [observabilidade](../observabilidade/README.md), por
isso a faixa começa em 906. Cada VM tem **768 MB**, não os 2 GB da 904: o
Proxmox tinha 3,3 GB livres quando elas foram criadas. Confira a RAM antes
de recriar (`ssh root@proxmox free -m`, coluna `available`).

O IP nvpn (`10.44.x.x`) **não** é fixo: sai da chave do aparelho e da rede.
Recriou uma VM ou refez o `nvpn init`, o IP muda. Leia sempre do
`nvpn status`.

### Criar

As VMs estão no mesmo Terraform da 904 (`module.rede_lab`, com `for_each`)
e num grupo próprio do inventário, `nvpn_lab`.

```bash
cd experimentos/nostr-vpn/terraform
terraform plan
```

Confira: com a 904 já no ar, o plan mostra só `6 to add, 0 to change, 0 to
destroy` (três VMs e três `ansible_host`). Qualquer `~` ou `-` na 904 é
motivo para parar.

```bash
terraform apply
terraform output rede_lab   # admin .106, membro .107, alvo .108
```

O `apply` leva uns 15 min: o cloud-init das três faz `dist-upgrade` ao
mesmo tempo. Na criação, a 907 travou no meio do upgrade (qemu a 100% de
CPU, sem rede) e voltou com `ssh root@proxmox qm reset 907`, refazendo o
cloud-init sozinha. Se uma VM não responder no playbook, confira com
`ssh root@proxmox ping -c2 10.60.0.10x` e faça o mesmo.

```bash
cd ../ansible
ansible-playbook playbook.yml --limit nvpn_lab   # pede a senha do vault do lab
```

O `--limit` deixa a 904 de fora. Confira: o `PLAY RECAP` mostra
`failed=0` nas três, e:

```bash
for x in 106 107 108; do ssh 10.60.0.$x 'hostname; nvpn --version; sudo ls /root/.config/nvpn'; done
```

mostra `nvpn 4.1.27` e `No such file or directory` em cada uma (ainda sem
`init`).

### Snapshot `antes-nvpn`

Antes do primeiro `nvpn init`, como na 904:

```bash
for id in 906 907 908; do ssh root@proxmox qm snapshot $id antes-nvpn; done
```

Confira: `ssh root@proxmox qm listsnapshot 906` (e 907, 908) lista
`antes-nvpn`.

### Montar a rede

Tudo como root, com o config em `/root/.config/nvpn`, como na 904: o
daemon sobe por `nvpn start --daemon`, sem o `nvpn.service`. Por isso, a
cada boot (e depois de voltar a um snapshot), o `start` é de novo à mão.

Em cada VM, use `C=/root/.config/nvpn/config.toml`.

**1. Admin (906).** O `init` cria a rede desligada (`enabled = false`); o
`set --network-id` com o ID que ela recebeu é o que a liga.

```bash
ssh 10.60.0.106
C=/root/.config/nvpn/config.toml
sudo nvpn init --config $C
sudo nvpn set --config $C --node-name lab-nvpn-admin
sudo grep -m1 network_id $C          # o ID da rede do lab, 8 hex
sudo nvpn set --config $C --network-id <ID>
sudo nvpn start --daemon --config $C
sudo nvpn status --config $C | grep -E '^network|tunnel_ip|vpn_status'
```

Confira: `network: <ID>` (não vazio) e `vpn_status: Waiting for
participants`. Sem o `set --network-id`, o `approve` do passo 3 responde
`create or join a network first`.

**2. Membro (907), e depois o alvo (908).** O `join-request` exige o daemon
no ar (sem ele: `the nVPN daemon must be running`).

```bash
ssh 10.60.0.107
C=/root/.config/nvpn/config.toml
sudo nvpn init --config $C
sudo nvpn set --config $C --node-name lab-nvpn-membro
sudo nvpn start --daemon --config $C
sudo nvpn join-request --config $C --no-qr
```

Ele imprime o link `nvpn://join-request/...` e fica esperando. O link
carrega um segredo de pedido: não o cole em issue, PR ou anotação.

**3. Aprovar na admin**, num segundo terminal na 906. Cole o link e termine
com Ctrl-D:

```bash
sudo nvpn join-requests inspect --request-file - --config /root/.config/nvpn/config.toml
sudo nvpn join-requests approve --request-file - --config /root/.config/nvpn/config.toml
```

Confira no `inspect` que o `Name` é o da VM que pediu; o `approve` responde
`Approved; delivery queued`. Na 907, o `join-request` termina com `Join
request accepted.` Repita os passos 2 e 3 para a 908 (`--node-name
lab-nvpn-alvo`).

**4. Conferir.** Em cada VM, `sudo nvpn status --config $C` lista os outros
dois como `✓ ... reachable`, com o IP nvpn deles. Pingue os dois sentidos
de cada par:

```bash
ssh 10.60.0.106 'ping -c3 <IP nvpn da 907>; ping -c3 <IP nvpn da 908>'
ssh 10.60.0.107 'ping -c3 <IP nvpn da 906>; ping -c3 <IP nvpn da 908>'
ssh 10.60.0.108 'ping -c3 <IP nvpn da 906>; ping -c3 <IP nvpn da 907>'
```

Confira: `0% packet loss` nos seis. Os `fips_peers ... other` do status são
nós públicos do mesh FIPS, não aparelhos da rede; o roster é o `peers:`.

### Snapshot `rede-montada`

Com a rede funcionando, nas três:

```bash
for id in 906 907 908; do ssh root@proxmox qm snapshot $id rede-montada; done
```

Confira: `ssh root@proxmox qm listsnapshot 906` lista `antes-nvpn` e,
abaixo dele, `rede-montada`.

### Voltar ao estado bom

Volte **as três juntas**: o roster é assinado e tem `created_at`. Uma VM
voltada sozinha fica com um roster mais velho que o das outras, e o teste
seguinte começa de um estado misturado.

```bash
for id in 906 907 908; do ssh root@proxmox qm rollback $id rede-montada; done
for id in 906 907 908; do ssh root@proxmox qm start $id; done
```

O snapshot é sem RAM: as VMs voltam desligadas e, no boot, sem o daemon do
nvpn. Suba-o em cada uma, a admin primeiro:

```bash
for x in 106 107 108; do ssh 10.60.0.$x 'sudo nvpn start --daemon --config /root/.config/nvpn/config.toml'; done
```

Confira com o `nvpn status` e os pings do passo 4. Para recomeçar a rede do
zero, use `antes-nvpn` no lugar de `rede-montada` e refaça "Montar a rede".
Se as VMs ficaram desligadas tempo bastante para sair da tailnet
(efêmeras), rode o playbook de novo com `--limit nvpn_lab`.

Teste de relógio: depois de mexer na hora de uma VM (`timedatectl
set-ntp false` e `date -s`), o rollback a devolve com o NTP ligado; confira
com `timedatectl` antes do teste seguinte.

### Destruir só a rede do lab

```bash
cd experimentos/nostr-vpn/terraform
terraform plan -destroy -target=module.rede_lab -target=ansible_host.rede_lab
terraform destroy -target=module.rede_lab -target=ansible_host.rede_lab
for x in 106 107 108; do ssh-keygen -R 10.60.0.$x; done
```

Confira no plan: `6 to destroy`, nenhum recurso da 904
(`module.nostr_vpn`, `ansible_host.nostr_vpn`). O `-target` é a exceção
aqui, não o padrão: a rede do lab divide o state com a 904. Os snapshots
vão junto com as VMs. A rede do lab não tem nada fora delas (o admin é a
906), então não sobra peer em nenhum outro aparelho.

## Destruir

```bash
cd experimentos/nostr-vpn/terraform
terraform destroy
ssh-keygen -R 10.60.0.104   # a VM recriada volta no mesmo IP, com host key nova
```

Este `destroy` apaga **as quatro VMs** (904 e a rede do lab, 906–908), os
discos e os snapshots delas. Para tirar só a rede do lab, use a seção
anterior. Os nós somem da tailnet sozinhos (efêmeros) em alguns minutos. No
desktop, remova a 904 da rede nvpn (o peer dela continua lá até você
tirá-lo).
