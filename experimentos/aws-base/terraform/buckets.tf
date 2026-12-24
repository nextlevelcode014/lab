# Dois buckets iguais, e a role da máquina só alcança o "dados". O teto deixa
# passar os dois (lab-*): quem separa um do outro é a policy da role.
locals {
  # Nome de bucket é global na AWS; o número da conta o torna único.
  buckets = {
    for nome in ["dados", "outro"] : nome => "lab-aws-base-${nome}-${data.aws_caller_identity.atual.account_id}"
  }
}

resource "aws_s3_bucket" "este" {
  for_each = local.buckets

  bucket        = each.value
  force_destroy = true # lab: o destroy apaga junto o que houver dentro
}

resource "aws_s3_bucket_public_access_block" "este" {
  for_each = local.buckets

  bucket                  = aws_s3_bucket.este[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_object" "ola" {
  for_each = local.buckets

  bucket  = aws_s3_bucket.este[each.key].id
  key     = "ola.txt"
  content = "ola do bucket ${each.key}\n"
}

# Listar é ação no bucket; ler é ação no objeto (/*). Trocar um pelo outro é o
# erro clássico: a policy é aceita e o acesso continua negado.
resource "aws_iam_role_policy" "ler_dados" {
  name = "ler-dados"
  role = aws_iam_role.maquina.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.este["dados"].arn
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.este["dados"].arn}/*"
      },
    ]
  })
}
