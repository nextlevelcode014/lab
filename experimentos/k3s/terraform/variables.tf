variable "ssh_public_key" {
  type        = string
  description = "Chave pública do ec2-user; a privada é a segunda metade do acesso, depois do IAM"

  validation {
    condition     = startswith(var.ssh_public_key, "ssh-ed25519 ") || startswith(var.ssh_public_key, "ssh-rsa ")
    error_message = "Cole a chave pública (ssh-ed25519 ... ou ssh-rsa ...), os tipos que a EC2 aceita."
  }
}
