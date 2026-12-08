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

O roteiro do exercício é seu (Fase 2.3 em diante). Pontos de partida:

1. **Entrar na rede.** Na VM, `nvpn init` e o pedido de entrada
   (join-request) para a rede do desktop; no desktop, a aprovação. Confira:
   os dois lados listam o outro como peer.
2. **Ping.** Do desktop para o IP da VM na rede nvpn, e o contrário.
   Confira com `sudo tcpdump -ni any udp port 51820 or udp port 3478` na
   VM: o tráfego sai pelo NAT da `vmbr2`.
3. **Desempenho.** `iperf3 -s` de um lado, `iperf3 -c <ip nvpn>` do outro.
4. **Conflito com o Tailscale (Fase 2.4).** Compare `ip route`, `ip rule` e
   `nft list ruleset` antes e depois do `nvpn start`, com o Tailscale no ar.

## Destruir

```bash
cd experimentos/nostr-vpn/terraform
terraform destroy
ssh-keygen -R 10.60.0.104   # a VM recriada volta no mesmo IP, com host key nova
```

O `destroy` apaga a VM, os discos e os snapshots dela. O nó some da tailnet
sozinho (efêmero) em alguns minutos. No desktop, remova a VM da rede nvpn
(o peer dela continua lá até você tirá-lo).
