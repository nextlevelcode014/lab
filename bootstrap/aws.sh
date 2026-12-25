#!/usr/bin/env bash
# Cria, uma vez por conta, o usuário IAM do lab (docs/nuvem.md). Rode no AWS
# CloudShell logado como admin: criar usuário e policy exige IAM de admin, que
# o próprio lab não tem, de propósito. Pode rodar de novo: atualiza as policies.
#
#   bash aws.sh            cria ou atualiza
#   bash aws.sh conferir   pergunta ao simulador do IAM se as travas valem
#
# O que sai daqui:
#   - lab-boundary: teto de todo usuário e de toda role que o Terraform do lab
#     criar. Só buckets lab-*, o canal do Session Manager e discos EBS, para o
#     driver do Kubernetes. Mesmo que o
#     Terraform escreva "Action": "*", o que vale é a interseção com este teto.
#     O teto não concede nada: a policy da role ainda precisa pedir.
#   - lab-terraform: o usuário do Terraform do lab. Mexe em buckets lab-*, em
#     rede, EC2, ALB e Auto Scaling de uma região só, abre o túnel SSH até as
#     máquinas com env=lab, e cria usuários e roles
#     em /lab/, mas só se anexar o lab-boundary; sem isso ele poderia criar um
#     admin e usar a chave dele, ou entregar a role de admin a uma máquina sua.
set -euo pipefail

regiao=eu-central-1
conta=$(aws sts get-caller-identity --query Account --output text)
boundary="arn:aws:iam::${conta}:policy/lab/lab-boundary"

boundary_doc=$(cat <<'EOF'
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "BucketsDoLab",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"],
      "Resource": "arn:aws:s3:::lab-*"
    },
    {
      "Sid": "ObjetosDoLab",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
      "Resource": "arn:aws:s3:::lab-*/*"
    },
    {
      "Sid": "SessionManager",
      "Effect": "Allow",
      "Action": [
        "ssm:UpdateInstanceInformation",
        "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel"
      ],
      "Resource": "*"
    },
    {
      "Sid": "VerDiscosEMaquinas",
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeAvailabilityZones", "ec2:DescribeInstances", "ec2:DescribeInstanceTypes",
        "ec2:DescribeVolumes", "ec2:DescribeVolumesModifications", "ec2:DescribeVolumeStatus"
      ],
      "Resource": "*"
    },
    {
      "Sid": "DiscosEBS",
      "Effect": "Allow",
      "Action": [
        "ec2:CreateVolume", "ec2:DeleteVolume",
        "ec2:AttachVolume", "ec2:DetachVolume", "ec2:CreateTags"
      ],
      "Resource": "arn:aws:ec2:eu-central-1:*:volume/*"
    },
    {
      "Sid": "LigarDiscoNaMaquina",
      "Effect": "Allow",
      "Action": ["ec2:AttachVolume", "ec2:DetachVolume"],
      "Resource": "arn:aws:ec2:eu-central-1:*:instance/*"
    },
    {
      "Sid": "CifrarDiscosPeloEC2",
      "Effect": "Allow",
      "Action": ["kms:CreateGrant", "kms:Decrypt", "kms:DescribeKey", "kms:GenerateDataKeyWithoutPlaintext"],
      "Resource": "*",
      "Condition": {"StringEquals": {"kms:ViaService": "ec2.eu-central-1.amazonaws.com"}}
    }
  ]
}
EOF
)

