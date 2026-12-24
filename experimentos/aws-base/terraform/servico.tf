# Um serviço HTTP que sobrevive à perda de uma máquina: o ALB recebe o
# tráfego, e o Auto Scaling mantém duas máquinas atrás dele, uma por zona.

data "aws_default_tags" "atual" {}

resource "aws_security_group" "alb" {
  name        = "lab-aws-base-alb"
  description = "ALB do lab: entrada em HTTP, saida so para o servico"
  vpc_id      = module.rede.vpc_id

  tags = { Name = "lab-aws-base-alb" }
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  description       = "HTTP da internet"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "alb_servico" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Requisicoes e health check"
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
  referenced_security_group_id = aws_security_group.servico.id
}

resource "aws_security_group" "servico" {
  name        = "lab-aws-base-servico"
  description = "Servico do lab: entrada so do ALB, saida so em HTTPS"
  vpc_id      = module.rede.vpc_id

  tags = { Name = "lab-aws-base-servico" }
}

# A origem é um security group, e não uma faixa de IP: os endereços do ALB
# mudam sozinhos. Direto no IP público da máquina, a 8080 não responde.
resource "aws_vpc_security_group_ingress_rule" "servico_alb" {
  security_group_id            = aws_security_group.servico.id
  description                  = "So o ALB"
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
  referenced_security_group_id = aws_security_group.alb.id
}

resource "aws_vpc_security_group_egress_rule" "servico_https" {
  security_group_id = aws_security_group.servico.id
  description       = "Session Manager e S3"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_lb" "servico" {
  name                       = "lab-aws-base"
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb.id]
  subnets                    = values(module.rede.subnets_publicas)
  drop_invalid_header_fields = true

  # Um ALB com endereço público exige a rota para o internet gateway.
  depends_on = [module.rede]
}

resource "aws_lb_target_group" "servico" {
  name     = "lab-aws-base"
  vpc_id   = module.rede.vpc_id
  protocol = "HTTP"
  port     = 8080

  # Tempo para terminar as requisições em curso antes de soltar a máquina. O
  # padrão, 300 s, só faria o destroy demorar.
  deregistration_delay = 30

  # Duas falhas seguidas: a máquina quebrada sai do ar em uns 20 s.
  health_check {
    path                = "/"
    interval            = 10
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.servico.arn
  protocol          = "HTTP"
  port              = 80

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.servico.arn
  }
}

# A receita de cada máquina do grupo. Ninguém entra numa delas para arrumar:
# muda-se a receita, e o grupo troca as máquinas.
resource "aws_launch_template" "servico" {
  name                   = "lab-aws-base-servico"
  image_id               = data.aws_ami.al2023.id
  instance_type          = "t4g.micro"
  vpc_security_group_ids = [aws_security_group.servico.id]
  update_default_version = true

  # A mesma role da máquina avulsa: shell e leitura do bucket "dados".
  iam_instance_profile {
    name = aws_iam_instance_profile.maquina.name
  }

  # Se algo falhar, o serviço não sobe, o health check reprova a máquina e o
  # grupo a troca. O log fica em /var/log/cloud-init-output.log.
  user_data = base64encode(<<-EOT
    #!/bin/bash
    set -euo pipefail

    imds=http://169.254.169.254/latest
    token=$(curl -sfX PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' $imds/api/token)
    meta() { curl -sf -H "X-aws-ec2-metadata-token: $token" "$imds/meta-data/$1"; }

    mkdir -p /srv/www
    aws s3 cp s3://${aws_s3_bucket.este["dados"].id}/ola.txt /srv/www/index.html
    id=$(meta instance-id)
    zona=$(meta placement/availability-zone)
    echo "maquina $id em $zona" >> /srv/www/index.html

    cat > /etc/systemd/system/servico.service <<'UNIT'
    [Unit]
    After=network-online.target
    Wants=network-online.target

    [Service]
    DynamicUser=yes
    ExecStart=/usr/bin/python3 -m http.server 8080 --directory /srv/www
    Restart=always

    [Install]
    WantedBy=multi-user.target
    UNIT
    systemctl enable --now servico
  EOT
  )

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_type = "gp3"
      volume_size = 8
      encrypted   = true
    }
  }

  credit_specification {
    cpu_credits = "standard"
  }

  # Quem cria estas máquinas é o Auto Scaling, e não o provider: o
  # default_tags não chega nelas sozinho.
  dynamic "tag_specifications" {
    for_each = ["instance", "volume"]

    content {
      resource_type = tag_specifications.value
      tags          = merge(data.aws_default_tags.atual.tags, { Name = "lab-aws-base-servico" })
    }
  }

  # Como na máquina avulsa, imagem nova não troca nada num apply qualquer.
  lifecycle {
    ignore_changes = [image_id]
  }
}

resource "aws_autoscaling_group" "servico" {
  name                = "lab-aws-base-servico"
  vpc_zone_identifier = values(module.rede.subnets_publicas)
  target_group_arns   = [aws_lb_target_group.servico.arn]

  min_size         = 2
  desired_capacity = 2
  max_size         = 3

  # O padrão, "EC2", só vê se a máquina está ligada. Com "ELB", o serviço
  # travado numa máquina saudável também conta como falha.
  health_check_type         = "ELB"
  health_check_grace_period = 120

  # O apply só termina com as duas máquinas aprovadas pelo ALB.
  min_elb_capacity = 2

  launch_template {
    id      = aws_launch_template.servico.id
    version = aws_launch_template.servico.latest_version
  }

  # Receita nova: sobe a terceira máquina antes de derrubar uma das duas.
  instance_refresh {
    strategy = "Rolling"

    preferences {
      min_healthy_percentage = 100
      max_healthy_percentage = 150
    }
  }

  # O Auto Scaling também não recebe o default_tags. As máquinas já levam as
  # tags do launch template.
  dynamic "tag" {
    for_each = data.aws_default_tags.atual.tags

    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = false
    }
  }

  # O primeiro boot já precisa da rota, da saída, da role e do arquivo; e o
  # health check, do listener e das regras entre o ALB e a máquina.
  depends_on = [
    module.rede,
    aws_lb_listener.http,
    aws_vpc_security_group_ingress_rule.servico_alb,
    aws_vpc_security_group_egress_rule.alb_servico,
    aws_vpc_security_group_egress_rule.servico_https,
    aws_iam_role_policy.session_manager,
    aws_iam_role_policy.ler_dados,
    aws_s3_object.ola,
  ]
}
