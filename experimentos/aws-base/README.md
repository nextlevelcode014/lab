# aws-base

A base da AWS em etapas, até ter a rede em que um cluster possa subir. Cada
etapa entra aqui quando é feita.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Rede | VPC, sub-redes em duas zonas, rotas, internet gateway, security group | pronta |
| 2. EC2 | máquina com shell pelo Session Manager | pronta |
| 3. IAM role | máquina que lê um bucket sem chave gravada nela | pronta |
| 4. ALB e Auto Scaling | serviço que sobrevive à perda de uma máquina | a fazer |
| 5. Quebrar de propósito | o sintoma de cada falha | a fazer |

## A rede

```
                     internet
                        │
                 internet gateway
                        │  0.0.0.0/0
┌─ VPC 10.70.0.0/16 ────┼───────────────────────────────┐
│              tabela "publica"                         │
│            ┌──────────┴──────────┐                    │
│   ┌─ zona a ───────┐    ┌─ zona b ───────┐            │
│   │ pública        │    │ pública        │            │
│   │ 10.70.0.0/24   │    │ 10.70.1.0/24   │            │
│   │ privada        │    │ privada        │            │
│   │ 10.70.10.0/24  │    │ 10.70.11.0/24  │            │
│   └────────────────┘    └────────────────┘            │
│              tabela "privada": só a rota local        │
└───────────────────────────────────────────────────────┘
```

- **Pública ou privada é só a rota.** A sub-rede pública está associada a uma
  tabela com `0.0.0.0/0` para o internet gateway; a privada, a uma sem essa
  rota. Nenhum outro atributo decide isso.
- **Duas zonas**, porque uma zona pode parar inteira, e o ALB exige pelo menos
  duas.
- **Sem NAT gateway:** ele cobra por hora mesmo parado. As máquinas ficam na
  sub-rede pública, com o security group sem nenhuma entrada. Em produção,
  elas iriam na privada, com saída por NAT ou por VPC endpoints, e só o ALB
  ficaria na pública.
- **O security group padrão da VPC fica vazio.** Ele nasce liberando tudo
  entre quem o usa, e é onde cai a máquina criada sem indicar outro.

A rede é o módulo [`aws-rede`](../../modules/aws-rede), para outro experimento
criar a sua com o mesmo código e state próprio.

## A máquina

```
 você (console) ──HTTPS──> Session Manager <──HTTPS── agente na EC2
                               (AWS)          443, a máquina é que liga
```

- **Nenhuma porta aberta e nenhuma chave SSH.** O agente da máquina abre a
  conexão para a AWS, e o shell volta por ela. Quem entra é decidido pelo IAM,
  e o começo e o fim de cada sessão ficam no CloudTrail.
- **Quatro condições, todas necessárias:** agente na imagem, role com as ações
  do Session Manager, saída na 443 e caminho até a AWS (rota e IP público).
- **A role não é uma chave.** A máquina pega no metadata service uma credencial
  temporária, que a AWS renova sozinha. Nada fica gravado no disco.
- **DNS funciona sem regra de saída:** o security group não filtra o resolvedor
  da VPC.
- **Em produção**, a máquina iria na sub-rede privada, e o conteúdo das sessões
  iria para um log.

## A role

```
                                       policy da role  teto (lab-boundary)
 máquina ──lê────> lab-aws-base-dados  permite         permite               → lê
         ──lê────> lab-aws-base-outro  não cita        permite               → negado
         ──grava─> lab-aws-base-dados  não cita        permite               → negado
```

- **O acesso é a interseção.** O teto alcança todo `lab-*`; a policy pede um
  bucket só. Vale o que os dois permitem.
- **Dois níveis no S3:** `ListBucket` é no bucket, `GetObject` é no objeto
  (`bucket/*`).
- **A permissão muda com a máquina ligada.** A role é avaliada a cada chamada:
  não precisa reiniciar nem recriar nada.
