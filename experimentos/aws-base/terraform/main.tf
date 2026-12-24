module "rede" {
  source = "../../../modules/aws-rede"
  nome   = "lab-aws-base"
}

# Para as máquinas das próximas etapas. Sem regra de entrada, nada de fora
# abre conexão com elas, nem com IP público: o shell vem pelo Session Manager,
# em que é o agente da máquina que liga para a AWS, na 443.
resource "aws_security_group" "maquina" {
  name        = "lab-aws-base-maquina"
  description = "Maquina do lab: nenhuma entrada, saida so em HTTPS"
  vpc_id      = module.rede.vpc_id

  tags = { Name = "lab-aws-base-maquina" }
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.maquina.id
  description       = "Session Manager, pacotes e S3"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}
