# AdGuard, dnscrypt-proxy e Unbound são leves. A memória é para o build das
# duas imagens.
module "dns_anonimo" {
  source = "../../../modules/proxmox-vm"

  name           = "lab-dns-anonimo"
  vm_id          = 910
  node_name      = var.node_name
  tags           = ["dns-anonimo"]
  cores          = 2
  memory_mb      = 2048
  disk_gb        = 15
  ssh_public_key = var.ssh_public_key
}

# Inventário do Ansible: o plugin cloud.terraform lê este recurso do state.
resource "ansible_host" "dns_anonimo" {
  name   = "lab-dns-anonimo"
  groups = ["dns_anonimo"]
  variables = {
    ansible_host = module.dns_anonimo.ipv4
    ansible_user = "lab"
  }
}
