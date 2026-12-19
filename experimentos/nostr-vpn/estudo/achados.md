# Achados do estudo do nostr-vpn

Anotações conforme o roteiro avança. Versão testada: **nvpn 4.1.27**
(FIPS core 0.4.134), em 2026-12-08.

> IPs públicos e da rede nvpn, IDs de rede e nomes de aparelho aparecem
> como marcadores (`<IP do 4G>`, `<IP nvpn>`, `<ID da rede>`, `xxxx-xxxx`…).

## Instalação (Arch)

- O repositório só publica `.deb` e tarball musl; no Arch usei o AUR
  (`nostr-vpn-bin` + `nostr-vpn-cli-bin`). Compilei com `makepkg`,
  inspecionei e só então instalei com `pacman -U`.
- O `.deb` **não tem script de instalação** (`postinst`/`prerm`); o pacote
  instala só binário, ícones, `.desktop` e licença.
- O CLI `nvpn` é **estático (musl)**: zero dependência do sistema.
- Ressalva que fica: hash confere com o GitHub, mas **não há assinatura do
  upstream** nem build reproduzível. Integridade ≠ autenticidade.
- O `nostr-vpn-cli-bin` declara `armv7h` com o sha256 de um arquivo vazio, e
  o asset nem existe na release. Bom exemplo de por que ler o PKGBUILD.

## O que a GUI instala por conta própria (fora do pacman)

- O pacote do AUR não traz serviço nenhum. Mas, ao conectar pela primeira
  vez, a GUI instalou como root:
  - uma **cópia do `nvpn` em `/usr/local/bin/nvpn`**, que nenhum pacote
    possui (`pacman -Qo` não acha);
  - **`/etc/systemd/system/nvpn.service`** (daemon root, `Restart=always`,
    habilitado no boot) e **`nvpn-egress-guard.service`** (roda antes da rede
    subir: "saved egress protection").
- Consequência: quando o AUR atualizar o `/usr/bin/nvpn`, **o daemon continua
  rodando a cópia antiga** de `/usr/local/bin`. E o `nvpn update` existe para
  se autoatualizar direto do GitHub, sem passar pelo pacman.
- O log do daemon (root) é gravado dentro de `~/.config/nvpn/`, com dono root.
- Uma **carteira Cashu** foi criada sozinha (`.config.toml.cashu-wallet-seed.secret`).

## Padrões que vêm ligados

- A interface gráfica cria autostart e liga `launch_on_startup` e
  `autoconnect`: no próximo login a VPN sobe sozinha.
- STUN padrão inclui `stun.l.google.com` e `stun.cloudflare.com` (eles
  aprendem seu IP público). Troquei por `stun.nextcloud.com:443`.
  `stun.iris.to:3478` não respondeu no meu teste.
- Bootstrap da mesh FIPS por `fips1.iris.to` / `fips2.iris.to`, infra do
  autor. O desktop fica conectado a eles mesmo falando direto com a VM
  (`fips_peers: 3 connected (1 direct roster, 2 other)`).
- Relays padrão: `nos.lol`, `offchain.pub`, `relay.damus.io`, `temp.iris.to`.
- "Sem servidor central" vale para **autoridade** (quem entra na rede é
  decidido por assinatura do admin), não para **infraestrutura**: bootstrap,
  STUN e um relay são do autor por padrão.

## Identidade e chaves

- A identidade do aparelho é uma **chave Nostr comum** (secp256k1): a `npub`
  do config é a mesma que o `nak` deriva do `nsec`.
- Boa prática: o `config.toml` guarda só `secret_key = "stored…"`; o `nsec`
  fica num arquivo à parte com `600`. Dá para mostrar o config sem vazar.

## Entrada na rede (join)

- O link `nvpn://join-request/…` é o canal **fora da rede**: leva a chave do
  aparelho, uma identidade/segredo efêmeros do pedido e um rótulo. Não leva
  ID de rede, admin nem relays (`docs/protocol.md`).
- `inspect` mostra a chave em **hex**, não `npub` (é a mesma, NIP-19). E avisa
  para conferir o ID com quem está entrando: é a verificação tipo "safety
  number" do Signal. Sem ela, um link trocado no caminho põe um estranho na
  rede.
- `approve --device` só funciona para pedidos que o **daemon** recebeu; com
  o link na mão é `approve --request-file -`. A aprovação só sai quando o
  daemon do admin está no ar (ela fica numa fila).

## Convivência com o Tailscale (no mesmo desktop)

- **Sem conflito.** Faixas diferentes (`10.44.0.0/16` vs `100.64.0.0/10`).
  O nvpn cria `utun100` e põe uma rota `/32` por peer na tabela `main`; o
  Tailscale fica na tabela 52. Nenhuma `ip rule` nova.
- **DNS:** o Tailscale pega todo o DNS (`~.` no resolved). O nvpn não disputa:
  escreve os nomes `.nvpn` no **`/etc/hosts`**. Funciona, mas é um daemon root
  editando arquivo do sistema; se travar, as linhas ficam (`nvpn
  repair-network`).
- Ping desktop ↔ VM do lab (atrás do NAT da `vmbr2`): ~7 ms, 0% de perda.

## NAT traversal: celular no 4G (Fase 4)

- App Android 4.1.27 (APK de 42 MB; a 4.1.24 tinha 109 MB). Entrou na rede e
  fechou **conexão direta por UDP** com o desktop e com a VM: `udp <IP do 4G>`
  no `nvpn status`, sem passar pelos nós do iris.
- **CGNAT ↔ rede celular**, o pior caso, e ainda assim direto: ~50 ms do
  desktop e ~46 ms da VM até o celular.
- Assimetria resolvida: o ping do desktop/VM → celular funcionava, mas o do
  **Termux** → desktop/VM não. Motivo: o Termux estava **fora da VPN**
  (split tunneling por app no Android). Depois de incluir o Termux, funcionou
  nos dois sentidos. Para conferir: o app de onde se testa precisa estar
  dentro da VPN.

