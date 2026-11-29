# Prometheus, Grafana e as apps de teste cabem folgados em 4 GB. O disco é
# para o TSDB do Prometheus: 15 dias de séries de três alvos ficam em poucas
# centenas de MB; os 20 GB são margem para medir o crescimento (etapa 1 do
# plano de observabilidade do infra).
module "observabilidade" {
  source = "../../../modules/proxmox-vm"

  name           = "lab-observabilidade"
  vm_id          = 905
  node_name      = var.node_name
  tags           = ["observabilidade"]
  cores          = 2
  memory_mb      = 4096
  disk_gb        = 20
  ssh_public_key = var.ssh_public_key
}

# Inventário do Ansible: o plugin cloud.terraform lê este recurso do state.
resource "ansible_host" "observabilidade" {
  name   = "lab-observabilidade"
  groups = ["observabilidade"]
  variables = {
    ansible_host = module.observabilidade.ipv4
    ansible_user = "lab"
  }
}
