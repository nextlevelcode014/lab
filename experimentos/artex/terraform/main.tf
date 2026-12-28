# A stack do ARTEX numa VM só: painel, Postgres, runner, um worker por tarefa
# e o alvo. O modelo roda fora (sandbox na nuvem), então a RAM é só da stack;
# 4 GB é um ponto de partida, a conferir com `docker stats`. O disco é para as
# imagens.
module "artex" {
  source = "../../../modules/proxmox-vm"

  name           = "lab-artex"
  vm_id          = 909
  node_name      = var.node_name
  tags           = ["artex"]
  cores          = 2
  memory_mb      = 4096
  disk_gb        = 30
  ssh_public_key = var.ssh_public_key
}

# Inventário do Ansible: o plugin cloud.terraform lê este recurso do state.
resource "ansible_host" "artex" {
  name   = "lab-artex"
  groups = ["artex"]
  variables = {
    ansible_host = module.artex.ipv4
    ansible_user = "lab"
  }
}
