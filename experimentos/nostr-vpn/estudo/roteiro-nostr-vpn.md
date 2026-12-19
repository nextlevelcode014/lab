# Roteiro de estudo: Nostr e nostr-vpn

Objetivo: entender o protocolo Nostr e como o nostr-vpn o usa para montar uma rede mesh, **sem tocar na produção** (a produção e o Tailscale continuam como estão).

- Repositório: <https://github.com/mmalmi/nostr-vpn> (espelho do git.iris.to)
- Protocolo: `docs/protocol.md` no repositório
- Site: <https://nostrvpn.org/>

**Legenda:** `[x]` feito · `[~]` não se aplica ou foi feito de outro jeito (motivo ao lado) · `[ ]` pendente. Os detalhes de cada item feito estão em `achados.md`, na seção indicada entre parênteses.

---

## Ambiente de teste

| Máquina | Papel no teste | Observação |
|---|---|---|
| VM do lab no Proxmox | Nó 1 / admin da rede | Prefira **VM** a LXC: o VPN precisa de `/dev/net/tun` |
| Segunda VM do lab | Nó 2 | Mesma rede do nó 1 |
| Celular Android | Nó 3, em rede celular | Testa NAT de verdade |
| VPS | Nó 4 (opcional) | IP público, bom para comparar com conexão direta |
| Produção | **Fora do teste** | Nenhuma máquina de produção entra no estudo |

> **Setup real (diferente do plano acima):** admin: uma estação com GUI; membro: a VM 904 `lab-nostr-vpn` (`10.60.0.104`, snapshot `antes-nvpn`), no papel de "VM 2"; nó móvel: celular Android em rede celular. Onde o roteiro diz "VM 1", leia "estação admin" (ou "desktop", nos achados).

> Dica: tire um snapshot de cada VM antes de começar (`qm snapshot <vmid> antes-nvpn`). Se algo der errado, é só voltar.

---

## Fase 1 — Entender o Nostr puro (sem VPN)

Meta: ver com os próprios olhos o que é uma chave, um evento e um relay.

1. **Ler o básico**
   - [x] NIP-01 (protocolo base): <https://github.com/nostr-protocol/nips/blob/master/01.md>
   - [x] NIP-19 (formatos `npub` / `nsec`): <https://github.com/nostr-protocol/nips/blob/master/19.md>
   - [x] Anotar com as próprias palavras: o que é `kind`, `pubkey`, `sig`, `tags`, `created_at`.

2. **Brincar com o `nak`** (CLI "canivete suíço" do Nostr)
   - [x] Instalar o `nak` numa VM de teste. (achados: *Identidade e chaves*)
   - [x] Gerar um par de chaves: `nak key generate`
   - [x] Ver a chave pública: `nak key public <chave-privada-hex>`
   - [x] Publicar um evento de teste num relay público:
     `nak event --sec <chave-privada> -c "evento de teste" wss://relay.damus.io`
   - [x] Buscar o evento de volta: `nak req -a <pubkey-hex> -l 5 wss://relay.damus.io`
   - [x] Observar o JSON: o relay só guardou e repassou, a assinatura é sua.

3. **Rodar o seu próprio relay**
   - [x] Subir um relay em Docker numa VM/LXC do Proxmox (ex.: `strfry` ou `nostr-rs-relay`).
   - [x] Publicar e ler eventos nele com o `nak`.
   - [x] Ver os logs do relay enquanto publica: entender que ele é só um "repassador".

**Pergunta para responder no fim da fase:** por que um relay não consegue falsificar um evento, mas consegue deixar de entregá-lo?

---

## Fase 2 — Instalar o nostr-vpn e criar a rede

1. **Instalação na VM 1**
   - [~] Dependências no Debian/Ubuntu: `sudo apt install pkg-config libdbus-1-dev` (+ toolchain Rust) — instalado no desktop Arch pelo AUR (`nostr-vpn-bin` + `nostr-vpn-cli-bin`), sem compilar Rust. (achados: *Instalação (Arch)*)
   - [~] `cargo install nvpn` — idem; o CLI veio estático (musl) pelo AUR.
   - [x] Ler `nvpn --help` e anotar os subcomandos (não confiar em tutoriais antigos, o projeto muda rápido).

2. **Identidade do dispositivo**
   - [x] `nvpn init` — feito pela GUI na primeira conexão.
   - [x] Achar onde fica a configuração e a `nostr_pubkey` gerada. (achados: *Identidade e chaves*)
   - [x] Comparar com as chaves geradas pelo `nak` na Fase 1: é o mesmo tipo de chave? — sim, secp256k1 comum.