- No app Android, o campo **"Endpoint"** mostra o endereço do **lado de
  dentro** do NAT da operadora (`10.x.x.x:51820`, que é IP privado do
  CGNAT do 4G), e não o público (`<IP público do 4G>:<porta>`) que os peers usam.
  Quem só olha o app pode se confundir.
- O app vem com "Start VPN automatically" ligado e mostra o saldo da carteira
  em moeda fiduciária usando cotações da **Coinbase e da Kraken** (são mais
  requisições para terceiros; dá para desligar em "Show fiat value").
- O Android só permite **uma VPN ativa por vez**: com o nvpn ligado, o
  Tailscale do celular ficou offline. No desktop os dois convivem; no
  celular, não.

- **Troca de Wi-Fi para 4G não se recupera sozinha.** Com o celular no Wi-Fi
  da mesma LAN, o caminho era direto pela LAN (`udp 192.168.18.x:51820`). Desliguei
  o Wi-Fi: o desktop marcou o caminho como `stale` depois de 30 s
  (`link-dead timeout`), tentou de novo o hole punching e recebeu
  `signal timeout waiting for answer`, porque o celular não respondia à
  sinalização. Ficou mais de 2 min fora (`✗ … fips participant stale`, 100% de
  perda), ainda anunciando o endpoint antigo da LAN. Voltou só depois de
  **desligar e ligar a conexão no app do nvpn**, já pelo 4G
  (`udp <IP do 4G>`, ~70 ms). O Tailscale troca de rede (roaming) sem
  intervenção: comparar na mesma situação.

### Comparação com o Tailscale, no mesmo cenário (rede celular ↔ CGNAT)

| | nvpn | Tailscale |
|---|---|---|
| Logo após ligar | direto | **relay DERP regional**; primeiro ping ICMP com 322 ms, pings disco com timeout |
| Depois de ~1 min | direto | **direto** (`direct <IP público do 4G>:6400`) |
| Latência direta | ~50–57 ms | 75 ms (disco) / 100 ms (ICMP), poucas amostras |

- Os dois chegam ao direto no mesmo CGNAT. O Tailscale começa pelo relay e
  só depois sobe para o direto, enquanto o nvpn já estava direto quando
  olhei. A comparação de latência ainda é fraca: são poucas amostras, em
  horários diferentes.
- O mesmo IP público do celular (`<IP do 4G>`) aparece nos dois, com
  portas próximas (`:6400`, `:6410`, `:6411`): é o mesmo conjunto de portas
  do CGNAT da operadora.

## O que vai para os relays públicos (Fase 3)

- **O roster não vai para relay nenhum.** Procurei eventos do admin nos 4
  relays: nada de roster. Segundo o `docs/protocol.md`, o roster assinado é
  entregue por **FIPS-TCP**, ponto a ponto, com recibo. O roteiro supunha o
  contrário.
- O que vai, e é público:
  - **kind 37195** (`fips-overlay-v1`, addressable, expira em 1 h): anúncio de
    endpoint. No meu caso `"addr":"nat"`, sem IP; inclui a lista de STUN
    (confirmou que a troca para o Nextcloud pegou).
  - **kind 7368** (`type=rating`, `scope=fips.peer`): cada nó publica
    **notas dos peers com quem fala**, com `rater`, `subject`, `srtt_ms`, perda
    e goodput.
- **Vazamento de metadados:** os eventos 7368 mostram, para qualquer um, que
  a `npub` do meu desktop e a `npub` da VM são peers com **7 ms** de
  latência (estão perto um do outro) e que ambos falam com os nós do iris
  (~200 ms). Não revela IP nem a rede privada, mas monta o **grafo de quem
  fala com quem**, com dica de geografia. Num `temp.iris.to` havia 165
  autores diferentes publicando esse kind.
- **O tráfego da rede privada não passa por relay nem pelo iris.** O
  `nvpn status` mostra o caminho por peer: `udp <IP público da VM>:<porta>
  srtt=7ms`. O desktop nunca vê o IP interno da VM (`10.60.0.104`), só o
  endereço público que o NAT abriu: é hole punching funcionando.
- Com o nó A (desktop) e o nó B (VM) atrás do mesmo NAT, a latência é de
  7 ms, e não abaixo de 1 ms: os pacotes vão até o NAT da operadora e voltam
  (*hairpin*), não ficam na LAN.

## Hole punching atrás de CGNAT (Fase 3)

- Atrás de CGNAT, consultas STUN repetidas da mesma máquina podem devolver
  **IPs públicos diferentes a cada fluxo**, sorteados de um conjunto da
  operadora, com portas aleatórias: a mesma máquina aparece na internet com
  IPs diferentes ao mesmo tempo. Os outros sinais de CGNAT: saltos com IP
  privado no `tracepath` antes do primeiro IP público e o IP WAN do roteador
  na faixa `100.64.0.0/10`, reservada para CGNAT. Curiosidade: o Tailscale
  usa essa mesma faixa para os IPs da tailnet.
- Primeira impressão: pior caso (*IP pooling* arbitrário; a RFC 4787
  recomenda que o mesmo cliente saia sempre pelo mesmo IP).
- **Correção, pelo `tailscale netcheck`:** `MappingVariesByDestIP: false`.
  Cada **socket** mantém o mesmo IP:porta público para qualquer destino
  (*endpoint-independent mapping*); o IP só muda entre sockets diferentes,
  e uma consulta STUN avulsa abre um socket novo a cada vez. É esse
  comportamento por socket que importa para o hole punching, e por isso ele
  funciona. Um CGNAT assim é "fácil" nesse sentido.
- Para capturar o tráfego: o nvpn **escuta** na `51820`, mas fala com os
  peers por uma porta UDP efêmera na interface de saída. Filtrar pela
  `51820` pega 0 pacotes; o `nvpn status` só mostra o lado remoto.
