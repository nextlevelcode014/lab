# DNS anonimizado

O AdGuard consulta por um [dnscrypt-proxy](https://github.com/DNSCrypt/dnscrypt-proxy)
que passa tudo por relays, com um Unbound recursivo de reserva. O ensaio diz se
isso serve para o DNS de uma casa: quanto demora, o que sai da máquina e o que
acontece quando as rotas caem.

```text
cliente ─► AdGuard ─► dnscrypt-proxy ─► relay ─► resolvedor
              │                          sabe     sabe a
              │                          quem     consulta
              └─ se falhar ─► Unbound ─► servidores autoritativos (texto puro)
```

Nenhum dos dois lados vê quem pergunta **e** o quê, desde que relay e
resolvedor não se juntem. O IP que se acessa depois da resposta continua visível.

Roda na VM 910 (`lab-dns-anonimo`), sem Tailscale e sem segredo: o ensaio roda
dentro dela.

## Antes, uma vez

- Proxmox preparado e SSH até as VMs do lab: [docs/proxmox.md](../../docs/proxmox.md)
- Tailscale SSH do Proxmox autenticado: `ssh root@proxmox true`

## Subir

Os comandos rodam da raiz do repo. Os logs vão para a caixa de troca do agente.

1. **Variáveis.** Copie o exemplo e preencha com o token do `lab@pve` e a sua
   chave pública. É manual porque o arquivo leva um segredo e fica fora do git:

   ```bash
   cp experimentos/dns-anonimo/terraform/terraform.tfvars.example experimentos/dns-anonimo/terraform/terraform.tfvars
   ```

2. **VM.** O `tofu` mostra o plano e pergunta antes de criar:

   ```bash
   (cd experimentos/dns-anonimo/terraform && tofu init && tofu apply)
   ```

   Confira: `2 to add, 0 to change, 0 to destroy`, e no fim `ip = "10.60.0.110"`.

3. **Serviços:**

   ```bash
   log=~/.local/share/sbx-agente/dns-anonimo-$(date +%H%M).log; (cd experimentos/dns-anonimo/ansible && ansible-playbook playbook.yml) > "$log" 2>&1; tail -5 "$log"
   ```

   Confira: `failed=0`. A última tarefa só passa se uma consulta atravessar um relay.

## Ensaiar

```bash
log=~/.local/share/sbx-agente/dns-anonimo-ensaio-$(date +%H%M).log; ssh -J root@proxmox lab@10.60.0.110 'sudo /opt/dns-anonimo/ensaio.py' > "$log" 2>&1; grep -E '^==|RESULTADO|FALHOU' "$log"
```

Leva uns cinco minutos. Para repetir uma parte, passe o nome dela no fim
(`ensaio.py latencia`).

| Parte | O que olhar |
|---|---|
| `rotas` | as três rotas vivas, com o tempo de cada uma |
| `latencia` | a mediana e o p95 com relay, contra o Unbound |
| `doh` | o caminho direto ao DNS4EU, e quanto a reserva dele demora sem rede |
| `captura` | `RESULTADO: nenhuma consulta fora dos relays` |
| `perdas` | quantas consultas passam de 1,5 s em cada variante da configuração, pelos mesmos relays |
| `pares` | quantas consultas cada relay perde com o seu resolvedor, sozinho e sem reserva |
| `queda-de-um-relay` | tudo respondido, e quanto foi pela reserva |
| `queda-das-rotas-em-uso` | se ele troca de relay sozinho |
| `queda-de-todas` | a reserva responde, em quanto tempo, e o healthcheck acusa |
| `listas` | com as listas em disco ele sobe sem rede; sem elas, não |
| `reinicio` | volta sozinho depois de morrer |

A interface do AdGuard, para ver as consultas, abre em `http://localhost:8080`
enquanto este túnel estiver aberto:

```bash
ssh -N -J root@proxmox -L 8080:127.0.0.1:8080 lab@10.60.0.110
```

## O que já se sabe

Testado com resolvedores e relays DNSCrypt locais, numa rede fechada, e lido no
código do programa:

- **O AdGuard tenta o upstream duas vezes antes da reserva.** Com
  `upstream_timeout: 3s`, a resposta leva 6 s, e a glibc desiste em 5. Por isso
  o prazo aqui é de 1,5 s.
- **O relay é sorteado na partida e na renovação do certificado** (60 minutos,
  o mínimo do programa), não a cada consulta. Se todos os relays em uso caem, ele
  não troca para os outros da lista: o AdGuard fica na reserva até a renovação
  ou um reinício.
- **`direct_cert_fallback` vem ligado.** Com o relay mudo, ele busca o
  certificado direto no resolvedor, que vê o nosso IP, e segue usando a rota
  morta. Aqui está desligado. Em troca, o resolvedor cujo relay não respondeu na
  partida fica fora até a renovação: por isso são três.
- **Resposta grande custa consultas.** Quando uma resposta não cabe, ele estica
  as próximas perguntas até 4096 bytes, e elas saem em fragmentos. Num relay que
  perdia 40% dos fragmentos, a consulta demorou ou se perdeu, inclusive a de
  nomes comuns que vieram depois. TCP não resolve: do relay ao resolvedor o
  transporte é sempre UDP. As respostas crescem com as assinaturas do DNSSEC.
- **Não use `fragments_blocked` com relay:** o programa passa a ignorar o
  resolvedor.
- **Sem as listas em disco e sem rede, o dnscrypt-proxy não sobe.** O volume
  `dnscrypt-cache` tem de sobreviver ao container.

A latência e a captura só valem medidas na VM, contra os relays reais.

## Destruir

```bash
(cd experimentos/dns-anonimo/terraform && tofu destroy); ssh-keygen -R 10.60.0.110
```
