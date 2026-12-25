# k3s

Um cluster k3s em três máquinas EC2: 1 server e 2 agents. Por enquanto sobem as
máquinas e o acesso a elas; instalar o k3s é o próximo passo.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Nós | rede, três máquinas e o SSH por dentro do Session Manager | pronta |
| 2. Cluster | k3s instalado pelo Ansible | a fazer |
| 3. Serviço | uma aplicação publicada com Helm | a fazer |

## Os nós

```
┌─ VPC, uma zona ─────────────────────────────────┐
│                  server                         │
│                 /      \    6443/tcp  API       │
│                /        \   8472/udp  pods      │
│          agent-1 ────── agent-2                 │
│                             10250/tcp kubelet   │
└─────────────────────────────────────────────────┘
   entrada de fora: nenhuma      saída: só 443
```

- **As três portas abrem só entre os nós**, na entrada e na saída. A regra cita
  o próprio security group, e não uma lista de IPs.
- **Sem a 8472, tudo parece bem.** Os nós ficam `Ready` e os pods, `Running`,
  porque nenhum dos dois estados testa a rede entre pods. O sintoma é timeout em
  parte das conexões, as que caem num pod de outra máquina.
- **Uma zona só**, porque um volume EBS não muda de zona. Em produção seriam
  três zonas, com um server em cada.
- **Sem `user_data`:** ele fica legível no metadata service. O token que junta
  os agents ao cluster vai pelo Ansible.

## O acesso

```
 ansible ──> ssh ──> aws ssm ──443──> Session Manager <──443── agente na EC2
              │                                                    │
              └────── a sessão SSH, cifrada, passa por dentro ─────┴─> porta 22
```

- **A porta 22 não abre para ninguém.** O agente da máquina liga para a AWS, e
  entrega os bytes à porta 22 por dentro dela mesma.
- **Duas travas:** o IAM decide quem abre o túnel; a chave SSH, quem entra. O
  `lab-terraform` só abre o túnel, e não o shell comum do Session Manager, que
  não pede chave.
- **O endereço é o id da instância.** O IP público pode mudar sem quebrar nada.
- **O que se perde:** o conteúdo da sessão não vai para o log da AWS, porque
  para ela são bytes cifrados. O CloudTrail registra só quem abriu e quando.

## Antes de subir

1. O `bootstrap/aws.sh` atualizado, no CloudShell, seguido de
   `bash aws.sh conferir` ([docs/nuvem.md](../../docs/nuvem.md)): é ele que
   libera o túnel. Exige o admin, que o lab não tem.
2. O `session-manager-plugin` na sua máquina, que o `aws ssm start-session`
   chama ([instalação](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)).
   Confira:

   ```bash
   session-manager-plugin    # ... is installed successfully
   ```
3. A chave pública no `terraform.tfvars`, com a privada no agente SSH:

   ```bash
   cd experimentos/k3s/terraform
   cp terraform.tfvars.example terraform.tfvars    # e cole a sua chave pública
   ssh-add -l                                      # a chave aparece na lista
   ```

## Subir

```bash
cd experimentos/k3s/terraform
tofu init
tofu plan
tofu apply
```

São três `t4g.small` com disco e IP público, cobradas enquanto existirem:
destrua ao terminar.

## Conferir

O agente leva um ou dois minutos para aparecer depois do `apply`. De dentro de
`ansible/`:

```bash
ansible all -m ping         # três SUCCESS
ansible all -a 'nproc'      # 2 em cada
```

O `ping` prova que entra quem pode. Falta o outro lado: o shell sem chave deve
dar `AccessDeniedException`:

```bash
aws ssm start-session --profile lab \
  --target "$(tofu -chdir=../terraform output -json nos | jq -r .server)"
```

E nenhuma regra aceita endereço de fora (a resposta é `[]`):

```bash
aws ec2 describe-security-groups --profile lab \
  --filters Name=group-name,Values=lab-k3s-no \
  --query 'SecurityGroups[].IpPermissions[].IpRanges[]' --output json
```

Um segundo `tofu plan` deve responder `No changes`.

## Destruir

```bash
cd experimentos/k3s/terraform
tofu destroy
```

Confira que não sobrou nada (a resposta de cada um é `[]`):

```bash
aws ec2 describe-instances --profile lab --filters Name=tag:experimento,Values=k3s Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId' --output json
aws ec2 describe-volumes --profile lab --filters Name=tag:env,Values=lab --query 'Volumes[].VolumeId' --output json
aws ec2 describe-vpcs --profile lab --filters Name=tag:experimento,Values=k3s --query 'Vpcs[].VpcId' --output json
```
