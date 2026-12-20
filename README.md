# NKQC Level

Nivelador de volume das cenas do **Quad Cortex** (Neural DSP), com medição do áudio real pela USB.

![NKQC Level](docs/screenshot.png)

O app troca de cena por USB-HID (via `qc-mcp`; sem conexão direta usa MIDI CC 43), mantém um
monitor contínuo da saída USB escolhida (o mesmo fluxo alimenta o VU meter e grava cada cena, sem
lacunas durante a medição), mede RMS/pico e calcula o ajuste de cada cena tendo a cena mais alta
como referência, com teto de pico (true peak 4x entre amostras) ajustável (**−20 dBFS** por
padrão). O ajuste é aplicado, por cena, no **Volume da saída** (Lane Output Control, **−40 a
+12 dB**) — padrão, sem precisar de bloco Gain — ou num bloco **Gain** escolhido no layout do
preset; ao final a cena inicial é restaurada. Só a saída selecionada em *Output to level* é
usada, sem fallback para outras saídas.

## Requisitos

- Python 3.10+ (usa tkinter da instalação)
- Windows (MIDI via winmm e captura dshow); o resto funciona em macOS/Linux
- `ffmpeg` no PATH para gravar a saída USB
- `qc-mcp` (opcional) para controle direto por USB-HID

## Interface gráfica

```bash
python -m nkqctone gui
```

Também dá para abrir sem console com duplo clique em `NKQCLevel.pyw` (ou `NKQCLevel.bat`).

A janela tem menu superior, cartões de conexão, layout 4×8 e medição, e seletor de idioma
no topo (English, Português, Español). O visual é monocromático em tons de cinza.

A área **Nivelamento** tem:

- **Conexão Quad Cortex** — conecta por USB-HID automaticamente ao abrir e fica procurando a
  pedaleira no USB (reconecta sozinho ao ligar/conectar); mostra preset, cena atual e firmware;
- **Layout do preset 4×8** — usado no modo *Bloco Gain*: clique num espaço vazio para escolher
  onde entra o bloco Gain (no modo *Volume da saída* não é preciso escolher posição);
- **Medição & Nivelamento** — cenas A–H, segundos por cena, espera após trocar de cena, porta/canal
  MIDI, referência de nivelamento (alvo RMS fixo ou meio das cenas), alvo RMS e teto de pico
  ajustáveis, tabela de resultados com barra de nível e ajuste por cena, botão *Testar saídas*
  (testa somente a saída selecionada no dropdown *Output to level*) e botão *Aplicar ajustes*;
- **Monitor de saída** — dropdown *Output to level* e VU meter grandes, sempre visíveis em
  qualquer tamanho da janela (se precisar compactar, o layout do preset é a área que cede);
  escolha a saída que será nivelada: individuais **1, 2, 3, 4, 5, 6, 7, 8** ou estéreos
  **1+2, 3+4, 5+6, 7+8**; nas individuais o app captura só o canal L ou R do par USB
  correspondente (sem somar o outro canal). O VU meter fica ativo em tempo integral assim que o
  QC conecta (e é reiniciado ao trocar a saída), em verde/amarelo/vermelho;
- **Iniciar medição** — abre um popup com a cena atual em caixa alta, o timer regressivo em
  segundos, a barra de progresso, os níveis RMS/pico e um VU meter colorido ao vivo, contínuo
  entre as etapas (sem zerar a cada troca de cena); a captura de cada cena usa o mesmo fluxo do
  monitor, sem abrir uma segunda captura; ao terminar, fecha o popup e atualiza a tabela;
- **Aplicar ajustes em** — escolha **Volume da saída (-40 a +12 dB)** (padrão; grava o Volume do
  Lane Output Control da linha roteada para a saída selecionada, por cena, com confirmação de
  leitura) ou **Bloco Gain** (usa/cria o Gain na posição escolhida no layout). Em ambos os modos o
  ajuste vale apenas para a saída selecionada em *Output to level*.

Depois de aplicar, salve o preset no próprio Quad Cortex.

## Controle direto (USB-HID)