3. **Criar a rede e adicionar a VM 2**
   - [x] Criar a rede na VM 1 (ela vira admin). — admin é o desktop.
   - [x] Gerar o pedido de entrada (`nvpn://join-request/...`) na VM 2. (achados: *Entrada na rede (join)*)
   - [x] Aprovar na VM 1.
   - [x] Testar `ping` entre as duas pelos IPs da rede nvpn. — ~7 ms, 0% de perda.

4. **Conferir conflitos com o Tailscale** (as VMs podem ter os dois instalados)
   - [x] Qual faixa de IP o nvpn usa? Ela se sobrepõe a `100.64.0.0/10` do Tailscale? — `10.44.0.0/16`, sem conflito. (achados: *Convivência com o Tailscale*)
   - [x] Os dois brigam pelo DNS (MagicDNS dos dois)? Ver `resolvectl status`. — não: o nvpn usa `/etc/hosts`.
   - [x] Ver as interfaces e rotas: `ip addr`, `ip route`.

---

## Fase 3 — Observar o protocolo funcionando

Meta: confirmar na prática o que a documentação diz.

1. **Roster**
   - [x] Encontrar o evento de roster (lista de membros assinada) no relay. — resultado: o roster **não** vai para relay; é entregue ponto a ponto por FIPS-TCP. (achados: *O que vai para os relays públicos*)
   - [ ] Se possível, apontar o nvpn para o **seu** relay da Fase 1 e ver o evento chegar nos logs. — o roster não chegaria, mas os anúncios (kind 37195/7368) sim.
   - [x] Ler o JSON: quais chaves de dispositivo e de admin aparecem? — kind 30388, tags `member`/`admin`/`alias`. (achados: *O roster por dentro*)

2. **O que passa pelos relays e o que não passa**
   - [x] Com `tcpdump` ou Wireshark, capturar o tráfego da VM 1 durante um `ping` e um download grande. — feito; só o `ping` ficou registrado nos achados. (achados: *Hole punching atrás de CGNAT*)
   - [x] Confirmar: o tráfego da rede privada **não** passa pelo relay (só eventos de descoberta).
   - [x] Identificar o tráfego UDP do FIPS entre os nós. — porta efêmera, não a `51820`.

3. **Teste do roster com permissões**
   - [x] Tentar publicar um roster novo a partir de um nó que **não** é admin. O que acontece? — muda só o config local; nenhum roster novo. (achados: *O roster por dentro*)
   - [x] Remover a VM 2 da rede pelo admin e ver se ela perde acesso. — perde, nos dois sentidos.
   - [ ] Admin intrusa: com o link de join de um aparelho, uma segunda admin, com rede própria, responde antes da admin certa. O aparelho entra na rede da intrusa? E o link vale por quanto tempo sem uso? Na rede do lab: a 908 pede entrada, e uma rede nova (outra VM, ou a 907 com outro config) aprova antes da 906. Hoje é só leitura do código. (achados: *Entrada pelo link: quem tem o link escolhe a rede*)
   - [x] Mandar um roster com `created_at` no futuro e ver se é rejeitado (o protocolo diz que sim). — rejeitado se estiver mais de 600 s à frente do relógio local; testado atrasando o relógio da VM. (achados: *Roster com `created_at` no futuro*)
   - [x] Revogação com o relógio do membro atrasado: o aparelho removido continua aceito? — sim, até o relógio ser corrigido. (achados: *Revogação atrasada por relógio*)

---

## Fase 4 — NAT traversal (a parte mais interessante)

O teste vale mais com os dois lados atrás de NAT, que é o caso difícil para conexão direta.

- [x] Adicionar o celular Android em rede celular (com o Wi-Fi desligado). (achados: *NAT traversal: celular no 4G*)
- [x] Conexão direta ou via vizinho FIPS? Descobrir como o nvpn mostra isso (status/diagnóstico). — direto por UDP; `nvpn status` mostra `udp <IP>:<porta>` ou `via mesh`.
- [~] Testar com e sem UPnP/NAT-PMP ligado no roteador e comparar. — não se aplica atrás de CGNAT: o NAT que manda é o da operadora. (achados: *Hole punching atrás de CGNAT*)
- [ ] Adicionar a VPS e ver se os nós atrás de CGNAT conseguem conexão direta com ela. (opcional)
- [x] Desligar o relay próprio / bloquear relays públicos: os nós já conectados continuam se falando? — bloqueados os relays públicos e o iris: túnel aberto sobrevive, túnel novo não sobe. (achados: *Sem relays e sem iris*)
- [~] Confirmar por que os contadores IPv6 do bloqueio ficaram zerados (causa não confirmada). — descartado: não muda a conclusão do teste.
- [x] Comparação com o Tailscale no mesmo cenário (abaixo). — Tailscale começa pelo relay DERP regional e sobe para direto em ~1 min.
- [ ] Repetir a troca Wi-Fi → 4G no celular com o Tailscale (o nvpn não se recuperou sozinho).

