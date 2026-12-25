# k3s

Um cluster k3s em três máquinas EC2: 1 server e 2 agents, com dois serviços
publicados por Helm: o SearXNG, que não guarda nada, e o Forgejo, que guarda.

| Etapa | O que sobe | Estado |
|---|---|---|
| 1. Nós | rede, três máquinas e o SSH por dentro do Session Manager | pronta |
| 2. Cluster | k3s instalado pelo [k3s-ansible](https://github.com/k3s-io/k3s-ansible) | pronta |
| 3. Serviço sem estado | SearXNG em três cópias, com Helm | pronta |
| 4. Serviço com estado | Forgejo, primeiro no disco do nó, depois num EBS que muda de nó | pronta |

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
- **Os nós se chamam `lab-k3s-server`, `lab-k3s-agent-1` e `lab-k3s-agent-2`**, os
  nomes do inventário: é o que o `kubectl` aceita. As figuras e as chaves do
  output do tofu (`."agent-1"`) usam a forma curta.
- **O `kubectl` roda no server**, como `k3s kubectl`, ou na sua máquina, com a
  API trazida por um túnel (em [Subir](#subir)).

## O serviço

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

## O serviço com estado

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

## Antes de subir

1. O `bootstrap/aws.sh` atualizado, no CloudShell, seguido de
   `bash aws.sh conferir` ([docs/nuvem.md](../../docs/nuvem.md)): é ele que
   libera o túnel e deixa a role do server mexer em discos. Exige o admin, que o
   lab não tem.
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

### O serviço

Precisa do `helm` e do `kubectl` na sua máquina (no Arch,
`sudo pacman -S helm kubectl`). Instale o `kubectl` antes do playbook acima: é
quando ele existe que a coleção busca a credencial.

A API só existe dentro da VPC, então ela vem pelo mesmo túnel do SSH. Num
terminal só para isto, de dentro de `ansible/` (ele fica parado; feche com
Ctrl+C):

```bash
ssh -N -L 6443:127.0.0.1:6443 -o ProxyCommand="aws ssm start-session --profile lab --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p" "ec2-user@$(tofu -chdir=../terraform output -json nos | jq -r .server)"
```

Noutro terminal, de dentro de `experimentos/k3s/`. O `export` vale só para ele; o
`set-cluster` se repete a cada rodada do playbook, que regrava o arquivo:

```bash
export KUBECONFIG=~/.kube/lab-k3s.yaml
chmod 600 "$KUBECONFIG"
kubectl config set-cluster default --server=https://127.0.0.1:6443
kubectl get nodes    # três Ready
```

A chave do SearXNG, que nasce aqui e não aparece na tela:

```bash
kubectl create namespace searxng
openssl rand -hex 32 | tr -d '\n' | kubectl -n searxng create secret generic searxng-chave --from-file=chave=/dev/stdin
```

E o serviço. O mesmo comando instala e atualiza:

```bash
helm upgrade --install searxng oci://ghcr.io/bjw-s-labs/helm/app-template --version 5.4.0 -n searxng -f helm/searxng.yaml --wait --timeout 5m
```

### O serviço com estado

Com o túnel aberto e o `KUBECONFIG` do passo anterior, de dentro de
`experimentos/k3s/`. A senha do usuário `lab` nasce aqui e não aparece na tela:

```bash
kubectl create namespace forgejo
openssl rand -hex 16 | tr -d '\n' | kubectl -n forgejo create secret generic forgejo-admin --from-literal=username=lab --from-file=password=/dev/stdin
```

**Primeiro, no disco do nó.** O `cordon` impede pods novos no server, para o
Forgejo cair num agent, que você pode parar:

```bash
kubectl cordon lab-k3s-server
helm upgrade --install forgejo oci://code.forgejo.org/forgejo-helm/forgejo --version 17.3.5 -n forgejo -f helm/forgejo.yaml --set persistence.storageClass=local-path --wait --timeout 5m
kubectl uncordon lab-k3s-server
```

Faça agora o teste "O Forgejo no disco do nó", em Conferir, e volte
para cá.

**Depois, no EBS.** O driver, e a classe `ebs-gp3`:

```bash
kubectl apply -k kustomize/driver-ebs
kubectl -n kube-system rollout status deployment/ebs-csi-controller
kubectl -n kube-system rollout status daemonset/ebs-csi-node
```

Um volume não muda de classe, então o Forgejo nasce de novo, vazio. O `helm
uninstall` guarda o PVC de propósito, e é o `delete` que **apaga os dados**:

```bash
helm -n forgejo uninstall forgejo --wait
kubectl -n forgejo delete pvc gitea-shared-storage
kubectl cordon lab-k3s-server
helm upgrade --install forgejo oci://code.forgejo.org/forgejo-helm/forgejo --version 17.3.5 -n forgejo -f helm/forgejo.yaml --wait --timeout 5m
kubectl uncordon lab-k3s-server
```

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

### O serviço

Com o túnel aberto e o `KUBECONFIG` do passo de subir:

```bash
kubectl -n searxng get pods -o wide    # três Running, um em cada nó
kubectl -n kube-system port-forward svc/traefik 8080:80
```

Abra <http://searxng.localhost:8080> e faça uma busca. O Traefik escolhe o site
pelo nome: por <http://127.0.0.1:8080>, ele responde 404.

**Uma versão que não existe** não derruba o site. A cópia nova nunca fica pronta,
e as antigas continuam:

```bash
helm upgrade searxng oci://ghcr.io/bjw-s-labs/helm/app-template --version 5.4.0 -n searxng -f helm/searxng.yaml --set controllers.searxng.containers.app.image.tag=nao-existe --wait --timeout 1m
kubectl -n searxng get pods       # três Running e uma ImagePullBackOff
helm -n searxng history searxng   # a última, failed
helm -n searxng rollback searxng --wait
```

**Um nó a menos.** Veja onde está o Traefik:

```bash
kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik -o wide
```

Pare **o outro** agent (aqui, o `agent-2`) e recarregue a página várias vezes:

```bash
aws ec2 stop-instances --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-2"')"
kubectl get nodes -w
```

| Depois da queda | O que acontece |
|---|---|
| até uns 50 s | o cluster ainda não notou: uma visita em cada três dá timeout |
| nó em `NotReady` | o Service tira a cópia da lista, e tudo volta a responder |
| uns 6 min | a cópia perdida renasce noutro nó |

Religue a máquina e espere os três `Ready`. As cópias não se redistribuem: o
scheduler só escolhe o nó de um pod novo.

```bash
aws ec2 start-instances --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-2"')"
```

Agora repita com o agent do Traefik, se ele estiver num. As três cópias não
bastam: o site some por uns 6 min, até o Traefik renascer noutro nó (refaça o
`port-forward`). **Sobreviver depende de tudo que está no caminho**, e o Traefik
do k3s é uma cópia só. Em produção seriam pelo menos duas, e três servers.

### O Forgejo no disco do nó

Abra o site pelo mesmo `port-forward` do SearXNG, em
<http://forgejo.localhost:8080>. Entre como `lab`, com a senha que este comando
mostra, e crie um repositório com um README:

```bash
kubectl -n forgejo get secret forgejo-admin -o jsonpath='{.data.password}' | base64 -d; echo
```

Veja o nó do Forgejo na coluna `NODE` e pare essa máquina (aqui, o `agent-1`):

```bash
kubectl -n forgejo get pods -o wide
aws ec2 stop-instances --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-1"')"
kubectl -n forgejo get pods -o wide -w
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

Ligue a máquina de novo. O site volta, com o repositório:

```bash
aws ec2 start-instances --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-1"')"
```

### O Forgejo no EBS

O disco existe na AWS, ligado à máquina do pod:

```bash
kubectl -n forgejo get pvc      # Bound, na classe ebs-gp3
aws ec2 describe-volumes --profile lab --filters Name=tag:ebs.csi.aws.com/cluster,Values=true --query 'Volumes[].{disco:VolumeId,estado:State,maquina:Attachments[0].InstanceId}' --output table
```

Crie outro repositório e pare a máquina do Forgejo, como antes. Desta vez o pod
novo é aceito noutro nó, mas espera o disco. O cluster só o solta à força uns 6 min
depois de desistir do pod, porque a máquina calada pode ainda estar gravando nele.
São uns 12 min ao todo.

Você sabe que ela está parada, e o cluster não. Dizer isso a ele poupa a espera:

```bash
aws ec2 wait instance-stopped --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-1"')"
kubectl taint nodes lab-k3s-agent-1 node.kubernetes.io/out-of-service=nodeshutdown:NoExecute
kubectl -n forgejo get pods -o wide -w
```

**Só marque uma máquina que está mesmo parada.** Com ela viva, dois nós gravariam
no mesmo disco.

O pod sobe no outro nó, com o repositório lá dentro. Religue a máquina e, com ela
`Ready`, tire a marca:

```bash
aws ec2 start-instances --profile lab --instance-ids "$(tofu -chdir=terraform output -json nos | jq -r '."agent-1"')"
kubectl get nodes -w
kubectl taint nodes lab-k3s-agent-1 node.kubernetes.io/out-of-service=nodeshutdown:NoExecute-
```

## Destruir

**O disco do Forgejo primeiro.** Quem o criou foi o cluster, e o tofu não o conhece:
sem este passo, ele sobrevive ao `destroy` e continua cobrando. Com o túnel aberto:

```bash
helm -n forgejo uninstall forgejo --wait
kubectl -n forgejo delete pvc gitea-shared-storage
kubectl get pv    # nenhum ebs-gp3: o disco já foi apagado
```

Depois, o resto:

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
