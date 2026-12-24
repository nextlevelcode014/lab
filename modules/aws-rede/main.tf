# Uma VPC com um par de sub-redes, pública e privada, em cada zona. O que
# separa uma da outra é só a tabela de rotas; o nome não muda nada.

data "aws_availability_zones" "disponiveis" {
  state = "available"

  # Fora as Local Zones, que a conta precisa habilitar e não têm todo serviço.
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  # Zona => número. A chave é o nome da zona, e não a posição numa lista:
  # assim, mudar a quantidade de zonas não recria as sub-redes que ficam.
  zonas = {
    for i, zona in slice(sort(data.aws_availability_zones.disponiveis.names), 0, var.zonas) : zona => i
  }
}

resource "aws_vpc" "esta" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = var.nome }
}

# Toda VPC nasce com um security group padrão que libera tudo entre quem o
# usa, e é nele que cai a máquina criada sem indicar outro. Declarado sem
# regra nenhuma, ele fica vazio: esquecer o security group não abre nada.
resource "aws_default_security_group" "vazio" {
  vpc_id = aws_vpc.esta.id

  tags = { Name = "${var.nome}-padrao-vazio" }
}

resource "aws_internet_gateway" "este" {
  vpc_id = aws_vpc.esta.id

  tags = { Name = var.nome }
}

# Públicas: x.x.0.0/24, x.x.1.0/24...
resource "aws_subnet" "publica" {
  for_each = local.zonas

  vpc_id                  = aws_vpc.esta.id
  availability_zone       = each.key
  cidr_block              = cidrsubnet(var.cidr, 8, each.value)
  map_public_ip_on_launch = true

  tags = { Name = "${var.nome}-publica-${each.key}" }
}

# Privadas: x.x.10.0/24, x.x.11.0/24...
resource "aws_subnet" "privada" {
  for_each = local.zonas

  vpc_id            = aws_vpc.esta.id
  availability_zone = each.key
  cidr_block        = cidrsubnet(var.cidr, 8, 10 + each.value)

  tags = { Name = "${var.nome}-privada-${each.key}" }
}

resource "aws_route_table" "publica" {
  vpc_id = aws_vpc.esta.id

  tags = { Name = "${var.nome}-publica" }
}

# É esta linha que torna pública a sub-rede: o que não é da VPC sai pelo
# internet gateway.
resource "aws_route" "internet" {
  route_table_id         = aws_route_table.publica.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.este.id
}

# Sem rota para fora: só existe a "local", que a AWS põe em toda tabela. Um
# NAT gateway daria saída, mas cobra por hora mesmo parado.
resource "aws_route_table" "privada" {
  vpc_id = aws_vpc.esta.id

  tags = { Name = "${var.nome}-privada" }
}

# Sub-rede sem associação usa a tabela principal da VPC. Associar também as
# privadas deixa escrito no código para onde elas vão.
resource "aws_route_table_association" "publica" {
  for_each = aws_subnet.publica

  subnet_id      = each.value.id
  route_table_id = aws_route_table.publica.id
}

resource "aws_route_table_association" "privada" {
  for_each = aws_subnet.privada

  subnet_id      = each.value.id
  route_table_id = aws_route_table.privada.id
}