- **Em produção**, um gateway endpoint levaria o tráfego do S3 por dentro da
  AWS, sem depender do internet gateway. Ele não é cobrado.

## Antes

- O `lab-terraform` criado e o perfil `lab` configurado
  ([docs/nuvem.md](../../docs/nuvem.md)), com o alerta de custo ativo.
- **Custo da etapa 1:** nenhum. VPC, sub-rede, rota, internet gateway e
  security group não são cobrados.
- **Custo da etapa 2:** a máquina, o IP público e o disco são cobrados
  enquanto existem. Máquina parada ainda paga o disco: ao terminar, destrua.
- **Custo da etapa 3:** centavos por mês, no máximo: são dois arquivos de texto.

## Subir

```bash
cd experimentos/aws-base/terraform
tofu init
tofu plan     # do zero: 27 to add; com as etapas 1 e 2 no ar: 7 to add
tofu apply
```

## Conferir

### Rede

As rotas de cada tabela, como a AWS as vê:

```bash
aws ec2 describe-route-tables --profile lab \
  --filters Name=tag:experimento,Values=aws-base \
  --query 'RouteTables[].{tabela:Tags[?Key==`Name`]|[0].Value,rotas:Routes[].[DestinationCidrBlock,GatewayId],subredes:length(Associations)}' \
  --output json
```

- `lab-aws-base-publica`: duas rotas, `10.70.0.0/16` para `local` e
  `0.0.0.0/0` para um `igw-...`, com duas sub-redes.
- `lab-aws-base-privada`: só a rota `local`, com duas sub-redes.

### Máquina

No console, como o usuário admin, porque o `lab-terraform` não pode abrir
sessão: **EC2 → Instances → `lab-aws-base-maquina` → Connect → Session
Manager → Connect**. O agente leva um ou dois minutos para aparecer depois do
`apply`. No shell que abrir:

```bash
whoami                        # ssm-user
cloud-init status --wait      # status: done
rpm -q htop                   # o user_data rodou e a saída na 443 funciona
sudo ss -tnp | grep ssm       # as conexões partem da máquina, para a 443
curl -s -o /dev/null -w '%{http_code}\n' http://169.254.169.254/latest/meta-data/
                              # 401: o metadata exige token
```

E a entrada continua fechada (a resposta é `[]`):

```bash
aws ec2 describe-security-groups --profile lab \
  --filters Name=group-name,Values=lab-aws-base-maquina \
  --query 'SecurityGroups[].IpPermissions[]' --output json
```

### Role

No shell da máquina, pelo Session Manager:

```bash
aws sts get-caller-identity --query Arn --output text   # ...:assumed-role/lab-aws-base-maquina/i-...
aws configure list                                      # access_key com o tipo iam-role: nada gravado
conta=$(aws sts get-caller-identity --query Account --output text)
aws s3 ls s3://lab-aws-base-dados-$conta                # mostra ola.txt
aws s3 cp s3://lab-aws-base-dados-$conta/ola.txt -      # ola do bucket dados
```

E o que deve falhar, com `AccessDenied`:

```bash
aws s3 ls s3://lab-aws-base-outro-$conta                # outro bucket
echo x | aws s3 cp - s3://lab-aws-base-dados-$conta/x   # gravar no que ela só lê
```

### No fim de tudo

Um segundo `tofu plan` deve responder `No changes`.

## Destruir

```bash
tofu destroy
```

Confira que não sobrou nada (a resposta de cada um é `[]`):

```bash
aws ec2 describe-volumes --profile lab --filters Name=tag:env,Values=lab --query 'Volumes[].VolumeId' --output json
aws ec2 describe-vpcs --profile lab --filters Name=tag:env,Values=lab --query 'Vpcs[].VpcId' --output json
aws s3api list-buckets --profile lab --query 'Buckets[?starts_with(Name, `lab-aws-base-`)].Name' --output json
```
