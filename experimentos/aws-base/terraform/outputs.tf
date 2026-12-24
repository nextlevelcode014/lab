output "vpc_id" {
  value = module.rede.vpc_id
}

output "subnets_publicas" {
  value = module.rede.subnets_publicas
}

output "subnets_privadas" {
  value = module.rede.subnets_privadas
}

output "security_group_maquina" {
  value = aws_security_group.maquina.id
}

output "maquina" {
  value = aws_instance.maquina.id
}

output "servico" {
  value = "http://${aws_lb.servico.dns_name}"
}
