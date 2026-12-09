# VM, não LXC: o nvpn cria a interface pelo /dev/net/tun, que LXC só ganha
# com flag que exige root@pam. O nvpn e as ferramentas de rede são leves:
# 2 GB e 20 GB sobram.
module "nostr_vpn" {
  source = "../../../modules/proxmox-vm"

  name           = "lab-nostr-vpn"
  vm_id          = 904
  node_name      = var.node_name
  tags           = ["nostr-vpn"]
  cores          = 2
  memory_mb      = 2048
  disk_gb        = 20
  ssh_public_key = var.ssh_public_key
}

# Inventário do Ansible: o plugin cloud.terraform lê este recurso do state.
resource "ansible_host" "nostr_vpn" {
  name   = "lab-nostr-vpn"
  groups = ["nostr_vpn"]
  variables = {
    ansible_host = module.nostr_vpn.ipv4
    ansible_user = "lab"
  }
}

# Rede nvpn só do lab, para testes destrutivos (relógio, remoção, roster
# forjado, subnet route, exit node) sem tocar na rede real do desktop, da
# qual a 904 é membro. A 905 é do experimento observabilidade: estas vão
# de 906 a 908. 768 MB em vez dos 2 GB da 904: o Proxmox tinha só 3,3 GB
# livres, e o nvpn com o Ubuntu cloud cabe nisso.
locals {
  rede_lab = {
    "lab-nvpn-admin"  = { vm_id = 906, papel = "admin" }
    "lab-nvpn-membro" = { vm_id = 907, papel = "membro" }
    "lab-nvpn-alvo"   = { vm_id = 908, papel = "alvo" }
  }
}

module "rede_lab" {
  source   = "../../../modules/proxmox-vm"
  for_each = local.rede_lab

  name           = each.key
  vm_id          = each.value.vm_id
  node_name      = var.node_name
  tags           = ["nostr-vpn", "nvpn-lab"]
  cores          = 2
  memory_mb      = 768
  disk_gb        = 20
  ssh_public_key = var.ssh_public_key
}

# Grupo próprio (nvpn_lab), fora do nostr_vpn: rodar o playbook com
# --limit nvpn_lab não encosta na 904.
resource "ansible_host" "rede_lab" {
  for_each = local.rede_lab

  name   = each.key
  groups = ["nvpn_lab"]
  variables = {
    ansible_host = module.rede_lab[each.key].ipv4
    ansible_user = "lab"
    lab_vm_id    = tostring(each.value.vm_id)
    nvpn_papel   = each.value.papel
  }
}
