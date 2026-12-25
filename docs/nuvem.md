# Nuvem: Hetzner, AWS e Google Cloud

Esquecer uma instância ligada é o erro mais caro deste repo. Antes do
**primeiro** `tofu apply` numa nuvem:

## 1. Conta ou projeto só do lab

- **AWS:** uma conta separada (AWS Organizations) ou, no mínimo, um usuário
  IAM só do lab: o `lab-terraform`, criado pelo
  [`bootstrap/aws.sh`](../bootstrap/aws.sh) (abaixo).
  **Conta no Free plan (créditos de boas-vindas): nada de Organizations nem
  Control Tower.** Entrar num deles faz o upgrade automático para o plano pago,
  e os créditos vencem na hora. Nessa conta, fique só com o usuário IAM. O
  Free plan dura 6 meses ou até o crédito acabar; no fim a conta fecha, e há
  90 dias para fazer o upgrade antes de a AWS apagar os recursos. A data de
  fim é o contador *Days remaining* do console de Billing.
- **Google:** um projeto só para o lab (`<projeto-lab>`).

Assim apagar tudo é apagar a conta ou o projeto, e o custo fica isolado.

## 2. Alerta de custo (no navegador)

- **AWS:** *Billing and Cost Management → Budgets → Create budget* →
  *Zero spend budget* (avisa no primeiro centavo) e um *Monthly cost budget*
  com o teto que você aceitar, aviso por e-mail.
- **Google:** *Billing → Budgets & alerts → Create budget* → escopo no projeto
  do lab, avisos em 50 %, 90 % e 100 % por e-mail.

Confira: o orçamento aparece na lista com o seu e-mail como destinatário.

## 3. Marcar tudo

Todo recurso leva `env=lab`, para achar o que sobrou de um experimento:

- **AWS:** `default_tags { tags = { env = "lab" } }` no provider.
- **Google:** `default_labels = { env = "lab" }` no provider.

## AWS: usuário do lab (uma vez por conta)

O Terraform do lab entra como `lab-terraform`, que mexe em buckets `lab-*`,
em rede, EC2, ALB e Auto Scaling só na `eu-central-1`, e cria usuários e
roles em `/lab/` só com o teto `lab-boundary` anexado. Esse teto é o que
impede a escalada: quem pode criar usuário ou role e dar policy a ele pode
criar um admin, a não ser que tudo o que ele criar nasça preso a um teto que
ele não consegue tirar. Criar esse usuário exige IAM de admin, por isso é
feito à mão, uma vez.

```
policy da role  ∩  lab-boundary  =  o que a máquina pode
 (o que pede)      (o máximo)
```

O teto não concede nada: uma role que precisa do Session Manager ainda tem
de pedir as ações dele na própria policy.

O teto só alcança o que o `lab-terraform` cria. Para uma role que já existe,
quem segura é o `iam:PassRole`, a permissão de entregar uma role a um
serviço. Ele vale só para as roles de `/lab/` e só para o EC2: sem esse
limite, o `lab-terraform` ligaria uma role de admin a uma máquina, entraria
nela e usaria a credencial.

O `lab-terraform` também abre o túnel SSH do Session Manager, só até máquinas
com `env=lab`. O shell comum, que não pede chave, fica com o admin: assim,
entrar pelo túnel exige a credencial do IAM **e** a chave SSH.

Contra a conta alta, a policy nega instância fora de `t3.micro`, `t3.small`,
`t4g.micro` e `t4g.small`, e nega reserva de capacidade. Ela não limita a
quantidade de máquinas, o disco nem o NAT gateway, e não impede mudar o tipo
de uma instância que já existe: para isso ficam o alerta de custo e o
`destroy`.

1. Console da AWS logado como admin → ícone **CloudShell** (barra de cima).
   O CloudShell já vem autenticado, e assim nenhuma chave de admin vai para o
   seu disco.
2. **Actions → Upload file** → `bootstrap/aws.sh` e rode:

   ```bash
   bash aws.sh
   ```

   Na primeira vez, ele imprime a chave do `lab-terraform` (access key e
   secret). Ela aparece uma vez só: guarde no gerenciador de senhas como "AWS —
   lab-terraform".
3. Na sua máquina:

   ```bash
   aws configure --profile lab    # cole a chave; region eu-central-1
   aws sts get-caller-identity --profile lab
   ```

   Confira: o `Arn` termina em `user/lab-terraform`.

Rodar o script de novo atualiza as policies e não cria outra chave. Quando
o `bootstrap/aws.sh` mudar, apague a cópia antiga no CloudShell
(`rm -f aws.sh`) e repita o passo 2.

Depois de criar ou atualizar, confira as travas, ainda no CloudShell:

```bash
bash aws.sh conferir
```

Ele pergunta ao simulador do IAM, sem criar nada. Confira: onze linhas
começando com `ok`. Uma `FALHA` logo depois de atualizar pode ser só a
policy nova se espalhando: espere um minuto e rode de novo.

## Hetzner

- **Projeto `lab`** na console, com token de API próprio (leitura e
  escrita). O token só enxerga o projeto onde foi criado: é o que impede o
  lab de listar, mudar ou apagar a VPS de produção. Nunca use o token da
  produção aqui.
- **Custo:** a Hetzner cobra por hora com teto mensal por tipo de servidor,
  então esquecer uma VPS ligada custa no máximo o preço mensal dela (veja na
  tela de criação do servidor). O risco que sobra é esquecer por meses:
  depois de cada `destroy`, confira que o projeto `lab` está vazio.
- **Marcar:** a Hetzner não tem rótulo padrão no provider; ponha
  `labels = { env = "lab" }` em cada recurso que aceita (servidor, firewall,
  chave SSH).
