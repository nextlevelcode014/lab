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

# Uma role por papel: só o server mexe em discos. Um agent tomado não os alcança.
resource "aws_iam_role" "no" {
  for_each = toset(values(local.nos))

  name                 = "lab-k3s-${each.key}"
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

# O canal do Session Manager, por onde o SSH passa. Os agents só têm isto.
resource "aws_iam_role_policy" "session_manager" {
  for_each = aws_iam_role.no

  name = "session-manager"
  role = each.value.name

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

# A policy que a AWS mantém para o driver de EBS: ele só muda e apaga os discos
# com a tag que ele mesmo põe. O teto do lab ainda corta o que sobra nela.
resource "aws_iam_role_policy_attachment" "discos" {
  role       = aws_iam_role.no["server"].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEBSCSIDriverPolicyV2"
}

# Os discos são cifrados, com a chave padrão da conta para EBS. O ViaService só
# aceita o uso que passa pelo EC2.
resource "aws_iam_role_policy" "discos_cifrados" {
  name = "discos-cifrados"
  role = aws_iam_role.no["server"].name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["kms:CreateGrant", "kms:Decrypt", "kms:DescribeKey", "kms:GenerateDataKeyWithoutPlaintext"]
      Resource = "*"
      Condition = {
        StringEquals               = { "kms:ViaService" = "ec2.eu-central-1.amazonaws.com" }
        "ForAnyValue:StringEquals" = { "kms:ResourceAliases" = "alias/aws/ebs" }
      }
    }]
  })
}

resource "aws_iam_instance_profile" "no" {
  for_each = aws_iam_role.no

  name = each.value.name
  path = "/lab/"
  role = each.value.name
}

resource "aws_instance" "no" {
  for_each = local.nos

  ami                    = data.aws_ami.al2023.id
  instance_type          = "t4g.small" # 2 vCPUs e 2 GB, o mínimo do server
  subnet_id              = one(values(module.rede.subnets_publicas))
  vpc_security_group_ids = [aws_security_group.no.id]
  iam_instance_profile   = aws_iam_instance_profile.no[each.value].name
  key_name               = aws_key_pair.lab.key_name

  # Sem user_data: ele fica legível no metadata service, e o token que junta
  # os agents ao cluster não pode passar por ali. Quem instala é o Ansible.

  # Com 1 salto, o pod não alcança a credencial da máquina. A exceção é o pod
  # que usa a rede dela, como o driver de EBS.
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
