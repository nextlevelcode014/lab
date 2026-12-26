# k3s

Um cluster k3s em três máquinas EC2, 1 server e 2 agents, com dois serviços
publicados por Helm: o SearXNG, que não guarda nada, e o Forgejo, que guarda. Em
cada passo você instala uma peça e a testa antes de seguir.

| Passo | O que você faz | O que ele mostra |
|---|---|---|
| [0. Preparar](#0-preparar) | uma vez só | |
| [1. Criar as máquinas](#1-criar-as-máquinas) | `tofu apply` | SSH sem nenhuma porta aberta |
| [2. Instalar o cluster](#2-instalar-o-cluster) | `ansible-playbook` | a rede entre os pods |
| [3. Abrir o acesso](#3-abrir-o-acesso) | túnel e `kubectl` | |
| [4. SearXNG](#4-searxng) (opcional) | Helm, três cópias | o site sobrevive à perda de um nó |
| [5. Forgejo no disco do nó](#5-forgejo-no-disco-do-nó) | Helm, uma cópia | sem o nó, o site não volta |
| [6. Forgejo no EBS](#6-forgejo-no-ebs) | driver de discos e Helm | o disco muda de nó, com os dados |
| [7. Fechar o Forgejo](#7-fechar-o-forgejo) | NetworkPolicy e RBAC | só o Traefik entra, e uma conta que só lê |
| [8. Destruir](#8-destruir) | o disco, e depois o `tofu destroy` | nada fica cobrando |

O porquê de cada peça está em [Como funciona](#como-funciona).

**As máquinas são cobradas enquanto existirem**, a uns US$ 0,08 por hora
([O custo](#o-custo)). Se parar no meio, vá ao passo 8.

## 0. Preparar

1. O `bootstrap/aws.sh` atualizado, no CloudShell, seguido de
   `bash aws.sh conferir` ([docs/nuvem.md](../../docs/nuvem.md)): é ele que
   libera o túnel e deixa a role do server mexer em discos. Exige o admin, que o
   lab não tem.
2. O `session-manager-plugin`, que o `aws ssm start-session` chama
   ([instalação](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)).
   Confira:

   ```bash
   session-manager-plugin    # ... is installed successfully
   ```
3. `helm`, `kubectl` e `jq`, e a biblioteca `netaddr` no mesmo Python do Ansible. No
   Arch:

   ```bash
   sudo pacman -S helm kubectl jq python-netaddr
   ```
4. A chave pública no `terraform.tfvars`, com a privada no agente SSH. Da raiz do
   repositório:

   ```bash
   cd experimentos/k3s
   cp terraform/terraform.tfvars.example terraform/terraform.tfvars    # e cole a sua chave pública
   ssh-add -l                                                          # a chave aparece na lista
   ```
5. A coleção do Ansible:

   ```bash
   ansible-galaxy collection install -r ansible/collections/requirements.yml
   ansible localhost -m debug -a "msg={{ '10.0.0.1' | ansible.utils.ipwrap }}"    # 10.0.0.1
   ```

Daqui em diante, os comandos rodam de dentro de `experimentos/k3s/`. A exceção é o
passo 2, que avisa.

## 1. Criar as máquinas

São três `t4g.small` com disco e IP público:

```bash
tofu -chdir=terraform init
tofu -chdir=terraform plan
```

Se o plano for o esperado:

```bash
tofu -chdir=terraform apply
```

Um segundo `plan` deve responder `No changes`.

### Teste: entra quem pode, e só

O agente leva um ou dois minutos para aparecer depois do `apply`. O Ansible lê a
configuração do diretório atual, então entre em `ansible/`:

```bash
cd ansible
ansible all -m ping         # três SUCCESS
ansible all -a 'nproc'      # 2 em cada
cd ..
```

O `ping` prova que entra quem pode. Falta o outro lado: o shell sem chave deve
dar `AccessDeniedException`:

```bash
aws ssm start-session --profile lab --target "$(tofu -chdir=terraform output -json nos | jq -r .server)"
```

E nenhuma regra aceita endereço de fora (a resposta é `[]`):

```bash
aws ec2 describe-security-groups --profile lab \
  --filters Name=group-name,Values=lab-k3s-no \
  --query 'SecurityGroups[].IpPermissions[].IpRanges[]' --output json
```

## 2. Instalar o cluster

**Este passo inteiro roda de dentro de `ansible/`.** Sem `--limit`, porque os agents
dependem do que o server gera:

```bash
cd ansible
ansible-playbook k3s.orchestration.site
```

- **Não use `--diff`:** ele mostraria o token na tela.
- **Um erro vermelho em `Check whether kubectl is installed`**, seguido de
  `...ignoring`, diz que falta o `kubectl` na sua máquina. Instale-o e rode o
  playbook de novo: é ele que traz a credencial do passo 3.
- **Uma segunda rodada nunca dá `changed=0`:** a coleção marca o instalador como
  mudança toda vez. O que ela garante é não reiniciar o k3s se nada mudou.

Confira:

```bash
ansible server -b -a 'k3s kubectl get nodes -o wide'    # três Ready
ansible server -b -a 'k3s kubectl get pods -A'          # Running ou Completed
ansible server -b -a 'k3s secrets-encrypt status'       # Enabled
```

Para atualizar o k3s, troque o `k3s_version` e rode o mesmo playbook. Com mais de
um server, some `-e k3s_server_serial=1`, para trocarem um por vez.

### Teste: a rede entre os pods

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

De todo nó aparecem os três pods, e nenhum `TIMEOUT`.

**Para ver a falta da porta 8472**, tire a regra e repita o comando anterior:

```bash
aws ec2 revoke-security-group-ingress --profile lab \
  --group-id "$(echo aws_security_group.no.id | tofu -chdir=../terraform console | tr -d '"')" \
  --security-group-rule-ids "$(echo 'aws_vpc_security_group_ingress_rule.entre_nos["vxlan"].id' | tofu -chdir=../terraform console | tr -d '"')"
```

Cada nó passa a alcançar só o pod que mora nele, e o resto dá `TIMEOUT`, com
`get nodes` ainda em `Ready`. Conserto:

```bash
tofu -chdir=../terraform apply
```

No fim, apague o site e volte para `experimentos/k3s/`:

```bash
ansible server -b -a 'k3s kubectl delete deployment,service site'
cd ..
```

## 3. Abrir o acesso

Daqui em diante são três terminais, todos em `experimentos/k3s/`:

| Terminal | Para quê | Fica ocupado? |
|---|---|---|
| **túnel** | traz a API do cluster, que só existe dentro da VPC | sim |
| **comandos** | tudo que não diz outra coisa | não |
| **site** | traz o Traefik para o navegador | sim |

No terminal **túnel** (feche com Ctrl+C só no fim de tudo):

```bash
ssh -N -L 6443:127.0.0.1:6443 -o ProxyCommand="aws ssm start-session --profile lab --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p" "ec2-user@$(tofu -chdir=terraform output -json nos | jq -r .server)"
```

No terminal **comandos**. O `set-cluster` e o `chmod` se repetem a cada rodada do
playbook, que regrava o arquivo:

```bash
export KUBECONFIG=~/.kube/lab-k3s.yaml
chmod 600 "$KUBECONFIG"
kubectl config set-cluster default --server=https://127.0.0.1:6443
kubectl get nodes    # três Ready
```

No terminal **site**:

```bash
export KUBECONFIG=~/.kube/lab-k3s.yaml
kubectl -n kube-system port-forward svc/traefik 8080:80
```

Ainda não há site nenhum: <http://127.0.0.1:8080> responde 404, e isso já prova que
o Traefik atende.

**Se o `port-forward` cair** durante um teste, o Traefik estava na máquina parada.
Espere uns 6 min, até ele renascer noutro nó, e rode o comando de novo.

## 4. SearXNG

O Forgejo não depende deste passo.

A chave nasce aqui e não aparece na tela:

```bash
kubectl create namespace searxng
openssl rand -hex 32 | tr -d '\n' | kubectl -n searxng create secret generic searxng-chave --from-file=chave=/dev/stdin
```

O mesmo comando instala e atualiza:

```bash
helm upgrade --install searxng oci://ghcr.io/bjw-s-labs/helm/app-template --version 5.4.0 -n searxng -f helm/searxng.yaml --wait --timeout 5m
kubectl -n searxng get pods -o wide    # três Running, um em cada nó
```

Abra <http://searxng.localhost:8080> e faça uma busca. O Traefik escolhe o site pelo
nome, por isso o endereço com `127.0.0.1` continua em 404.

### Teste: uma versão que não existe

A cópia nova nunca fica pronta, e as antigas continuam atendendo:

```bash
helm upgrade searxng oci://ghcr.io/bjw-s-labs/helm/app-template --version 5.4.0 -n searxng -f helm/searxng.yaml --set controllers.searxng.containers.app.image.tag=nao-existe --wait --timeout 1m
kubectl -n searxng get pods       # três Running e uma ImagePullBackOff
helm -n searxng history searxng   # a última, failed
helm -n searxng rollback searxng --wait
```

### Teste: um nó a menos

Veja onde está o Traefik, na coluna `NODE`:

```bash
kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik -o wide
```

Escolha **o outro** agent (aqui, o `agent-2`) e pare a máquina:

```bash
NO=lab-k3s-agent-2
ID=$(tofu -chdir=terraform output -json nos | jq -r ".\"${NO#lab-k3s-}\"")
aws ec2 stop-instances --profile lab --instance-ids "$ID"
kubectl get nodes -w    # Ctrl+C para sair
```

Recarregue a página várias vezes:

| Depois da queda | O que acontece |
|---|---|
| até uns 50 s | o cluster ainda não notou: uma visita em cada três dá timeout |
| nó em `NotReady` | o Service tira a cópia da lista, e tudo volta a responder |
| uns 6 min | a cópia perdida renasce noutro nó |

Religue a máquina e espere o nó. As cópias não se redistribuem: o scheduler só
escolhe o nó de um pod novo.

```bash
aws ec2 start-instances --profile lab --instance-ids "$ID"
kubectl wait --for=condition=Ready "node/$NO" --timeout=5m
```

Agora repita com o agent do Traefik, se ele estiver num. As três cópias não
bastam: o site some por uns 6 min, até o Traefik renascer noutro nó.
**Sobreviver depende de tudo que está no caminho**, e o Traefik do k3s é uma cópia
só. Em produção seriam pelo menos duas, e três servers.

## 5. Forgejo no disco do nó

A senha do usuário `lab` nasce aqui e não aparece na tela:

```bash
kubectl create namespace forgejo
openssl rand -hex 16 | tr -d '\n' | kubectl -n forgejo create secret generic forgejo-admin --from-literal=username=lab --from-file=password=/dev/stdin
```

O `cordon` impede pods novos no server, para o Forgejo cair num agent, que você
pode parar:

```bash
kubectl cordon lab-k3s-server
helm upgrade --install forgejo oci://code.forgejo.org/forgejo-helm/forgejo --version 17.3.5 -n forgejo -f helm/forgejo.yaml --set persistence.storageClass=local-path --wait --timeout 5m
kubectl uncordon lab-k3s-server
```

Abra <http://forgejo.localhost:8080>, entre como `lab`, com a senha que este comando
mostra, e crie um repositório com um README:

```bash
kubectl -n forgejo get secret forgejo-admin -o jsonpath='{.data.password}' | base64 -d; echo
```

### Teste: o nó cai, e o disco cai com ele

Descubra a máquina do Forgejo:

```bash
NO=$(kubectl -n forgejo get pods -o jsonpath='{.items[0].spec.nodeName}')
ID=$(tofu -chdir=terraform output -json nos | jq -r ".\"${NO#lab-k3s-}\"")
echo "$NO $ID"
```

Só siga se aparecer um **agent** e um id `i-...`. Pare-a e acompanhe:

```bash
aws ec2 stop-instances --profile lab --instance-ids "$ID"
kubectl -n forgejo get pods -o wide -w    # Ctrl+C para sair
```

| Depois da queda | O que acontece |
|---|---|
| até uns 50 s | o cluster ainda não notou: a visita dá timeout |
| nó em `NotReady` | o Service fica sem cópia nenhuma: o Traefik responde 503 |
| uns 6 min | nasce um pod novo, que fica em `Pending`: o disco está no nó parado |

O motivo aparece no fim da saída, em `Events` (`didn't match PersistentVolume's
node affinity`):

```bash
kubectl -n forgejo describe pod
```

Religue a máquina. O site volta, com o repositório:

```bash
aws ec2 start-instances --profile lab --instance-ids "$ID"
kubectl wait --for=condition=Ready "node/$NO" --timeout=5m
```

Os dados voltaram porque a **mesma** máquina voltou. No próximo passo, ela fica
desligada.

## 6. Forgejo no EBS

Primeiro o driver, que cria e move os discos na AWS, e a classe `ebs-gp3`:

```bash
kubectl apply -k kustomize/driver-ebs
kubectl -n kube-system rollout status deployment/ebs-csi-controller --timeout=5m
kubectl -n kube-system rollout status daemonset/ebs-csi-node --timeout=5m
```

Um volume não muda de classe, então o Forgejo nasce de novo, vazio. O `helm
uninstall` guarda o PVC de propósito, e é o `delete` que **apaga os dados** do
passo 5:

```bash
helm -n forgejo uninstall forgejo --wait
kubectl -n forgejo delete pvc gitea-shared-storage
```

Instale outra vez, agora sem trocar a classe dos valores, que já é a `ebs-gp3`:

```bash
kubectl cordon lab-k3s-server
helm upgrade --install forgejo oci://code.forgejo.org/forgejo-helm/forgejo --version 17.3.5 -n forgejo -f helm/forgejo.yaml --wait --timeout 5m
kubectl uncordon lab-k3s-server
```

O disco existe na AWS, ligado à máquina do pod:

```bash
kubectl -n forgejo get pvc      # Bound, na classe ebs-gp3
aws ec2 describe-volumes --profile lab --filters Name=tag:ebs.csi.aws.com/cluster,Values=true --query 'Volumes[].{disco:VolumeId,estado:State,maquina:Attachments[0].InstanceId}' --output table
```

**Se o PVC não sair de `Pending`**, o motivo está no fim destas saídas:

```bash
kubectl -n forgejo describe pvc
kubectl -n kube-system logs deployment/ebs-csi-controller --all-containers --tail=15
```

Entre no site com o mesmo usuário e senha e crie outro repositório.

### Teste: o nó cai, e o disco muda de máquina

Descubra a máquina do Forgejo, que pode não ser a do passo 5:

```bash
NO=$(kubectl -n forgejo get pods -o jsonpath='{.items[0].spec.nodeName}')
ID=$(tofu -chdir=terraform output -json nos | jq -r ".\"${NO#lab-k3s-}\"")
echo "$NO $ID"
```

Só siga se aparecer um **agent** e um id `i-...`. Pare-a e espere parar de fato:

```bash
aws ec2 stop-instances --profile lab --instance-ids "$ID"
aws ec2 wait instance-stopped --profile lab --instance-ids "$ID"
```

O pod novo será aceito noutro nó, mas espera o disco. O cluster só o solta à força
uns 6 min depois de desistir do pod, porque a máquina calada pode ainda estar
gravando nele. São uns 12 min ao todo.

Você sabe que ela está parada, e o cluster não. Dizer isso a ele poupa a espera.
**Só marque uma máquina que está mesmo parada:** com ela viva, dois nós gravariam
no mesmo disco.

```bash
kubectl taint nodes "$NO" node.kubernetes.io/out-of-service=nodeshutdown:NoExecute
kubectl -n forgejo get pods -o wide -w    # Ctrl+C para sair
```

Deu certo se o pod ficar `Running` noutro `NODE`, com o repositório no site.

Religue a máquina e, com ela `Ready`, tire a marca (o `-` no fim remove):

```bash
aws ec2 start-instances --profile lab --instance-ids "$ID"
kubectl wait --for=condition=Ready "node/$NO" --timeout=5m
kubectl taint nodes "$NO" node.kubernetes.io/out-of-service=nodeshutdown:NoExecute-
```

## 7. Fechar o Forgejo

Serve para o Forgejo do passo 5 ou do 6. Por padrão, todo pod do cluster alcança
todos os outros, até de outro namespace. Um pod qualquer prova isso, com a resposta
`"status": "pass"`:

```bash
kubectl run curioso --rm -i --restart=Never --image=busybox:1.37 -- wget -qO- -T 3 http://forgejo-http.forgejo:3000/api/healthz
```

Aplique a política de rede e a conta de leitura:

```bash
kubectl apply -k kustomize/acesso-forgejo
```

### Teste: só o Traefik entra

Repita o `curioso`: agora dá `Connection refused`. O site continua abrindo em
<http://forgejo.localhost:8080>, porque o caminho dele passa pelo Traefik.

**Repita este teste sempre que mudar uma política.** A API aceita e responde
`created` mesmo que nada no cluster a aplique, ou que ela libere mais do que parece.

### Teste: a conta que só lê

O `--as` faz o pedido no lugar da conta:

```bash
LEITORA=system:serviceaccount:forgejo:leitora
kubectl -n forgejo get pods --as=$LEITORA                       # lista
kubectl -n forgejo get secrets --as=$LEITORA                    # Forbidden
kubectl -n kube-system get pods --as=$LEITORA                   # Forbidden
kubectl -n forgejo auth can-i create pods --as=$LEITORA         # no
```

O `create pods` importa tanto quanto o `get secrets`: quem cria um pod escolhe quais
Secrets do namespace ele recebe, e os lê por ali.

## 8. Destruir

**O disco do Forgejo primeiro**, se você chegou ao passo 6. Quem o criou foi o
cluster, e o tofu não o conhece: sem isto, ele sobrevive ao `destroy` e continua
cobrando. Com o túnel ainda aberto:

```bash
helm -n forgejo uninstall forgejo --wait
kubectl -n forgejo delete pvc gitea-shared-storage
kubectl get pv
```

Repita o último até não haver nenhum `ebs-gp3` na lista. Só então:

```bash
tofu -chdir=terraform destroy
```

Confira que não sobrou nada (a resposta de cada um é `[]`):

```bash
aws ec2 describe-instances --profile lab --filters Name=tag:experimento,Values=k3s Name=instance-state-name,Values=pending,running,stopping,stopped --query 'Reservations[].Instances[].InstanceId' --output json
aws ec2 describe-volumes --profile lab --filters Name=tag:env,Values=lab --query 'Volumes[].VolumeId' --output json
aws ec2 describe-vpcs --profile lab --filters Name=tag:experimento,Values=k3s --query 'Vpcs[].VpcId' --output json
```

Na sua máquina sobram `.private/`, com o token, e o `~/.kube/lab-k3s.yaml`.
Sem o cluster, nenhum dos dois serve para nada.

## Como funciona

### Os nós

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

### O acesso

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

### O cluster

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
- **Os nós se chamam `lab-k3s-server`, `lab-k3s-agent-1` e `lab-k3s-agent-2`**, os
  nomes do inventário: é o que o `kubectl` aceita. As figuras e as chaves do
  output do tofu (`."agent-1"`) usam a forma curta.
- **O `kubectl` roda no server**, como `k3s kubectl`, ou na sua máquina, com a
  API trazida por um túnel ([passo 3](#3-abrir-o-acesso)).

### O serviço

```
 navegador ──> túnel ──> Traefik ──> Service ──┬─> cópia no server
  searxng.localhost      (Ingress:   (endereço ├─> cópia no agent-1
                          qual site)  fixo)    └─> cópia no agent-2
```

O Helm monta os manifestos com um chart e os seus valores, e os envia para a API
do cluster. Roda na sua máquina, e não instala nada no cluster.

| No Compose | No Kubernetes, em `helm/searxng.yaml` |
|---|---|
| `image`, `restart` | `controllers`: um Deployment, que mantém o número de cópias |
| `volumes` com o `settings.yml` | `configMaps` e `persistence` |
| `.env` | um Secret |
| `ports` e o Caddy | `service` e `ingress` (o Traefik) |
| `docker compose pull && up` | `helm upgrade`, que troca uma cópia por vez |

- **O chart é o [`app-template`](https://github.com/bjw-s-labs/helm-charts)**, um
  genérico para serviços sem chart próprio. O que o SearXNG tinha saiu do ar.
- **Sem Valkey:** o SearXNG só precisa dele para limitar robôs, e aqui ninguém de
  fora entra.
- **A chave não vai nos valores**, porque o arquivo está no git. As três cópias
  leem a mesma: o link de imagem que uma assina, outra confere.

### O serviço com estado

```
 disco do nó    agent-1 ✗ [dados]     agent-2: pod Pending
 (local-path)   os dados ficaram lá   (sem eles, não sobe)

 EBS            agent-1 ✗ ──┐
                         [dados] ──>  agent-2: pod sobe
                o disco fica na rede e troca de máquina
```

- **Uma cópia só.** Um EBS se prende a uma máquina por vez, e o banco SQLite é um
  arquivo, que não aceita dois donos. O SearXNG se protege com mais cópias; o
  Forgejo, com um disco que sobrevive à máquina. Backup continua necessário: o
  EBS não protege de um dado apagado por engano.
- **O pedido e o disco são coisas separadas.** O `PersistentVolumeClaim` (PVC) pede
  "5 GB da classe tal", e a `StorageClass` diz quem atende: o `local-path`, que já
  vem no k3s, ou o driver de EBS.

O driver de EBS tem duas partes:

| Parte | Onde | O que faz |
|---|---|---|
| `ebs-csi-controller` | no server | pede à AWS para criar o disco e ligá-lo à máquina |
| `ebs-csi-node` | em todos os nós | formata e monta o disco que chegou |

- **Só o server mexe em discos.** A permissão está na role dele. A dos agents só
  tem o Session Manager.
- **Os outros pods não alcançam essa permissão.** A máquina entrega a credencial da
  role a quem está a um salto dela, e um pod comum está a dois. O driver usa a
  rede da própria máquina (`hostNetwork`). Subir o limite para dois saltos também
  funcionaria, mas abriria a credencial a qualquer pod. Em produção, no EKS, cada
  pod tem a sua role (Pod Identity).
- **O driver vem por Kustomize**, que parte dos manifestos do projeto e aplica
  ajustes por cima. O Helm só muda o que o chart prevê, e o do driver não prevê o
  `hostNetwork` no controller.

### Quem alcança o Forgejo

```
 rede   Traefik (kube-system) ──> 3000 ──> Forgejo
        qualquer outro pod ─────> ✗

 API    leitora ──RoleBinding──> view, só no namespace forgejo
                                 (sem Secrets, sem criar nada)
```

- **A NetworkPolicy funciona ao contrário do security group.** Sem nenhuma, tudo
  entra. O pod só se fecha quando uma política o seleciona, e aí entra apenas o que
  alguma delas libera. Elas se somam, e não há regra de negar.
- **A label é a identidade.** Quem pode criar pods no `kube-system`, ou mudar as
  labels de um, passa pela política. Por isso ela depende do RBAC.
- **A saída segue livre.** O Forgejo busca espelhos e chama webhooks na internet.
  Fechá-la pediria liberar também o DNS, senão nenhum nome resolve.
- **O binding decide o alcance, não a role.** A mesma `view`, por um
  ClusterRoleBinding, leria todos os namespaces.
- **O `~/.kube/lab-k3s.yaml` passa por cima do RBAC:** ele é do grupo
  `system:masters`. Serve para administrar, e não para entregar a um robô.

### O custo

Valores aproximados, para Frankfurt em dezembro de 2026, sem impostos:

| O quê | Por hora | Por mês, sem desligar |
|---|---|---|
| 3 máquinas `t4g.small` | US$ 0,06 | US$ 42 |
| 3 IPs públicos | US$ 0,015 | US$ 11 |
| 3 discos de 20 GB e o do Forgejo, de 5 GB | US$ 0,01 | US$ 6 |
| **Total** | **US$ 0,08** | **US$ 60** |

- **O que se paga é o tempo ligado.** Uma tarde de quatro horas sai por uns
  US$ 0,30. O mesmo cluster esquecido por um mês custa mais de cem vezes isso.
- **Parar não é destruir.** A máquina parada não cobra processamento nem IP, mas o
  disco continua cobrando até ser apagado.
- **O que o desenho evita pagar:** um load balancer da AWS, porque o acesso vem pelo
  túnel, e um NAT gateway, porque cada máquina sai pelo próprio IP. Os dois
  cobram por hora mesmo sem uso.

Os preços mudam. Confira em [EC2](https://aws.amazon.com/ec2/pricing/on-demand/),
[EBS](https://aws.amazon.com/ebs/pricing/) e
[VPC](https://aws.amazon.com/vpc/pricing/) (o IP público), com a região Europe
(Frankfurt). O gasto real aparece no Cost Explorer, com até um dia de atraso.
