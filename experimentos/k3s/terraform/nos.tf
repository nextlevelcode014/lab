locals {
  # Um server só: se ele cair, os pods seguem, mas nada é corrigido até ele
  # voltar. Em produção seriam três, para o banco de estado ter maioria.
  nos = {
    server  = "server"
    agent-1 = "agent"
    agent-2 = "agent"
  }
}

data "aws_caller_identity" "atual" {}

# Amazon Linux 2023: já traz o agente do Session Manager e o servidor SSH.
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

resource "aws_key_pair" "lab" {
  key_name   = "lab-k3s"
  public_key = var.ssh_public_key
}

resource "aws_iam_role" "no" {
  name                 = "lab-k3s-no"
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

# Só o canal do Session Manager, por onde o SSH passa.
resource "aws_iam_role_policy" "session_manager" {
  name = "session-manager"
  role = aws_iam_role.no.name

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

resource "aws_iam_instance_profile" "no" {
  name = "lab-k3s-no"
  path = "/lab/"
  role = aws_iam_role.no.name
}

resource "aws_instance" "no" {
  for_each = local.nos

  ami                    = data.aws_ami.al2023.id
  instance_type          = "t4g.small" # 2 vCPUs e 2 GB, o mínimo do server
  subnet_id              = one(values(module.rede.subnets_publicas))
  vpc_security_group_ids = [aws_security_group.no.id]
  iam_instance_profile   = aws_iam_instance_profile.no.name
  key_name               = aws_key_pair.lab.key_name

  # Sem user_data: ele fica legível no metadata service, e o token que junta
  # os agents ao cluster não pode passar por ali. Quem instala é o Ansible.

  # Com 1 salto, o pod não alcança a credencial da máquina.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  # A família T4g nasce "unlimited": CPU alta por muito tempo vira cobrança
  # extra. Em "standard", ela só fica lenta.
  credit_specification {
    cpu_credits = "standard"
  }

  tags = { Name = "lab-k3s-${each.key}" }

  # Sem rota, saída ou permissão no primeiro boot, o agente demora a aparecer.
  depends_on = [
    module.rede,
    aws_vpc_security_group_egress_rule.https,
    aws_iam_role_policy.session_manager,
  ]

  # Imagem nova da Amazon não recria o cluster num apply qualquer.
  lifecycle {
    ignore_changes = [ami]
  }
}

# O endereço é o id da instância, e não um IP: é ele que o túnel recebe.
resource "ansible_host" "no" {
  for_each = local.nos

  name   = "lab-k3s-${each.key}"
  groups = ["k3s_cluster", each.value] # os nomes que o k3s-ansible espera
  variables = {
    ansible_host = aws_instance.no[each.key].id
    ansible_user = "ec2-user"
    ip_privado   = aws_instance.no[each.key].private_ip # por onde os agents acham o server
  }
}