# RedeEComputacao libera por região, sem filtrar por tag: boa parte das ações
# de rede não aceita condição de tag. Só serve porque a conta é do lab; numa
# conta dividida, o lab alcançaria as máquinas dos outros.
#
# EntregarRoleSoDoLabAoEC2 é a outra metade do teto. Sem o limite no Resource,
# o lab-terraform ligaria a uma máquina uma role que já existe e é mais forte.
#
# TunelSSHSoNasMaquinasDoLab abre só o documento do túnel SSH, que ainda pede a
# chave. O SessionDocumentAccessCheck é o que torna isso verdade: sem ele, um
# start-session sem documento cai no shell padrão, que não pede chave nenhuma.
terraform_doc=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "BucketsDoLab",
      "Effect": "Allow",
      "Action": "s3:*",
      "Resource": ["arn:aws:s3:::lab-*", "arn:aws:s3:::lab-*/*"]
    },
    {
      "Sid": "UsuariosDoLabSoComBoundary",
      "Effect": "Allow",
      "Action": [
        "iam:CreateUser", "iam:PutUserPermissionsBoundary",
        "iam:PutUserPolicy", "iam:DeleteUserPolicy",
        "iam:AttachUserPolicy", "iam:DetachUserPolicy"
      ],
      "Resource": "arn:aws:iam::${conta}:user/lab/*",
      "Condition": {"StringEquals": {"iam:PermissionsBoundary": "${boundary}"}}
    },
    {
      "Sid": "UsuariosDoLab",
      "Effect": "Allow",
      "Action": [
        "iam:GetUser", "iam:DeleteUser", "iam:TagUser", "iam:UntagUser", "iam:ListUserTags",
        "iam:GetUserPolicy", "iam:ListUserPolicies", "iam:ListAttachedUserPolicies", "iam:ListGroupsForUser",
        "iam:CreateAccessKey", "iam:DeleteAccessKey", "iam:UpdateAccessKey", "iam:ListAccessKeys",
        "iam:ListSSHPublicKeys", "iam:ListServiceSpecificCredentials", "iam:ListSigningCertificates",
        "iam:ListMFADevices", "iam:GetLoginProfile"
      ],
      "Resource": "arn:aws:iam::${conta}:user/lab/*"
    },
    {
      "Sid": "RolesDoLabSoComBoundary",
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole", "iam:PutRolePermissionsBoundary", "iam:UpdateAssumeRolePolicy",
        "iam:PutRolePolicy", "iam:DeleteRolePolicy",
        "iam:AttachRolePolicy", "iam:DetachRolePolicy"
      ],
      "Resource": "arn:aws:iam::${conta}:role/lab/*",
      "Condition": {"StringEquals": {"iam:PermissionsBoundary": "${boundary}"}}
    },
    {
      "Sid": "RolesDoLab",
      "Effect": "Allow",
      "Action": [
        "iam:GetRole", "iam:DeleteRole", "iam:UpdateRole", "iam:TagRole", "iam:UntagRole", "iam:ListRoleTags",
        "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole"
      ],
      "Resource": "arn:aws:iam::${conta}:role/lab/*"
    },
    {
      "Sid": "InstanceProfilesDoLab",
      "Effect": "Allow",
      "Action": [
        "iam:CreateInstanceProfile", "iam:DeleteInstanceProfile", "iam:GetInstanceProfile",
        "iam:AddRoleToInstanceProfile", "iam:RemoveRoleFromInstanceProfile",
        "iam:TagInstanceProfile", "iam:UntagInstanceProfile", "iam:ListInstanceProfileTags"
      ],
      "Resource": "arn:aws:iam::${conta}:instance-profile/lab/*"
    },
    {
      "Sid": "EntregarRoleSoDoLabAoEC2",
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:aws:iam::${conta}:role/lab/*",
      "Condition": {"StringEquals": {"iam:PassedToService": "ec2.amazonaws.com"}}
    },
    {
      "Sid": "RolesInternasDoALBEDoAutoScaling",
      "Effect": "Allow",
      "Action": "iam:CreateServiceLinkedRole",
      "Resource": "arn:aws:iam::${conta}:role/aws-service-role/*",
      "Condition": {"StringEquals": {"iam:AWSServiceName": ["elasticloadbalancing.amazonaws.com", "autoscaling.amazonaws.com"]}}
    },
    {
      "Sid": "RedeEComputacao",
      "Effect": "Allow",
      "Action": ["ec2:*", "elasticloadbalancing:*", "autoscaling:*"],
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:RequestedRegion": "${regiao}"}}
    },
    {
      "Sid": "TunelSSHSoNasMaquinasDoLab",
      "Effect": "Allow",
      "Action": "ssm:StartSession",
      "Resource": "arn:aws:ec2:${regiao}:${conta}:instance/*",
      "Condition": {
        "StringEquals": {"ssm:resourceTag/env": "lab"},
        "BoolIfExists": {"ssm:SessionDocumentAccessCheck": "true"}
      }
    },
    {
      "Sid": "DocumentoDoTunelSSH",
      "Effect": "Allow",
      "Action": "ssm:StartSession",
      "Resource": "arn:aws:ssm:*:*:document/AWS-StartSSHSession"
    },
    {
      "Sid": "SoAsPropriasSessoes",
      "Effect": "Allow",
      "Action": ["ssmmessages:OpenDataChannel", "ssm:ResumeSession", "ssm:TerminateSession"],
      "Resource": "arn:aws:ssm:*:*:session/*",
      "Condition": {"StringEquals": {"ssm:resourceTag/aws:ssmmessages:session-id": "\${aws:userid}"}}
    },
    {
      "Sid": "SoInstanciaPequena",
      "Effect": "Deny",
      "Action": "ec2:RunInstances",
      "Resource": "arn:aws:ec2:*:*:instance/*",
      "Condition": {"StringNotEquals": {"ec2:InstanceType": ["t3.micro", "t3.small", "t4g.micro", "t4g.small"]}}
    },
    {
      "Sid": "NuncaReservarCapacidade",
      "Effect": "Deny",
      "Action": ["ec2:Purchase*", "ec2:AllocateHosts", "ec2:CreateCapacityReservation*"],
      "Resource": "*"
    },
    {
      "Sid": "NuncaTirarOuMudarOTeto",
      "Effect": "Deny",
      "Action": [
        "iam:DeleteUserPermissionsBoundary", "iam:DeleteRolePermissionsBoundary",
        "iam:CreatePolicyVersion", "iam:DeletePolicyVersion", "iam:SetDefaultPolicyVersion", "iam:DeletePolicy"
      ],
      "Resource": "*"
    }
  ]
}
EOF
)

# simula <allowed|negado> <descrição> <ação> <recurso> [chave=valor ...]
simula() {
  local espera=$1 descricao=$2 acao=$3 recurso=$4 decisao par
  shift 4
  local contexto=()
  for par in "$@"; do
    contexto+=("ContextKeyName=${par%%=*},ContextKeyValues=${par#*=},ContextKeyType=string")
  done
  decisao=$(aws iam simulate-principal-policy \
    --policy-source-arn "arn:aws:iam::${conta}:user/lab-terraform" \
    --action-names "$acao" --resource-arns "$recurso" \
    ${contexto[@]:+--context-entries "${contexto[@]}"} \
    --query 'EvaluationResults[0].EvalDecision' --output text)
  # implicitDeny (ninguém liberou) e explicitDeny (um Deny barrou) dão no mesmo.
  case $decisao in *Deny) decisao=negado ;; esac
  if [ "$decisao" = "$espera" ]; then
    echo "ok     $descricao: $decisao"
  else
    echo "FALHA  $descricao: esperado $espera, veio $decisao"
    falhas=$((falhas + 1))
  fi
}

conferir() {
  falhas=0
  local role="arn:aws:iam::${conta}:role/lab/teste"
  local instancia="arn:aws:ec2:${regiao}:${conta}:instance/i-0123456789abcdef0"
  simula allowed "criar role com o teto" iam:CreateRole "$role" "iam:PermissionsBoundary=${boundary}"
  simula negado "criar role sem o teto" iam:CreateRole "$role"
  simula negado "tirar o teto de uma role" iam:DeleteRolePermissionsBoundary "$role" "iam:PermissionsBoundary=${boundary}"
  simula allowed "entregar role do lab ao EC2" iam:PassRole "$role" iam:PassedToService=ec2.amazonaws.com
  simula negado "entregar role de fora do lab" iam:PassRole "arn:aws:iam::${conta}:role/admin" iam:PassedToService=ec2.amazonaws.com
  simula allowed "ligar t3.micro" ec2:RunInstances "$instancia" "aws:RequestedRegion=${regiao}" ec2:InstanceType=t3.micro
  simula negado "ligar m5.large" ec2:RunInstances "$instancia" "aws:RequestedRegion=${regiao}" ec2:InstanceType=m5.large
  simula negado "criar VPC em outra região" ec2:CreateVpc "arn:aws:ec2:us-east-1:${conta}:vpc/vpc-0123456789abcdef0" aws:RequestedRegion=us-east-1
  simula allowed "abrir túnel até máquina do lab" ssm:StartSession "$instancia" ssm:resourceTag/env=lab
  simula negado "abrir túnel até máquina sem a tag" ssm:StartSession "$instancia"
  simula negado "abrir shell sem chave SSH" ssm:StartSession "arn:aws:ssm:${regiao}:${conta}:document/SSM-SessionManagerRunShell"
  if [ "$falhas" != 0 ]; then
    echo "$falhas conferência(s) falharam"
    return 1
  fi
}

case ${1:-} in
  "") ;;
  conferir) conferir; exit ;;
  *) echo "uso: bash aws.sh [conferir]" >&2; exit 2 ;;
esac

# Cria a policy gerenciada em /lab/, ou põe uma versão nova como a que vale.
grava_policy() {
  local nome=$1 doc=$2 arn v
  arn="arn:aws:iam::${conta}:policy/lab/${nome}"
  if aws iam get-policy --policy-arn "$arn" >/dev/null 2>&1; then
    # Uma policy gerenciada guarda até 5 versões: apaga as antigas antes.
    for v in $(aws iam list-policy-versions --policy-arn "$arn" \
        --query 'Versions[?!IsDefaultVersion].VersionId' --output text); do
      aws iam delete-policy-version --policy-arn "$arn" --version-id "$v"
    done
    aws iam create-policy-version --policy-arn "$arn" \
      --policy-document "$doc" --set-as-default >/dev/null
    echo "policy $nome atualizada"
  else
    aws iam create-policy --path /lab/ --policy-name "$nome" \
      --policy-document "$doc" --tags Key=env,Value=lab >/dev/null
    echo "policy $nome criada"
  fi
}

grava_policy lab-boundary "$boundary_doc"
grava_policy lab-terraform "$terraform_doc"

# Fora de /lab/ de propósito: as permissões dele valem para user/lab/*, e ele
# não pode alcançar a si mesmo (criar chave nova, se apagar).
if ! aws iam get-user --user-name lab-terraform >/dev/null 2>&1; then
  aws iam create-user --user-name lab-terraform --tags Key=env,Value=lab >/dev/null
  echo "usuário lab-terraform criado"
fi
# Gerenciada, e não inline: as inline de um usuário somam no máximo 2.048
# caracteres, e uma gerenciada vai a 6.144. Anexar de novo não muda nada.
aws iam attach-user-policy --user-name lab-terraform \
  --policy-arn "arn:aws:iam::${conta}:policy/lab/lab-terraform"
echo "policy do lab-terraform anexada"
# A inline de antes sai só depois de a gerenciada estar anexada.
if aws iam get-user-policy --user-name lab-terraform --policy-name lab-terraform >/dev/null 2>&1; then
  aws iam delete-user-policy --user-name lab-terraform --policy-name lab-terraform
  echo "policy inline antiga removida"
fi

if [ "$(aws iam list-access-keys --user-name lab-terraform --query 'length(AccessKeyMetadata)')" = 0 ]; then
  echo
  echo "Chave do lab-terraform (aparece só agora; vai para o 'aws configure --profile lab'):"
  aws iam create-access-key --user-name lab-terraform \
    --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text
fi
