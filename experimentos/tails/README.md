# Tails no Proxmox

O experimento usa a VM `lab-tails` (904, 2 vCPUs, 4 GiB de RAM) para
iniciar o Tails pela ISO oficial e testar a conexão ao Tor a partir da
bridge isolada `vmbr2`. O sistema roda em modo live, sem disco virtual,
cloud-init ou armazenamento persistente. A configuração da rede é feita
pelo console a cada boot, por isso este experimento usa apenas Terraform.

O host e o hipervisor têm acesso à sessão da VM. Use apenas dados fictícios
no ensaio. [Tails em máquinas virtuais](https://tails.net/doc/advanced_topics/virtualization/).

## 1. Conferir o host e enviar a ISO

O pool `lab`, o token `lab@pve!terraform` e o isolamento da `vmbr2`
precisam estar configurados conforme o
[guia do Proxmox](../../docs/proxmox.md). No nó de destino, confirme que
o VMID 904 está livre no cluster, que a bridge tem a rede do lab e que o
storage `local` aceita ISOs:

```bash
ssh root@proxmox 'pvesh get /cluster/nextid --vmid 904 &&
  ip -br addr show vmbr2 &&
  iptables -S LAB-FORWARD && iptables -S LAB-INPUT &&
  iptables -S FORWARD && iptables -S INPUT &&
  iptables -t nat -S POSTROUTING &&
  pvesm list local --content iso'
```

O primeiro comando deve aceitar o ID 904, a bridge deve listar
`10.60.0.1/24` e o último comando deve listar o catálogo de ISOs.
Confira os saltos para `LAB-FORWARD` e `LAB-INPUT` no início das chains,
os bloqueios à LAN, à tailnet e ao host, e o `MASQUERADE` da rede do lab
para a internet. Se houver conflito de VMID ou faltar isolamento, pare
antes de subir a VM.

No computador local, baixe e verifique o arquivo com o verificador da
[página oficial de download da ISO](https://tails.net/install/download-iso/).
No diretório do download, substitua `VERSAO` no comando abaixo pelo
componente de versão do nome do arquivo. Se o arquivo já constar no
catálogo, compare os hashes antes de reutilizá-lo.

```bash
iso='tails-amd64-VERSAO.iso'
sha256sum "$iso"
ssh root@proxmox "test ! -e /var/lib/vz/template/iso/$iso" && \
  scp "$iso" "root@proxmox:/var/lib/vz/template/iso/$iso"
ssh root@proxmox "sha256sum /var/lib/vz/template/iso/$iso && pvesm list local --content iso"
```

Os hashes local e remoto devem coincidir, e o catálogo deve mostrar
`local:iso/$iso` com o nome real. O envio é manual porque a conferência da
imagem ocorre antes de ela entrar no host e o Terraform só referencia a
ISO já presente no storage.

## 2. Criar a VM

Na raiz do repositório:

```bash
cd experimentos/tails/terraform
(umask 077; cp -n terraform.tfvars.example terraform.tfvars)
```

Preencha `terraform.tfvars` com o nome exato da ISO e o token do lab.
Use a URL que corresponde ao certificado TLS do Proxmox. Com uma CA
privada, indique a CA já verificada em `SSL_CERT_FILE`.

```bash
terraform init
terraform plan -out=tails.tfplan
terraform show tails.tfplan
```

No primeiro plano, confira que só a VM 904 será criada, com pool `lab`,
bridge `vmbr2` e a ISO em `ide2`. Depois da revisão e da autorização para
criar e iniciar a VM:

```bash
terraform apply tails.tfplan
ssh root@proxmox 'qm status 904 && qm config 904'
```

Confira `status: running`, o boot em `ide2` e a interface em `vmbr2`.

## 3. Conferir o boot e a conexão ao Tor

1. Abra **Console** da VM 904 no Proxmox, selecione **Tails** no menu de
   boot e inicie a sessão na tela de boas-vindas.
2. Em **Configurações → Rede → Com fio → IPv4**, selecione o método
   manual. Preencha endereço `10.60.0.104`, máscara `255.255.255.0`,
   gateway `10.60.0.1`. Salve e reconecte a interface. A `vmbr2` do lab
   usa IP fixo e a sessão live perde a configuração no desligamento.
3. No terminal da VM, rode `ip -4 -brief address` e `ip -4 route`.
   Confira o endereço `10.60.0.104/24` na interface e a rota padrão via
   `10.60.0.1`.
4. Abra **Tor Connection**, conecte e acesse `https://check.torproject.org/`
   no **Tor Browser**. O teste passa quando a página confirma a conexão ao
   Tor.

## 4. Destruir a VM

Em `experimentos/tails/terraform`, prepare e confira o plano de destruição:

```bash
terraform plan -destroy -out=tails-destroy.tfplan
terraform show tails-destroy.tfplan
```

Confirme que o plano remove apenas `lab-tails` (904). Após autorizar a
remoção:

```bash
terraform apply tails-destroy.tfplan
terraform state list
ssh root@proxmox 'pvesh get /cluster/nextid --vmid 904'
```

A lista do state deve estar vazia e o cluster deve aceitar o VMID 904.
A ISO fica no catálogo do storage `local` para reutilização.