- **Captura com ping (15 s):** cerca de 220 pacotes UDP entre a porta
  efêmera e `IP_público_da_VM:<porta>`, **só UDP criptografado**, nenhum
  ICMP visível. Não dá para apontar quais pacotes são o ping: eles se
  misturam ao tráfego de fundo.
- **Mesmo parado, o túnel conversa bastante:** cerca de 15 pacotes/s entre
  dois nós, incluindo um pacote de 1071 bytes que chega a cada 1 s cravado.
  Vale medir no celular (bateria e dados).
- Na mesma captura apareceu o **Tailscale** (porta 41641) fazendo a mesma
  coisa: testando vários endereços candidatos do conjunto do CGNAT (IPs e
  portas diferentes) até um responder. É o hole punching dele (disco),
  visível em paralelo.
- Consequência: atrás de CGNAT, port forward e UPnP/NAT-PMP/PCP no roteador
  não adiantam, porque o NAT que manda é o da operadora.

## O roster por dentro e o teste de um não-admin (Fase 3.3)

- O roster **é um evento Nostr comum**: kind **30388** (addressable),
  `d` = ID da rede, `app=nostr-vpn/shared-roster`, uma tag `member` por
  aparelho, uma tag `admin` e uma tag `alias` por nome, com `content` vazio.
  É assinado pelo admin. Cada nó guarda o seu em `signed-rosters.json`; ele
  nunca vai para os relays.
- Na VM (não-admin): `nvpn add-admin --device <chave> --publish`
  **mudou o config local da VM** (a lista `admins` ganhou a chave nova), mas
  **não gerou um roster novo**: o roster guardado continua o do admin, com o
  mesmo `created_at`. O desktop não mudou nada, e a VM continuou conectada.
- Efeito colateral: a VM passou a tentar se conectar ao "admin" falso
  (`Retry connection initiation failed peer=npub10xlx…`). O config local e o
  roster assinado ficam divergentes, e nenhum comando avisa.
- Usei como "admin falso" a chave pública da chave privada `1` (o ponto G do
  secp256k1).
- A fila de pubsub da VM tinha **ofertas de saída paga** (kind 37196) de
  desconhecidos: país, ASN, preço em msat/GB, mints Cashu e IP do endpoint.
  Isso é o marketplace de exits chegando sem ninguém pedir.

- **Remover um aparelho funciona dos dois lados:** `remove-device --publish`
  no admin gerou um roster novo (`created_at` maior). A rede sumiu do config
  da VM ("removing the local device removes that network locally"), as linhas
  do `/etc/hosts` saíram e o ping parou nas duas direções.
- Sobra na VM: a `utun100` continua no ar com o IP antigo (`<IP nvpn>`),
  mesmo sem rede. É estado órfão até reiniciar o daemon (`repair-network`).

## Entrada pelo link: quem tem o link escolhe a rede (leitura do código)

Leitura do `docs/protocol.md` ("Join Approval") e do código no commit
`7491451` (17/12, mais novo que a 4.1.27 testada). **Não testado.**

- Ao receber a resposta a um pedido, o aparelho confere
  (`apply_nostr_join_roster`, em `join_requests.rs`): o segredo do pedido
  bate (comparação simples, em `fips_control.rs`), a assinatura é válida, o
  aparelho está no roster e quem assinou está na lista de admins **do próprio
  roster**.
- O aparelho não conhece o admin de antemão: o link não leva rede, admin
  nem relays. Então quem tem o link pode criar uma rede própria, aprovar e
  levar o aparelho para ela. Ninguém entra na rede certa sem a chave do admin
  certo, mas o aparelho pode acabar na rede errada.
- Consequências: o link é um **segredo** (vazou, alguém pode responder antes
  do admin), e o aparelho deve conferir no `status` em qual rede e com qual
  admin entrou. A conferência do `inspect` protege o admin; esta protege
  quem entra.
- O documento chama o link de "short-lived", mas o pedido novo nasce sem
  validade (`expires_at: None`); pelo comentário do código, o segredo é
  revogado quando um roster é aplicado. Ou seja, o link valeria até ser usado.
- Falta confirmar na prática: roteiro, Fase 3, "Admin intrusa".

## Entrar de novo sem link: `join-manual`

- `join-manual` **não envia pedido**: só grava no config da VM "a rede é X e
  o admin é Y". O admin precisa fazer `add-device` com a `npub` da VM. São
  três dados trocados fora da rede, nos dois sentidos (no link era um só).
  Mais conferência: duas chaves precisam chegar certas.
- A GUI tem o mesmo fluxo ("For Manual Join": Admin Device ID + Network ID +
  campo para o Device ID de quem entra). Ela mostra o Network ID como
  `xxxx-xxxx`, com hífen; no config é `xxxxxxxx`.
- **Bug encontrado (corrida config × daemon):** com o daemon da VM rodando, o
  `join-manual` gravou o config, mas o daemon, ainda com o estado antigo em
  memória, **regravou o arquivo por cima** e a rede sumiu.
- Ao mesmo tempo, o admin ficou reenviando o roster ligado ao **pedido
  antigo** (o do link), e a VM recusando em loop:
  `ignoring invalid FIPS join roster … join roster targets a different join
  request`. A "caixa de saída durável" do admin não percebe que o pedido
  mudou.
- Correção: `nvpn stop` → `join-manual` → `nvpn start --daemon` na VM.
  Voltou a funcionar (ping nos dois sentidos, ~7 ms). Mas, **mesmo com a rede
  funcionando**, o admin continua reenviando o roster do pedido antigo
  (~1 por segundo) e a VM continua recusando: a caixa de saída não esvazia
  sozinha.
- A fila de entrega fica em `config.toml.join-roster-outbox/`: um `.json` (o
  roster assinado) e um `.pending` por destinatário. Enquanto existir, a GUI
  mostra o aparelho como **"Joining" / "Waiting for this device to confirm
  the network"**, mesmo com a rede funcionando. A GUI não tem botão para
  cancelar uma entrega pendente.
