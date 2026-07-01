# Portugal Online — Editor Automático (plataforma)

App web (mobile + desktop), com login, para o canal **@portugalonlineoficial**:
você entra com senha, clica em "Criar vídeo", envia os takes brutos do
restaurante (fachada, cardápio, couvert, entrada, prato, vinho), e o app monta
o vídeo final e guarda tudo numa biblioteca com miniatura e botão de download.

## Como rodar

```bash
cd portugal-editor
pip install -r requirements.txt
python3 app.py
```

Abra `http://localhost:8088` no computador.

**No celular:** com o computador e o celular na mesma rede Wi-Fi, descubra o
IP do computador (`ipconfig` no Windows, `ifconfig`/`ipconfig getifaddr en0`
no Mac) e acesse `http://SEU-IP:8088` pelo navegador do celular.

Para acessar de qualquer lugar (não só na mesma rede), é preciso hospedar o
app em um servidor (ex: uma VPS pequena ou serviço como Render/Railway/EC2).

## Acesso (senha)

A senha padrão é:

```
SaboresDoCampo2026
```

Para trocar, defina a variável de ambiente `PORTUGAL_EDITOR_PASSWORD` antes
de rodar o app, por exemplo:

```bash
PORTUGAL_EDITOR_PASSWORD="minhaSenhaNova" python3 app.py
```

## Telas da plataforma

1. **Login** — pede a senha de acesso.
2. **Início** — dois botões: **Criar vídeo** e **Meus vídeos**.
3. **Criar vídeo** (`/novo`) — upload dos takes, nome do vídeo, formato
   (vertical/horizontal), opção de corte automático, categoria e legenda por
   clipe, botão para gerar o vídeo final.
4. **Meus vídeos** (`/biblioteca`) — todos os vídeos já gerados, em grade,
   com miniatura, duração e botão **Baixar**. Fica salvo mesmo se você
   fechar e abrir o app de novo (fica gravado em `jobs_index.json`).

## Como usar (passo a passo)

1. Entre com a senha.
2. Clique em **Criar vídeo**.
3. Selecione todos os takes de um mesmo vídeo final e dê um nome ao vídeo.
4. Deixe o **corte automático desligado** (padrão) para usar os takes quase
   inteiros — assim nenhuma frase que você fala é cortada no meio. Só ligue
   se quiser que o app tente remover sozinho trechos escuros/silêncio longo
   (pode cortar frases, use com cautela).
5. Clique em **Enviar e analisar**.
6. Para cada clipe: escolha a categoria (fachada, cardápio, couvert, entrada,
   prato, vinho, sobremesa) — isso define a ordem final — e, se quiser, um
   texto para gravar na tela (ex: nome do prato + preço).
7. Clique em **Gerar vídeo final**. Aguarde o processamento.
8. O vídeo aparece pronto, com botão de download, e já fica salvo em
   **Meus vídeos**.

## O que mudou nesta versão (aprendizado do uso real)

Nos primeiros testes com vídeos reais, cortar automaticamente demais fazia o
vídeo ficar rápido demais e cortava frases no meio da fala. Por isso:

- O **corte automático agora vem desligado por padrão** — os takes são
  usados quase inteiros, priorizando entender o que a pessoa está falando.
- A detecção automática (quando ligada) agora usa filtros nativos do
  `ffmpeg` (bem mais rápidos que o método anterior baseado em OpenCV,
  importante para vídeos 4K longos).
- Vídeos longos são divididos em pedaços durante o processamento (por
  questão de desempenho) e remontados sem perda de conteúdo.

## Sobre o painel de tendências

O arquivo `trends.json` traz uma curadoria de temas/formatos que performam
bem hoje em Reels/Shorts de restaurante. Para deixar isso **sempre
atualizado automaticamente**, dá para evoluir o app para consultar Google
Trends ou uma API de LLM periodicamente — isso requer chaves de API
próprias (não inclusas nesta versão).

## Limitações conhecidas

- A ordem dos clipes depende de você marcar a categoria certa — não há
  reconhecimento automático do que aparece em cada vídeo ainda (ex:
  identificar sozinho "isso é o prato principal").
- Sem música de fundo automática (direitos autorais).
- Pensado para uso de uma pessoa/equipe pequena (senha única, guarda os
  vídeos localmente). Para múltiplos usuários com login individual, seria
  necessário evoluir para contas separadas e um banco de dados.
- Roda localmente no seu computador; para acessar de qualquer lugar, o
  próximo passo é hospedar num servidor.

## Próximos passos sugeridos

1. Testar com um novo lote de vídeos e confirmar se o ritmo está bom.
2. Hospedar o app em um servidor simples para acessar de qualquer lugar,
   sem depender do computador ligado.
3. Conectar uma fonte de tendências ao vivo.
4. Avaliar reconhecimento automático de cena (fachada/prato/vinho) para não
   precisar marcar a categoria manualmente.
