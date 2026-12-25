# aws-base

A base da AWS em etapas, até ter a rede em que um cluster possa subir. Cada
etapa entra aqui quando é feita.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Rede | VPC, sub-redes em duas zonas, rotas, internet gateway, security group | pronta |
| 2. EC2 | máquina com shell pelo Session Manager | pronta |
| 3. IAM role | máquina que lê um bucket sem chave gravada nela | pronta |
| 4. ALB e Auto Scaling | serviço que sobrevive à perda de uma máquina | pronta |
| 5. Quebrar de propósito | o sintoma de cada falha | pronta |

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

## O serviço

```
 internet ──80──> ALB (zonas a e b)
                   │ 8080, só a partir do security group do ALB
          ┌────────┴────────┐
     máquina, zona a   máquina, zona b
          └────────┬────────┘
      Auto Scaling: mantém 2, no máximo 3
```

- **Quem faz o quê:** o ALB só manda tráfego para máquina aprovada no health
  check; o Auto Scaling troca a reprovada. Um tira do ar, o outro repõe.
- **O security group da aplicação cita o do ALB**, e não um IP. A máquina tem
  IP público, mas a 8080 não responde por ele.
- **`health_check_type = "ELB"`:** no padrão, o Auto Scaling só vê se a máquina
  está ligada. Assim, o serviço travado também conta como falha.
- **A máquina é descartável.** O `user_data` do launch template a monta inteira
  no boot. Mudar a receita troca as máquinas, uma por vez, e a nova sobe antes
  de a antiga sair.
- **O máximo é folga, não meta:** a terceira vaga serve à troca. Crescer com a
  carga pediria uma scaling policy, que esta etapa não tem.
- **Em produção**, o ALB atenderia em HTTPS, com a 80 só redirecionando; as
  máquinas iriam na sub-rede privada; e o serviço teria uma role própria, em
  vez de usar a da máquina avulsa.

## Antes

- O `lab-terraform` criado e o perfil `lab` configurado
  ([docs/nuvem.md](../../docs/nuvem.md)), com o alerta de custo ativo.
- **Custo da etapa 1:** nenhum. VPC, sub-rede, rota, internet gateway e
  security group não são cobrados.
- **Custo da etapa 2:** a máquina, o IP público e o disco são cobrados
  enquanto existem. Máquina parada ainda paga o disco: ao terminar, destrua.
- **Custo da etapa 3:** centavos por mês, no máximo: são dois arquivos de texto.
- **Custo da etapa 4:** é a mais cara. O ALB cobra por hora mesmo sem tráfego, e
  somam-se duas máquinas e quatro IPs públicos (um do ALB em cada zona e um por
  máquina). Suba, confira e destrua no mesmo dia.

## Subir

```bash
cd experimentos/aws-base/terraform
tofu init
tofu plan     # do zero: 38 to add; com as etapas 1 a 3 no ar: 11 to add
tofu apply
```

**No primeiro Auto Scaling da conta**, o `apply` pode falhar com `Access denied
when attempting to assume role ... AWSServiceRoleForAutoScaling`. A AWS cria essa
role junto com o grupo, e o IAM leva um tempo para propagá-la. Rode `tofu apply`
de novo: ele recria só o grupo. O `destroy` não apaga a role, então o erro não
se repete.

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
`apply`. Se o botão não abrir nada, o navegador pode ter barrado a aba nova: use
o CloudShell, na barra do console, com `aws ssm start-session --target <id>`. No
shell que abrir:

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

### Serviço

O `apply` leva alguns minutos: ele só termina com as duas máquinas aprovadas
pelo ALB. De dentro de `terraform/`, deixe este laço num terminal:

```bash
url=$(tofu output -raw servico)
while sleep 1; do curl -sf -m 2 "$url" | grep maquina || echo falhou; done
```

As linhas alternam entre duas máquinas, uma em cada zona. Em outro terminal,
encerre uma delas, com o id que aparece no laço:

```bash
aws ec2 terminate-instances --profile lab --instance-ids <id>
```

- Podem aparecer alguns `falhou`, até o ALB parar de mandar tráfego para ela.
- Depois, só a outra máquina responde, e o serviço continua no ar.
- Em poucos minutos, um id novo entra no laço, na zona da que saiu.

O motivo de cada troca, como o Auto Scaling a registrou:

```bash
aws autoscaling describe-scaling-activities --profile lab \
  --auto-scaling-group-name lab-aws-base-servico \
  --query 'Activities[].[StartTime,Description,Cause]' --output json
```

Encerrada na mão, a troca aparece como `EC2 health check`: a máquina sumiu, e
isso o Auto Scaling vê sozinho. O health check do ALB é para a máquina que
continua ligada com o serviço parado.

E a máquina não atende direto. Liste os IPs públicos das duas:

```bash
aws ec2 describe-instances --profile lab \
  --filters Name=tag:Name,Values=lab-aws-base-servico Name=instance-state-name,Values=running \
  --query 'Reservations[].Instances[].[InstanceId,PublicIpAddress]' --output json
```