- **Resolvido:** com o daemon parado, movi os dois arquivos da fila para um
  backup e subi o daemon de novo. O loop parou (0 linhas novas na VM) e a rede
  continuou funcionando.
- O botão liga/desliga da GUI **não reinicia o daemon** (mesmo PID antes e
  depois); é só pausar/retomar. O loop do roster antigo continuou (~1 por
  segundo).
- **`nvpn status` engana:** no desktop a VM aparecia `✓ reachable`, mas o
  ping falhava, porque a VM não se considerava na rede. "Reachable" quer dizer
  que existe link FIPS, não que o outro lado aceitou a rede privada.

- Proteção contra `created_at` no futuro: o protocolo diz que roster
  "far-future" é ignorado ou rejeitado. A testar na Fase 3.

## Sem relays e sem iris: o túnel sobrevive? (Fase 4)

Teste: bloqueei no desktop, com nftables (`bloqueio-relays.nft`, tabela
própria), os IPs dos 4 relays Nostr e dos nós FIPS do iris (`fips1`, `fips2`,
que também é o `stun.iris.to`). Peers: VM do lab e celular no 4G.

- **Túnel já estabelecido: sobrevive.** Em 3 min de bloqueio, foram 180/180
  pings para o celular (4G, ~65–80 ms) e 180/180 para a VM, sem nenhuma
  perda. O caminho de cada peer não mudou: continuou `udp <IP público>:<porta>`
  direto.
- O `nvpn status` mostra o efeito: `fips_peers` caiu de `4 connected
  (2 direct roster, 2 other)` para `2 connected (2 direct roster, 0 other)`.
  Os "2 other" eram os nós do iris, e os dois "direct roster" são os meus
  aparelhos.
- O daemon fica tentando voltar a falar com o iris a cada ~3 s, por todos os
  transportes: `wss://fips1.iris.to/fips`, `wss://fips2.iris.to/fips` e UDP
  `:51820` no IPv6 do fips1 (`Transport connect failed` /
  `Failed to send handshake message`). É barulho no log, mas não afeta o
  tráfego.
- Conclusão parcial: relays e iris servem para **descoberta e sinalização**.
  O dado em si não passa por eles, e o túnel aberto não depende deles.
- **Túnel novo (restart do daemon com o bloqueio ativo): não sobe.** Depois
  de `systemctl restart nvpn`, o daemon disse `seeded 10 recently-connected
  peer endpoint(s)`, ou seja, tentou os endereços conhecidos. Mesmo assim,
  ficou mais de 4 min com `fips_peers: 0 connected` e os dois peers em
  `✗ pending (fips link pending)`, com 100% de perda no ping.
- Por quê (hipótese coerente com o CGNAT da Fase 3): os três aparelhos estão
  atrás de NAT. Com o restart, o desktop abre um socket novo e ganha outro
  mapeamento público no NAT dele. Os peers continuam mandando para o
  mapeamento antigo, e o NAT do celular e o da VM só aceitam pacotes do
  endereço antigo do desktop. Para furar os dois NATs de novo, os dois lados
  precisam se coordenar (trocar endereços e mandar pacotes ao mesmo tempo), e
  essa sinalização passa pelos relays/iris, que estavam bloqueados.
- Contadores do nftables só na fase do túnel já aberto (~3 min): 2172
  pacotes de saída rejeitados para o iris (v4) e 81 para os relays (v4).
  IPv6: zero nos dois, embora o daemon tente o IPv6 do fips1 (causa não
  confirmada).
- **Resumo:** o túnel em uso não precisa de relay. Já
  **estabelecer** um túnel (ou restabelecer, depois de um restart ou de uma
  troca de rede) precisa, quando os dois lados estão atrás de NAT. Isso vale
  também para o Tailscale: sem o servidor de coordenação e sem DERP, peers
  novos atrás de NAT não se encontram.
- **Controle (bloqueio removido): ~46 s para voltar.** Primeiro os dois peers
  voltaram `via mesh`, passando pelos nós do iris (`fips_peers: 2 connected
  (0 direct roster, 2 other)`, VM com srtt de 409 ms). Segundos depois,
  subiram para direto: `udp <IP do 4G>:6405` e `udp <IP da VM>:26002`. As
  **portas públicas mudaram** (eram `:62465` e `:17876`), o que confirma que o
  restart gerou mapeamentos novos nos NATs e que o caminho antigo não servia
  mais.
- Ordem observada: sinalização pelos relays/iris → tráfego retransmitido pela
  mesh do iris → hole punching → direto. É o mesmo desenho do Tailscale
  (coordenação → DERP → direto), só que descentralizado: a coordenação vai por
  relays Nostr e o "DERP" é qualquer nó FIPS. Aqui, na prática, os nós
  padrão são do autor.

## Roster com `created_at` no futuro (leitura do código, 2026-12-09)

- O `docs/protocol.md` diz que atualizações "far-future" são ignoradas ou
  rejeitadas, mas não dá limite numérico.
- No código (`master`), não achei essa checagem: `SignedRoster::verify()`
  (`fips_control.rs`) confere kind, `content` vazio, assinatura e tags, sem
  comparar com o relógio. `SignedRosterStore::upsert` (`signed_rosters.rs`)
  troca o roster guardado sempre que o novo tem `created_at` maior.
- Nenhum teste cobre timestamp no futuro, e não há issue sobre isso.
- Ressalva: li só esses dois arquivos; a checagem pode estar no daemon/sync.
  Falta confirmar na prática. Se confirmar, é material para issue no projeto.

### Teste na prática (2026-12-09): a checagem existe, com tolerância de 10 min

- Método: em vez de forjar um roster, **atrasei o relógio da VM** (membro) em
  1 dia, com o NTP desligado. Assim, o roster legítimo do admin passa a estar
  "no futuro" para ela. Só o lab foi mexido; o desktop (admin) ficou com o
  relógio certo.
- **A VM rejeitou:** `ignoring invalid FIPS roster from <admin>: shared roster
  timestamp is too far in the future`, 3 vezes em ~1 min (o admin reenvia o
  roster de tempos em tempos).
