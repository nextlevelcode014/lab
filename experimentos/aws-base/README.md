# aws-base

A base da AWS em etapas, até ter a rede em que um cluster possa subir. Cada
etapa entra aqui quando é feita.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Rede | VPC, sub-redes em duas zonas, rotas, internet gateway, security group | pronta |
| 2. EC2 | máquina com shell pelo Session Manager | a fazer |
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

## Antes

- O `lab-terraform` criado e o perfil `lab` configurado
  ([docs/nuvem.md](../../docs/nuvem.md)), com o alerta de custo ativo.
- **Custo da etapa 1:** nenhum. VPC, sub-rede, rota, internet gateway e
  security group não são cobrados. IP público é, e só existe quando há
  máquina.

## Subir

```bash
cd experimentos/aws-base/terraform
tofu init
tofu plan     # 16 to add, 0 to change, 0 to destroy
tofu apply
```

## Conferir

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

Um segundo `tofu plan` deve responder `No changes`.

## Destruir

```bash
tofu destroy
```

Confira que não sobrou nada (a resposta é `[]`):

```bash
aws ec2 describe-vpcs --profile lab --filters Name=tag:env,Values=lab --query 'Vpcs[].VpcId' --output json
```
