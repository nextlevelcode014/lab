output "vpc_id" {
  value = aws_vpc.esta.id
}

# Zona => id: quem consome escolhe a zona pelo nome.
output "subnets_publicas" {
  value = { for zona, s in aws_subnet.publica : zona => s.id }
}

output "subnets_privadas" {
  value = { for zona, s in aws_subnet.privada : zona => s.id }
}
