variable "proxmox_endpoint" {
  type        = string
  description = "URL HTTPS da API do Proxmox com certificado confiável"

  validation {
    condition     = startswith(var.proxmox_endpoint, "https://")
    error_message = "Use a URL HTTPS da API do Proxmox."
  }
}

variable "proxmox_api_token" {
  type        = string
  sensitive   = true
  description = "Token lab@pve!terraform=<segredo>"

  validation {
    condition     = can(regex("^lab@pve!terraform=[^[:space:]=]+$", var.proxmox_api_token))
    error_message = "Use o token completo lab@pve!terraform=<segredo>."
  }
}

variable "node_name" {
  type    = string
  default = "proxmox"
}

variable "tails_iso" {
  type        = string
  description = "Nome da ISO oficial do Tails no storage local"

  validation {
    condition     = can(regex("^tails-amd64-[0-9][a-zA-Z0-9.-]*\\.iso$", var.tails_iso))
    error_message = "Use apenas o nome do arquivo tails-amd64-<versão>.iso."
  }
}
