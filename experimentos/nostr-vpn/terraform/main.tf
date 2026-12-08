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