A integração usa o pacote [`qc-mcp`](https://github.com/lexasoft123/qc-mcp) (MIT), que fala o
protocolo do Cortex Control:

```bash
pip install --upgrade "git+https://github.com/lexasoft123/qc-mcp"
```

É necessário o **qc-mcp 0.5.0 ou mais novo**, que já traz nativamente o suporte ao **CorOS 4.2.0**
(descritores 4.0/4.1/4.2 e catálogo atualizado) — não é mais preciso aplicar patch local.
Com ele instalado, o app lê o preset ao vivo, ajusta o Volume da saída (Lane Output Control) ou
cria/edita o bloco Gain, escreve os níveis por cena, confirma a troca de cena via USB-HID durante
a medição e só grava as cenas alteradas quando o parâmetro já está atribuído às cenas.

## Linha de comando

```bash
python -m nkqctone level --scene "A=grav_a.wav" --scene "B=grav_b.wav" --match --out out
python -m nkqctone capture --label cena --seconds 15 --analyze
python -m nkqctone midi list
python -m nkqctone midi scene --name H        # CC 43 = 7
python -m nkqctone midi preset --preset 3G    # Program Change 22
python -m nkqctone session --scenes A,B,C --seconds 4
python -m nkqctone gui
```

Mapa MIDI usado (confirmado no aparelho): cenas `CC 43` 0–7; preset por Program Change
(8 por banco, `22` = `3G`); footswitches `CC 35–42`; modo `CC 47`; tap `CC 44`; tuner `CC 45`;
Gig View `CC 46`. O QC não devolve eco das mensagens.

## Estrutura

```
nkqctone/
  audio.py       leitura de WAV (streaming) e análise espectral (stdlib)
  capture.py     captura de áudio via ffmpeg/dshow
  gui.py         interface gráfica (tkinter)
  level.py       medição, plano de nivelamento e referência por cena
  midi.py        controle MIDI do QC via winmm (stdlib)
  models.py      catálogo de modelos do QC
  qc_direct.py   controle USB-HID do QC (opcional, via qc-mcp)
  render.py      relatório de nivelamento em HTML
  session.py     sessão guiada de nivelamento
  util.py        slug e gravação de HTML
  cli.py         linha de comando
data/
  catalog.json   catálogo oficial de modelos e parâmetros do QC
assets/
  icon.svg / icon.png / icon.ico / icon.icns   ícone oficial (gerado por scripts/make_icon.py)
tests/
  test_gui.py  test_level.py  test_midi.py  test_qc_direct.py  test_smoke.py
```

## Testes

```bash
python -m unittest discover -s tests -v
```

## Créditos

- **Controle do Quad Cortex por USB-HID**: [qc-mcp](https://github.com/lexasoft123/qc-mcp), de **lexasoft123** e contribuidores (licença MIT). Foi a engenharia reversa desse projeto que tornou este app possível - a leitura/edição do preset, das cenas e dos parâmetros no aparelho vem dela. Obrigado!
- **Catálogo de dispositivos**: lista oficial da Neural DSP (<https://neuraldsp.com/device-list>).
- **Quad Cortex**: marca registrada da Neural DSP Technologies Oy. Este projeto não é afiliado à Neural DSP.

Os avisos completos de licença estão em [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Limites

- A medição usa RMS como aproximação de loudness; o teto de pico usa true peak (sobreamostragem 4x
  entre amostras) para proteger contra saturação.
- O ajuste é relativo à cena mais alta do preset: se uma cena já estiver muito baixa, o ganho
  é limitado a +12 dB (no Volume da saída, a faixa é −40 a +12 dB) e o app avisa que a cena ficou
  limitada.
- O ajuste só é aplicado à saída selecionada; se a medição ainda não foi feita para ela, o app
  pede para rodar a medição daquela saída primeiro, sem usar outra saída como reserva.
- O roteamento entre linhas usa a porta 16 (linha 1 → linha 3, confirmada na tela do QC); a
  montagem fica em 2 linhas porque o mapa de portas da linha 3 para a 4 não é documentado.
- O controle direto depende do `qc-mcp` instalado e do QC ligado por USB.
