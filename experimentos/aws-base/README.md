# aws-base

A base da AWS em etapas, até ter a rede em que um cluster possa subir. Cada
etapa entra aqui quando é feita.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Rede | VPC, sub-redes em duas zonas, rotas, internet gateway, security group | pronta |
| 2. EC2 | máquina com shell pelo Session Manager | pronta |
| 3. IAM role | máquina que lê um bucket sem chave gravada nela | a fazer |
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

## Antes

- O `lab-terraform` criado e o perfil `lab` configurado
  ([docs/nuvem.md](../../docs/nuvem.md)), com o alerta de custo ativo.
- **Custo da etapa 1:** nenhum. VPC, sub-rede, rota, internet gateway e
  security group não são cobrados.
- **Custo da etapa 2:** a máquina, o IP público e o disco são cobrados
  enquanto existem. Máquina parada ainda paga o disco: ao terminar, destrua.

## Subir

```bash
cd experimentos/aws-base/terraform
tofu init
tofu plan     # do zero: 20 to add; com a etapa 1 no ar: 4 to add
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

Um segundo `tofu plan` deve responder `No changes`.

## Destruir

```bash
tofu destroy
```

Confira que não sobrou nada (a resposta de cada um é `[]`):

```bash
aws ec2 describe-volumes --profile lab --filters Name=tag:env,Values=lab --query 'Volumes[].VolumeId' --output json
aws ec2 describe-vpcs --profile lab --filters Name=tag:env,Values=lab --query 'Vpcs[].VpcId' --output json
```
