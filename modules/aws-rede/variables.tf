variable "nome" {
  type        = string
  description = "Prefixo da tag Name de cada recurso, igual ao nome do experimento"
}

# 10.60.0.0/24 é a rede do lab no Proxmox (vmbr2): faixas diferentes deixam
# aberta a opção de ligar as duas um dia, porque redes que se sobrepõem não
# se roteiam.
variable "cidr" {
  type        = string
  default     = "10.70.0.0/16"
  description = "Faixa da VPC, um /16: cada sub-rede tira dela um /24"

  validation {
    condition     = can(cidrhost(var.cidr, 0)) && endswith(var.cidr, "/16")
    error_message = "A faixa da VPC precisa ser um /16 válido, como 10.70.0.0/16."
  }
}

variable "zonas" {
  type        = number
  default     = 2
  description = "Em quantas zonas de disponibilidade criar o par de sub-redes"

  validation {
    condition     = var.zonas >= 1 && var.zonas <= 3
    error_message = "Use de 1 a 3 zonas (o ALB exige pelo menos 2)."
  }
}