- **Corrige a leitura do código acima:** a checagem existe, só não está em
  `SignedRoster::verify()` nem no `upsert`. Lição: ler
  dois arquivos não basta para afirmar que algo "não existe".
- **Limite medido: 600 s.** Com o roster 600 s à frente do relógio local, ele
  é aceito; com 601 s, é rejeitado. Medi pelo `nvpn status`, que revalida o
  roster guardado contra o relógio. É a mesma mensagem de erro do caminho de
  recebimento, mas não testei o limite exato nesse caminho.
- Consequência: um admin não consegue "congelar" a rede com um roster datado
  de 2100. No pior caso, um roster até 10 min no futuro faz os seguintes serem
  ignorados por até 10 min, até o relógio alcançar. O teste B (injetar um
  roster de 2100 na VM) perdeu o sentido: o próprio carregamento já o
  rejeitaria.
- **Efeitos colaterais do relógio errado no membro:**
  - `nvpn status` **falha inteiro** (`Error: shared roster timestamp is too
    far in the future`), sem mostrar nada. Um relógio desajustado derruba o
    diagnóstico justamente quando ele mais faria falta.
  - O salto de relógio foi lido como **suspensão/retomada** (`sleep/wake
    detected`) e o daemon reiniciou a mesh. O caminho direto caiu e o tráfego
    passou `via mesh` pelos nós do iris (~430 ms, contra ~40 ms direto).
  - A rede privada **continuou funcionando** (ping 3/3 pela mesh), mesmo com o
    roster rejeitado.
- Recuperação: religando o NTP, em menos de 1 min a VM voltou direto
  (~22–28 ms), o `status` voltou e não houve mais rejeições.
- Conclusão: é o mesmo cuidado de qualquer sistema baseado em assinatura com
  data (TLS, TOTP, Kerberos). **Relógio sincronizado é requisito**, não detalhe.

### Revogação atrasada por relógio (teste 2026-12-09)

Pergunta: se o relógio de um membro estiver atrasado mais de 10 min, ele
continua aceitando um aparelho que o admin já removeu?

- Papéis: desktop = admin (relógio certo); **celular = membro com o relógio
  1 h atrasado** (ajuste manual no Android); **VM = aparelho removido**.
- `remove-device <VM> --publish` no admin. Primeira observação: a VM,
  rodando software honesto e com o relógio certo, recebeu o roster e **apagou
  a rede do próprio config**. Restaurar o config não adianta: o admin reenvia
  a remoção e ela obedece de novo.
- Para simular um aparelho que **não aceita** ser removido, atrasei também o
  relógio da VM em 1 h: a remoção virou "roster do futuro" para ela, e ela
  seguiu com o roster antigo. O mesmo truque serve dos dois lados.
- Resultado:

| De → para | Resultado |
|---|---|
| VM removida → celular atrasado | **5/5** (pela mesh, ~490 ms) |
| celular atrasado → VM removida (Termux) | **responde** |
| VM removida ↔ desktop (relógio certo) | 0%, cortada |

- **Controle:** com o celular de volta no horário automático, em 1–2 min o
  ping da VM para ele caiu para **0/5**. Era o relógio que mantinha a VM
  aceita.
- Detalhe: mesmo cortada, o `nvpn status` da VM mostrava o celular como `✓`.
  De novo: "reachable" é link FIPS, não aceitação na rede privada.
- **Conclusão:** a tolerância de 10 min impede forjar e impede "congelar" a
  rede com datas distantes. Mas, se alguém consegue **atrasar o relógio de um
  membro** (NTP sem autenticação numa rede hostil, ou um aparelho com relógio
  errado), esse membro deixa de receber atualizações do roster, **inclusive
  revogações**. Um aparelho removido continua falando com ele até o relógio
  ser corrigido. Não é forja; é negar a atualização.
- O mesmo vale para o aparelho removido: se ele atrasa o próprio relógio,
  ignora a remoção e continua se achando membro. Isso só funciona com quem
  ainda tem o roster antigo.
- Mitigação: NTP autenticado (NTS) nos aparelhos. Sugestão para o projeto: o
  `nvpn status` avisar "relógio fora de sincronia" e o app mostrar quando um
  roster foi rejeitado por data.
- Restauração: `add-device <VM> --publish` no admin, NTP religado e config
  restaurado na VM. Ping direto de volta (VM ↔ celular ~16 ms, VM ↔ desktop
  ~34 ms). O `remove-device` também apagou o alias `vm-lab` no desktop; recoloquei
  à mão.

#### Repetição na rede isolada do lab (2026-12-09)

Mesmo teste, sem celular e sem a rede real: rede só do lab (`<ID da rede>`), com
a 906 como admin (relógio certo), a 907 como membro (relógio −1 h, no papel
do celular) e a 908 como alvo (relógio −1 h, no papel da VM removida).

| De → para | Linha de base | 907 e 908 atrasadas, 908 removida | Controle: 907 com NTP |
|---|---|---|---|
| 907 → 908 | 3/3 | **5/5** | 0/5 |
| 908 → 907 | 3/3 | **5/5** | 0/5 |
| 906 (admin) ↔ 908 | 3/3 | 0/3 | — |
| 907 → 906 | — | 3/3 | 3/3 |

- **Resultado igual ao do celular.** O membro atrasado ignorou a remoção (8
  linhas `too far in the future` no log) e manteve a 908 no config. Com o
  NTP de volta, em menos de 90 s, a 908 saiu do config da 907 e o ping caiu.
- Aqui o alvo não precisou de truque extra: como o relógio dele já estava
  atrasado **antes** da remoção, ele rejeitou o roster de remoção (4
  rejeições) e continuou se achando membro. Na rede real, a VM estava com o
  relógio certo na hora da remoção e obedeceu.
- Duas máquinas independentes (celular Android e VM Linux) deram o mesmo
  comportamento. Não é coisa do Android: é o nvpn (o mesmo código nos dois).
