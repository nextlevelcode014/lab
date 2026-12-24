data "aws_caller_identity" "atual" {}

# Amazon Linux 2023: já traz o agente do Session Manager, e os pacotes vêm por
# HTTPS, a única saída do security group. O apt do Ubuntu usa a porta 80.
data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*"]
  }

  filter {
    name   = "architecture"
    values = ["arm64"]
  }
}

# A identidade da máquina. A trust policy (assume_role_policy) diz quem pode
# vestir a role: só o serviço EC2. Sem o teto, o lab-terraform nem a cria.
resource "aws_iam_role" "maquina" {
  name                 = "lab-aws-base-maquina"
  path                 = "/lab/"
  permissions_boundary = "arn:aws:iam::${data.aws_caller_identity.atual.account_id}:policy/lab/lab-boundary"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

# Só o que o agente precisa para abrir o canal com a AWS. A policy pronta,
# AmazonSSMManagedInstanceCore, também lê todo parâmetro do Parameter Store,
# que é onde muita gente guarda segredo.
resource "aws_iam_role_policy" "session_manager" {
  name = "session-manager"
  role = aws_iam_role.maquina.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "ssm:UpdateInstanceInformation",
        "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel",
      ]
      Resource = "*"
    }]
  })
}

# A EC2 não recebe a role direto, e sim este invólucro com ela dentro.
resource "aws_iam_instance_profile" "maquina" {
  name = "lab-aws-base-maquina"
  path = "/lab/"
  role = aws_iam_role.maquina.name
}

resource "aws_instance" "maquina" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = "t4g.micro"
  subnet_id              = values(module.rede.subnets_publicas)[0]
  vpc_security_group_ids = [aws_security_group.maquina.id]
  iam_instance_profile   = aws_iam_instance_profile.maquina.name

  # Roda como root, só no primeiro boot. Por isso, mudar o script troca a
  # máquina em vez de editá-la.
  user_data                   = <<-EOT
    #!/bin/bash
    dnf install -y htop
  EOT
  user_data_replace_on_change = true

  # As credenciais da role saem do metadata service. Exigir token (IMDSv2)
  # impede que uma falha de SSRF na aplicação as leia com um GET simples, e o
  # limite de 1 salto as deixa fora do alcance de um container em bridge.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 8
    encrypted   = true
  }

  # A família T4g nasce "unlimited": CPU alta por muito tempo vira cobrança
  # extra. Em "standard", ela só fica lenta.
  credit_specification {
    cpu_credits = "standard"
  }

  tags = { Name = "lab-aws-base-maquina" }

  # O primeiro boot já precisa da rota, da saída e da permissão.
  depends_on = [
    module.rede,
    aws_vpc_security_group_egress_rule.https,
    aws_iam_role_policy.session_manager,
  ]

  # Imagem nova da Amazon não recria a máquina num apply qualquer. Para
  # atualizar: tofu apply -replace=aws_instance.maquina
  lifecycle {
    ignore_changes = [ami]
  }
}