**Para comparar com o Tailscale:** rodar `tailscale ping <nó>` e `tailscale netcheck` nas mesmas máquinas e anotar se ele usa conexão direta ou DERP no mesmo cenário.

---

## Fase 5 — Medir e comparar

- [x] `iperf3` entre VM 1 e VM 2 por três caminhos: LAN direta, Tailscale, nvpn. — feito entre as VMs 907 e 908 do lab; o Tailscale ficou de fora porque a ACL não deixa `tag:lab` falar com `tag:lab`. (achados: *Desempenho (Fase 5)*)
- [~] Mesmo teste com o celular ou a VPS (caminho pela internet). — feito entre o desktop (em rede Wi-Fi compartilhada, outra rede) e a VM 904 (atrás de CGNAT), sem o celular e sem a VPS.
- [x] Anotar latência (`ping`) e uso de CPU (`htop`) durante os testes. — CPU por `/proc/stat` e por processo (`nvpn`, `tailscaled`).

Valores em Mbit/s, ida / volta (`iperf3 -R`). Detalhes e ressalvas em `achados.md`.

| Cenário | LAN direta | Tailscale | nvpn |
|---|---|---|---|
| VM 907 ↔ VM 908, mesmo Proxmox (throughput) | ~16 500 / 16 000 | — (ACL) | ~2 300 / 2 300 |
| Desktop (outra rede) ↔ VM 904 (atrás de CGNAT) (throughput) | — | 1 / 6 (via relay DERP regional) | 101–133 / 8–47 (direto) |
| Latência média, lab | 0,44 ms | — | 1,3 ms |
| Latência média, internet | — | 120 ms (DERP) | 22–43 ms |
| CPU durante o teste | ~50% (2 cores, só o iperf3) | ~10% do `tailscaled` | lab: ~1,5 core do `nvpn` em cada VM; internet: ~0,4 core |

---

## Fase 6 — Recursos extras (opcional)

- [x] **Subnet route:** expor a faixa `10.10.10.0/24` do Proxmox pela rede nvpn e comparar com o que você precisou fazer na ACL do Tailscale. — feito com uma sub-rede falsa (`192.168.250.0/24`) atrás da 906, no lab; resultado: o membro vê a rota mas não a usa (4.1.27, Linux). (achados: *Subnet route*)
- [ ] Sequestro de rota: a 908 (não admin) anuncia `192.168.250.0/25` e rouba o tráfego? — adiado; hoje o membro nem usa rotas anunciadas.
- [x] **Exit node próprio:** usar a VPS como saída para a internet. — feito com a 906 como saída (não a VPS). Funciona sem configuração manual; DNS vai por DoH à Cloudflare; sem kill switch vaza em ~20 s; com kill switch não vaza, mas bloqueia a LAN e falha fechado. (achados: *Exit node na prática*)
- [x] **MagicDNS:** acessar um nó pelo nome. — é um bloco no `/etc/hosts`; no lab, a admin não tem nome. (achados: *MagicDNS*)
- [x] Ler (só ler) como funciona o marketplace de saídas pagas com Cashu. Não é preciso testar com dinheiro. — lido (doc + `discover`): ofertas Nostr kind 37196, canal Spilman em Cashu, cobrança por byte; 8 ofertas reais vistas, 10–1000 sat/GB. (achados: *Saídas pagas com Cashu*)

---

## Candidatas a issue no upstream

O que falhou na 4.1.27 (detalhes em `achados.md`); procurar duplicatas no
repositório antes de abrir:

- subnet route anunciada mas não usada pelo membro;
- kill switch sem exceção para a LAN;
- `repair-network` não remove a regra de drop do kill switch;
- proxy DNS do nvpn não atende DoT (`DNSOverTLS=yes` quebra a resolução);
- `nvpn set` falha logo após `start`;
- celular na troca Wi-Fi → rede celular não se recupera sozinho.

---

## Glossário rápido

| Termo | Significado |
|---|---|
| **Nostr** | Protocolo de eventos assinados distribuídos por relays |
| **Evento** | JSON assinado com a sua chave privada |
| **kind** | Número que diz o tipo do evento |
| **Relay** | Servidor que só recebe e repassa eventos |
| **npub / nsec** | Chave pública / privada no formato legível (NIP-19) |
| **Roster** | Lista de membros da rede nvpn, assinada pelo admin |
| **FIPS** | Camada que realmente carrega o tráfego da rede (o "túnel") |
| **NAT traversal** | Técnicas para dois aparelhos atrás de NAT se conectarem direto |
| **STUN** | Serviço que diz ao aparelho qual é o IP/porta público dele |
| **Double NAT** | Dois roteadores fazendo NAT em sequência (ex.: CGNAT da operadora → roteador local) |
| **Exit node** | Nó que serve de saída para a internet |