- Restauração: rollback das três para o snapshot `rede-montada` e daemon
  ligado à mão, conforme o README do experimento no `lab`.

## Desempenho (Fase 5, 2026-12-09)

Ferramentas: `iperf3` (11 s, ida e volta com `-R`), `ping` (20 pacotes) e CPU
lida de `/proc/stat` e por processo (`nvpn`, `tailscaled`) durante cada teste.
O celular ficou de fora.

### No lab: VM 907 ↔ VM 908 (mesmo Proxmox, 2 cores, 768 MB)

| Caminho | Latência | Ida / volta | CPU |
|---|---|---|---|
| LAN direta (`vmbr2`) | 0,44 ms | 16 568 / 16 069 Mbit/s | ~50% total, `nvpn` 3% |
| nvpn | 1,3 ms | 2 307 / 2 300 Mbit/s | `nvpn` **~150–160% (1,5 core) em cada VM**, ~85% total |

- O nvpn entrega ~14% da LAN virtual e é **limitado pela CPU**: o processo
  ocupa 1,5 dos 2 cores das duas pontas. A "LAN" aqui é cópia de memória
  entre VMs do mesmo host, ou seja, o teto é irreal. A conclusão que vale é que
  o túnel do nvpn custa caro em CPU: ~2,3 Gbit/s por 1,5 core.
- **Tailscale não deu para medir no lab:** a ACL da tailnet deixa o `tag:lab`
  ser acessado pelos meus aparelhos, mas não deixa `tag:lab` falar com
  `tag:lab` (`tailscale ping` → `no matching peer`). Não mexi na ACL. É a
  segmentação funcionando como foi desenhada.

### Pela internet: desktop (rede Wi-Fi compartilhada) ↔ VM 904 (atrás de CGNAT)

| Caminho | Latência | Ida / volta (desktop → 904 / 904 → desktop) | CPU |
|---|---|---|---|
| nvpn, direto (2 rodadas) | 22–43 ms | **101–133 / 8–47 Mbit/s** | `nvpn` ~35–40% de um core |
| Tailscale via **relay DERP regional** | 120 ms | **1 / 6 Mbit/s** | `tailscaled` 3–10% |

- **Nesta rede, o nvpn fechou caminho direto e o Tailscale não.** Com o nvpn
  pausado, o Tailscale ficou no relay DERP em todas as tentativas (~1,5 min),
  mesmo com o `netcheck` mostrando NAT "fácil" (`MappingVariesByDestIP:
  false`) e UDP liberado. Não descobri por quê; é a situação inversa do
  celular no 4G, em que o Tailscale chegou ao direto depois de ~1 min.
- O DERP deu ~1 Mbit/s: relay é caminho de emergência, não de dados. A
  diferença de 100× é sobre o **caminho** (direto × relay), não sobre o
  protocolo.
- A assimetria do nvpn (volta bem menor, com muitas retransmissões) deve ser
  o **upload do link da 904**, por onde ela envia. Entre as duas
  rodadas a volta foi de 8 para 47 Mbit/s: o cliente estava em rede Wi-Fi
  compartilhada, então dá para confiar na ordem de grandeza, não no número
  exato.
- **Achado: o Tailscale passou por dentro do nvpn.** Com os dois ligados, o
  `tailscale ping` respondeu `via <IP nvpn>:41641`: o Tailscale descobriu
  o IP do nvpn da 904 como endpoint candidato e encapsulou o tráfego dele
  dentro do túnel nvpn. É VPN dentro de VPN sem ninguém pedir. Quem tem os
  dois instalados deve saber que a medição (e o caminho) de um pode depender
  do outro. Medi esse caminho também, mas o nvpn ainda estava `via mesh`
  logo depois do `resume`, então o número (0 / 24 Mbit/s) não vale.
- `nvpn pause` / `resume` funcionam pelo CLI. Depois do `resume`, o caminho
  voltou primeiro pela mesh do iris e, em ~1 min, para direto.

## MagicDNS e recursos extras (Fase 6, 2026-12-09, rede do lab)

### MagicDNS

- O "MagicDNS" do nvpn é um bloco no `/etc/hosts` (`# BEGIN nostr-vpn
  MagicDNS … # END`), reescrito pelo daemon. Os nomes saem das **tags
  `alias` do roster assinado**.
- **A admin não tem nome na rede.** Na 907, `ping lab-nvpn-alvo.nvpn`
  funciona, mas `ping lab-nvpn-admin.nvpn` dá `Name or service not known`. O
  roster tem `alias` só para os aparelhos que a admin aprovou; o `node_name`
  da própria admin fica no config local dela e nunca entra no roster. No
  Tailscale, cada aparelho informa o próprio nome e todos aparecem.
  **Ressalva:** na rede real, criada pela GUI, a admin tem nome
  (`<desktop>.nvpn` no `/etc/hosts` do desktop). A falta de nome parece ser
  do fluxo pelo CLI, não do protocolo.
- `resolvectl query` também resolve, com `Data from: synthetic`: o
  systemd-resolved lê o `/etc/hosts` (`ReadEtcHosts=yes`) e monta a resposta
  localmente. Nenhum servidor DNS conhece `.nvpn`, então containers (que não
  herdam o `/etc/hosts` do host) e quem pergunta direto a um servidor DNS
  (`dig @1.1.1.1`) não resolvem esses nomes. Navegadores funcionam: Chromium e
  Firefox consultam o `/etc/hosts` mesmo com DoH ligado. O Tailscale tem um DNS de verdade
  em `100.100.100.100`.

### Subnet route (lab: a 906 anuncia uma sub-rede falsa)

Montagem: na 906 (admin), um namespace `fakenet` com `192.168.250.2`, atrás
de um veth `192.168.250.1`. Assim, nenhuma rede real fica exposta.
`nvpn set --advertise-routes 192.168.250.0/24` + `reload`.