Com um IP dessa lista no lugar de `IP`, o `curl` termina em timeout. Um IP que
não é de nenhuma máquina também daria timeout, e não provaria nada:

```bash
curl -m 5 http://IP:8080
```

### No fim de tudo

Um segundo `tofu plan` deve responder `No changes`.

## Quebrar de propósito

Cada falha é feita pela CLI, por fora do código, e uma por vez. Antes de cada
uma, escreva o que espera ver: a diferença entre a previsão e o sintoma é o que
ensina.

| O que sai | Cliente | Máquinas no ALB | Auto Scaling | `tofu plan` |
|---|---|---|---|---|
| regra da 8080 | `504` depois de 10 s | `unhealthy`, `Target.Timeout` | troca máquinas boas, sem parar | `1 to add` |
| rota para a internet | timeout, sem código HTTP | `healthy` | nada | `1 to add` |
| IP público da máquina avulsa | não a usa | não está nele | não está nele | `No changes` |

Em todas, os comandos rodam de dentro de `terraform/`, com este laço em outro
terminal. O código `000` é o `curl` dizendo que nenhuma resposta voltou:

```bash
url=$(tofu output -raw servico)
while sleep 2; do echo "$(date +%T) $(curl -s -o /dev/null -m 15 -w '%{http_code} %{time_total}s' "$url")"; done
```

O que o ALB acha das máquinas:

```bash
aws elbv2 describe-target-health --profile lab \
  --target-group-arn "$(echo aws_lb_target_group.servico.arn | tofu console | tr -d '"')" \
  --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State,TargetHealth.Reason]' --output text
```

### A regra do security group

```bash
aws ec2 revoke-security-group-ingress --profile lab \
  --group-id "$(echo aws_security_group.servico.id | tofu console | tr -d '"')" \
  --security-group-rule-ids "$(echo aws_vpc_security_group_ingress_rule.servico_alb.id | tofu console | tr -d '"')"
```

- **`504`, e não `503`:** com todas as máquinas reprovadas, o ALB manda tráfego
  para todas assim mesmo e desiste em 10 s. O `503` é de quando não há máquina
  registrada.
- **O Auto Scaling conserta máquina, não configuração.** A nova nasce atrás da
  mesma regra que falta, e ele a troca de novo. Várias máquinas com
  `Target.Timeout` ao mesmo tempo apontam para o que elas têm em comum.
- **Timeout é pacote descartado.** Serviço parado numa máquina alcançável recusa
  a conexão na hora.

Conserto: `tofu apply`.

### A rota para a internet

```bash
aws ec2 delete-route --profile lab --destination-cidr-block 0.0.0.0/0 \
  --route-table-id "$(aws ec2 describe-route-tables --profile lab \
    --filters Name=tag:Name,Values=lab-aws-base-publica \
    --query 'RouteTables[0].RouteTableId' --output text)"
```

- **O site some, e a AWS vê tudo saudável.** O health check usa a rota local da
  VPC, que continua lá. Só um monitor de fora percebe esta falha.
- **Um código HTTP, mesmo de erro, prova que se chegou ao ALB.** Sem código, o
  problema está antes dele ou no caminho de volta.

Conserto: `tofu apply`.

### O IP público

Com uma sessão do Session Manager aberta na `lab-aws-base-maquina`:

```bash
aws ec2 modify-network-interface-attribute --profile lab --no-associate-public-ip-address \
  --network-interface-id "$(echo aws_instance.maquina.primary_network_interface_id | tofu console | tr -d '"')"
```

- **O shell congela**, com a rota e o security group intactos. O Session Manager
  atende num endereço público, e o internet gateway só traduz quem tem IP
  público. O caminho por dentro da AWS existe, mas com VPC endpoints.
- **`No changes` não quer dizer que nada mudou.** O IP vem do padrão da
  sub-rede, e não do código, e o OpenTofu só acusa o que o código declara.

Conserto, que o `apply` não faz: o mesmo comando com
`--associate-public-ip-address`. O shell volta sozinho, e o IP é outro.

## Destruir

```bash
tofu destroy
```

Confira que não sobrou nada (a resposta de cada um é `[]`):

```bash
aws elbv2 describe-load-balancers --profile lab --query 'LoadBalancers[?LoadBalancerName==`lab-aws-base`].LoadBalancerName' --output json
aws autoscaling describe-auto-scaling-groups --profile lab --query 'AutoScalingGroups[?AutoScalingGroupName==`lab-aws-base-servico`].AutoScalingGroupName' --output json
aws ec2 describe-volumes --profile lab --filters Name=tag:env,Values=lab --query 'Volumes[].VolumeId' --output json
aws ec2 describe-vpcs --profile lab --filters Name=tag:env,Values=lab --query 'Vpcs[].VpcId' --output json
aws s3api list-buckets --profile lab --query 'Buckets[?starts_with(Name, `lab-aws-base-`)].Name' --output json
```
