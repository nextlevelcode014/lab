# Uma zona só: um volume EBS não muda de zona, e o tráfego entre zonas é
# cobrado. Em produção seriam três, com um server em cada.
module "rede" {
  source = "../../../modules/aws-rede"
  nome   = "lab-k3s"
  zonas  = 1
}

locals {
  # O que um nó precisa alcançar no outro.
  portas_entre_nos = {
    api     = { protocolo = "tcp", porta = 6443, para = "API do cluster" }
    vxlan   = { protocolo = "udp", porta = 8472, para = "Rede dos pods, VXLAN do flannel" }
    kubelet = { protocolo = "tcp", porta = 10250, para = "Kubelet: metricas, logs e exec" }
  }
}

# Nenhuma entrada de fora, nem a 22 nem a 6443: o SSH chega por dentro do
# Session Manager, e a API, por dentro do SSH.
resource "aws_security_group" "no" {
  name        = "lab-k3s-no"
  description = "No do k3s: entrada so de outro no, saida em HTTPS e para outro no"
  vpc_id      = module.rede.vpc_id

  tags = { Name = "lab-k3s-no" }
}

# A regra cita o próprio grupo: vale para quem o usa, sem listar IP.
resource "aws_vpc_security_group_ingress_rule" "entre_nos" {
  for_each = local.portas_entre_nos

  security_group_id            = aws_security_group.no.id
  description                  = each.value.para
  ip_protocol                  = each.value.protocolo
  from_port                    = each.value.porta
  to_port                      = each.value.porta
  referenced_security_group_id = aws_security_group.no.id
}

# A saída também é fechada, então cada porta precisa das duas pontas.
resource "aws_vpc_security_group_egress_rule" "entre_nos" {
  for_each = local.portas_entre_nos

  security_group_id            = aws_security_group.no.id
  description                  = each.value.para
  ip_protocol                  = each.value.protocolo
  from_port                    = each.value.porta
  to_port                      = each.value.porta
  referenced_security_group_id = aws_security_group.no.id
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.no.id
  description       = "Session Manager, pacotes e imagens"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}