- **Rota não passa por aprovação.** Pelo `docs/protocol.md`, rotas
  "deliberately not roster fields": cada aparelho anuncia as suas em frames de
  capacidade autenticados, que expiram. O roster não tem tag de rota e, no
  código lido, não achei checagem de admin. No Tailscale, o aparelho anuncia,
  o admin aprova no painel e a ACL decide quem usa.
- A 907 **vê** a rota (`routes=192.168.250.0/24` no `status` do peer 906),
  mas **não a instala no kernel**: `ip route get 192.168.250.2` continua indo
  pela `eth0`. Não existe opção de "aceitar rotas" no CLI. Pelo código
  (`tunnel_config.rs`), as rotas que o nvpn põe no kernel são só os `/32` dos
  peers e a rota padrão de exit node.
- **Mesmo com a rota posta à mão** (`ip route add 192.168.250.0/24 dev
  utun100` na 907) e com `ip_forward=1` na 906, o ping falha. O `tcpdump`
  mostra os pings saindo da `utun100` da 907, mas **nada chega à 906**. No fio
  (`udp port 51820`, pacotes > 1000 bytes), uma rajada de 200 pings de 1000
  bytes para a sub-rede gerou só ~31 pacotes grandes saindo da 907 (o tráfego
  de fundo); a mesma rajada para o IP nvpn da 906 gerou ~431. **O nvpn da 907
  descarta o pacote**, sem log.
- Conclusão (4.1.27, Linux): **a sub-rede anunciada aparece no status, mas
  não é usada no plano de dados do membro.** Material para issue no projeto:
  a rota anunciada aparece como se valesse, e não vale. O que falta confirmar
  é se isso funciona em outra plataforma (o código das rotas recebidas não foi
  lido inteiro).
- Detalhe de medição: o campo `fips_bytes_sent` do `status --json` não conta
  o tráfego de dados (200 pings de 1000 bytes que funcionaram somaram só
  +8 KB). Para medir, só no fio.
- Entre 907 e 906 o túnel usa **IPv6 link-local** (`fe80::…:51820`), não o
  IPv4 da LAN. Um filtro `tcpdump host 10.60.0.106` não pega nada.

### Exit node: estado de partida (lab, 2026-12-09, logo após o rollback para `rede-montada`)

- Saída paga desligada por padrão: o `status --json` mostra `paid_exit.role: "seller"`
  e preço `free`, mas `paid_exit.enabled: false`. Então "seller" é só o papel
  configurado; o nó **não** se oferece como saída grátis sem alguém ligar isso.
  (Resolve a dúvida aberta no teste de subnet route.)
- Também por padrão: `advertise_exit_node = false`, `exit_node_leak_protection = false`
  (kill switch desligado) e `exit_dns.mode = automatic`, com a **Cloudflare**
  pré-configurada como provedor DoH. Falta ver no teste se o modo `automatic`
  manda mesmo o DNS para a Cloudflare: num projeto focado em privacidade, isso
  seria um padrão discutível.
- A 906 está com `net.ipv4.ip_forward = 0` antes do teste: vale ver se o nvpn
  liga o encaminhamento sozinho ao anunciar a saída.

### Exit node na prática (lab: 907 sai pela 906, 2026-12-09)

Comandos: na 906 `nvpn set --advertise-exit-node true`; na 907
`nvpn set --exit-node <npub da 906>` (+ `nvpn reload` nos dois).

- **A saída liga o encaminhamento sozinha.** Depois do anúncio, a 906 passou a
  `ip_forward = 1` e ganhou (via iptables-nft) um `FORWARD` utun100↔eth0 e um
  `MASQUERADE` para `10.44.0.0/16` saindo pela eth0. Nada manual, ao contrário
  do subnet route.
- **No membro é policy routing, não a rota principal.** A `main` da 907 continua
  com `default via eth0`; o nvpn cria regras (`ip rule` 100–110) e a tabela
  `20054` com `default dev utun100`. Por isso `ip route` parece igual e só
  `ip route get 1.1.1.1` mostra `dev utun100 table 20054`. O tráfego do próprio
  nvpn leva a marca `0x4e56` e vai pela `main`, para não entrar no túnel.
- **Prova no fio:** 907 pinga 1.1.1.1 → na eth0 da 907, 0 pacotes; na eth0 da
  906, `10.60.0.106 > 1.1.1.1` (já com NAT). O teste de "qual é o meu IP" não
  serve aqui porque as VMs saem pelo mesmo NAT.
- **DNS da saída: Cloudflare, confirmado.** O nvpn sobe um resolvedor local em
  `127.0.0.55:53` (UDP e TCP), põe `~.` no link utun100 do systemd-resolved, e
  no modo `automatic` manda as consultas por **DoH para 1.1.1.1:443, através da
  saída** (visto na eth0 da 906). Ou seja: a Cloudflare vê todas as consultas
  de quem usa a saída, por padrão. Dá para trocar (`--exit-dns-doh-provider
  quad9|custom` ou `--exit-dns-mode through_exit`).
- **Conflito com DNS-over-TLS forçado.** As VMs do lab têm `DNSOverTLS=yes` no
  resolved. O resolved então tenta `127.0.0.55:853`, que o nvpn não escuta, e
  **toda resolução de nome falha** enquanto a saída está ativa. No mesmo
  momento a eth0 da 907 mostrou conexões DoT diretas para Quad9 e Cloudflare
  (porta 853), fora do túnel; a causa exata não foi isolada. Quem endurece o
  DNS do sistema com DoT quebra o nvpn com saída.

#### Kill switch (`exit_node_leak_protection`)

- **Desligado (padrão), queda curta da saída (`nvpn pause` na 906 por 10 s):**
  não vazou. O nvpn **segurou os pacotes** e entregou tudo quando a 906 voltou
  (respostas de ping com 11 s, 10 s, 9 s… de atraso), nada pela eth0.
