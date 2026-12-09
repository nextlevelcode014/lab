output "ip" {
  value = module.nostr_vpn.ipv4
}

output "rede_lab" {
  description = "VMs da rede nvpn só do lab: nome => IP na vmbr2"
  value       = { for nome, vm in module.rede_lab : nome => vm.ipv4 }
}
