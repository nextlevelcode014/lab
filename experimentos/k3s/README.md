# k3s

Um cluster k3s em três máquinas EC2: 1 server e 2 agents. Publicar um serviço
com Helm é o próximo passo.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Nós | rede, três máquinas e o SSH por dentro do Session Manager | pronta |
| 2. Cluster | k3s instalado pelo [k3s-ansible](https://github.com/k3s-io/k3s-ansible) | pronta |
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

## O cluster

Quem instala é a coleção do próprio projeto k3s, a `k3s.orchestration`. Aqui
ficam só as escolhas, em `ansible/group_vars/`, e a versão dela, presa a um
commit em `ansible/collections/requirements.yml`.

```
 group_vars ──> k3s.orchestration.site ──┬─> prepara todos os nós
                                         ├─> server: instala e liga
                                         └─> agents: entram com o token
```

- **Os agents têm um token só deles.** Por padrão, a coleção lhes entrega o do
  server, que dá controle total do cluster. O deles só deixa uma máquina entrar.
  Ele nasce na primeira rodada, em `.private/`, fora do git.
- **O que esse token não faz:** o do server traz o hash do certificado, com que
  o agent confere com quem fala. O nosso é só a senha, e o agent confia em quem
  responde no IP do server. Aqui, só outro nó alcança essa porta.
- **O que a coleção não fixa:** ela baixa o instalador de `get.k3s.io` sem
  conferir a soma. Vir do projeto oficial dá confiança na origem, não no
  conteúdo. A versão do k3s é fixa, e o binário, o instalador confere contra a
  release. Para o lab basta; em produção mais rígida, use o `airgap_dir` da
  coleção, com o `k3s-install.sh` e o binário já conferidos dentro dele.
- **`secrets-encryption`:** um Secret do Kubernetes é só base64. Com esta opção,
  ele fica cifrado no banco. A chave mora no mesmo disco, então isso protege uma
  cópia do banco, e não a máquina tomada.
- **O que vem junto no k3s:** Traefik (Ingress), ServiceLB, `local-path`
  (volumes no disco do nó), CoreDNS e metrics-server.
- **O `kubectl` roda no server**, como `k3s kubectl`.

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
4. A coleção, e a biblioteca `netaddr` do Python, que ela usa (no Arch,
   `sudo pacman -S python-netaddr`; ela precisa estar no mesmo Python do
   Ansible):

   ```bash
   cd experimentos/k3s/ansible
   ansible-galaxy collection install -r collections/requirements.yml
   ansible localhost -m debug -a "msg={{ '10.0.0.1' | ansible.utils.ipwrap }}"    # 10.0.0.1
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

Depois, o cluster. De dentro de `experimentos/k3s/ansible`, sem `--limit`,
porque os agents dependem do que o server gera:

```bash
ansible-playbook k3s.orchestration.site
```

- **Não use `--diff`:** ele mostraria o token na tela.
- **Um erro vermelho em `Check whether kubectl is installed`**, seguido de
  `...ignoring`, só diz que a sua máquina não tem `kubectl`.
- **Com `kubectl` na sua máquina**, a coleção grava a credencial de admin em
  `~/.kube/lab-k3s.yaml`, legível por outros usuários: rode
  `chmod 600 ~/.kube/lab-k3s.yaml`.
- **Uma segunda rodada nunca dá `changed=0`:** a coleção marca o instalador como
  mudança toda vez. O que ela garante é não reiniciar o k3s se nada mudou.

Para atualizar o k3s, troque o `k3s_version` e rode o mesmo comando. Com mais de
um server, some `-e k3s_server_serial=1`, para trocarem um por vez.

## Conferir

### O acesso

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

### O cluster

De dentro de `ansible/`:

```bash
ansible server -b -a 'k3s kubectl get nodes -o wide'    # três Ready
ansible server -b -a 'k3s kubectl get pods -A'          # Running ou Completed
ansible server -b -a 'k3s secrets-encrypt status'       # Enabled
```

### A rede entre os pods

`Ready` não prova esta parte. Suba três cópias de um site que responde o próprio
nome, com um Service na frente:

```bash
ansible server -b -a 'k3s kubectl create deployment site --image=traefik/whoami:v1.11 --replicas=3'
ansible server -b -a 'k3s kubectl expose deployment site --port=80'
ansible server -b -a 'k3s kubectl get pods -l app=site -o wide'
ansible server -b -a 'k3s kubectl get service site'
```

Com o `CLUSTER-IP` do último no lugar de `IP`, chame o site de cada nó:

```bash
ansible all -m shell -a 'for i in $(seq 12); do curl -s -m 2 http://IP | grep Hostname || echo TIMEOUT; done | sort | uniq -c'
```

De todo nó aparecem os três pods, e nenhum `TIMEOUT`. Para ver o exercício da
8472, tire a regra e repita:

```bash
aws ec2 revoke-security-group-ingress --profile lab \
  --group-id "$(echo aws_security_group.no.id | tofu -chdir=../terraform console | tr -d '"')" \
  --security-group-rule-ids "$(echo 'aws_vpc_security_group_ingress_rule.entre_nos["vxlan"].id' | tofu -chdir=../terraform console | tr -d '"')"
```

Cada nó passa a alcançar só o pod que mora nele, e o resto dá `TIMEOUT`, com
`get nodes` ainda em `Ready`. Conserto: `tofu -chdir=../terraform apply`.

No fim, apague o site:

```bash
ansible server -b -a 'k3s kubectl delete deployment,service site'
```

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

Na sua máquina sobram `.private/`, com o token, e o `~/.kube/lab-k3s.yaml`, se
ele foi criado. Sem o cluster, nenhum dos dois serve para nada.