- **Desligado, queda longa (`nvpn stop` na 906):** em **~20 s** a 907 troca a
  rota para `via 10.60.0.1 dev eth0` e o tráfego **sai direto, sem aviso** (o
  pacote aparece na eth0 da 907 com o IP dela). Mecanismo: a tabela `20054` tem
  `throw default`, que devolve a decisão para a `main` quando a rota do túnel
  some. Quando a 906 volta, a 907 retorna à saída sozinha.
- **Ligado:** o nvpn cria a tabela `inet nvpn_egress` com uma chain `output`
  `policy drop` que só aceita `lo`, a marca `0x4e56`, a `utun100` e DHCP; e
  troca o `throw default` por `unreachable default`. Com a 906 parada por 90 s:
  **0 pacotes saíram**, ping 100% perdido. Funciona.
- **Mas bloqueia a LAN inteira.** Não existe exceção para a rede local: as
  respostas do SSH pela eth0 são rejeitadas e **a máquina fica inacessível**
  pela LAN (foi assim que a 907 sumiu no meio do teste; só voltou pelo
  `qm guest exec` do Proxmox). Pela regra, também corta o Tailscale da máquina
  (não testado). O Tailscale
  tem `--exit-node-allow-lan-access`; o nvpn 4.1.27 não tem equivalente.
- **Falha fechada.** Com a proteção ligada, `nvpn stop` e até `kill -9` no
  daemon deixam a regra de drop no lugar: sem internet e sem LAN até o nvpn
  voltar com a proteção desligada. `nvpn repair-network` responde "network
  state already clean" **e não remove** a regra. Bom para o kill switch, ruim
  se você só tem SSH para chegar à máquina.
- Logo depois de `nvpn start`, o `nvpn set` falhou duas vezes com "daemon did
  not acknowledge control request within 10s" e reverteu a config; foi preciso
  parar o daemon e editar o `config.toml` à mão.

### Saídas pagas com Cashu (só leitura, 2026-12-09)

Fontes: `nvpn paid-exit --help`, `paid-exit status`/`discover` na 908 (nenhum
dos dois gasta nem publica nada), README e `docs/protocol.md` do repositório
(commit `c1ae1fe`, 08/12).

**Como funciona, em uma frase por etapa:**

1. **Oferta:** o vendedor publica um evento Nostr assinado, **kind 37196**,
   com preço em msat/GB, mints Cashu aceitos, prazo do canal, país/ASN/tipo de
   rede declarados e às vezes um endpoint `IP:porta`. A oferta não dá entrada
   no roster de ninguém.
2. **Escolha:** manual (`paid-exit buy <oferta>`) ou automática, por qualidade
   medida, avaliações de autores confiáveis e preço. Avaliações são outro
   evento, **kind 7368**, publicado com a identidade pública de quem avalia
   (`rate --publish`).
3. **Pagamento:** o comprador abre um **canal Spilman em Cashu** (canal de
   pagamento de mão única: trava ecash num mint, e vai assinando atualizações
   de saldo conforme usa). Teto padrão do canal: 1000 sat; expira em 1 dia.
4. **Cobrança por byte:** upload conta na hora; resposta UDP só de fluxo que o
   comprador abriu; download TCP só depois do ACK, sem cobrar retransmissão.
   Há 1 MB grátis de teste e 256 KB de tolerância se o pagamento atrasar.
5. **Liquidação:** o vendedor recolhe sozinho depois de 12 h; se não recolher,
   o comprador pode pegar o dinheiro de volta depois de 24 h.
6. **Isolamento:** o comprador **não** entra na rede privada do vendedor; a
   saída paga recusa destinos privados, loopback, link-local, multicast e a
   própria malha.

**O mercado existe de verdade.** Em ~30 s a 908 recebeu **8 ofertas** e 12
avaliações pela malha FIPS (pubsub), sem eu pedir nada a relay nenhum:

| Preço (sat/GB) | Onde / tipo declarado | Mints |
|---|---|---|
| 10 | sem país, "residential" | só `testnut` (mint de **teste**, ecash sem valor) |
| 15 | US, residential | 4 mints públicos |
| 20 | sem país | minibits |
| 20 / 25 | IE, datacenter (IP público na oferta) | macadamia / 4 mints |
| 25 | US, datacenter, ASN 63949 (Linode/Akamai) | 4 mints |
| 100 | SG, datacenter | minibits |
| 1000 | FI | `http://cashu-mint:3338` (nome interno: oferta quebrada) |

Referência: 25 sat/GB é uma fração de centavo de dólar por GB. Nenhuma oferta
tinha avaliação (`rating_score: null`).

**Pontos-chave:**

- **Dois lados de confiança diferentes.** Você confia no **mint** (ele guarda o
  bitcoin de verdade; se sumir, o ecash vira nada) e no **vendedor** (ele vê
  todos os IPs de destino, horários e volume, e o SNI do TLS). O próprio doc
  diz: "use HTTPS para dados sensíveis". É a mesma confiança de uma VPN
  comercial, só que com um desconhecido de npub, sem empresa nem contrato.
- **"Residential" e país são declarados pelo vendedor.** O `paid-exit probe`
  existe justamente para medir o IP real e o país/ASN por GeoIP depois.
- **Vender a própria internet tem risco jurídico.** Quem vende a conexão de
  casa empresta o seu IP para tráfego de estranhos (abuso sai no seu nome).
  As ofertas "residential" fazem exatamente isso.
- **Privacidade do comprador (leitura, não testado):** o vendedor guarda o
  `buyer_npub` da sessão; não achei identidade descartável por compra. Se for
  a chave do aparelho, o vendedor consegue ligar todas as compras ao mesmo
  aparelho. Vale confirmar antes de afirmar.
- **Esclarece o "seller" do status:** todo nó vem com `role: seller` e preço
  0, mas `enabled: false`. Nada é vendido nem anunciado sem `paid-exit run`.
- Há ainda um sistema separado de **crédito entre pares** (porta FIPS 44748,
  pagamento via Lightning/Core Lightning): mais complexo, ficou fora da leitura.
