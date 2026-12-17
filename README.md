# NKQC Level

Nivelador de volume das cenas do **Quad Cortex** (Neural DSP), com medição do áudio real pela USB.

![NKQC Level](docs/screenshot.png)

O app troca de cena por MIDI, grava a saída USB, mede RMS/pico e calcula o ajuste de cada cena
tendo a cena mais alta como referência, com teto de pico em **−0,6 dBFS** e limite de **±12 dB**
do bloco Gain. O ajuste é aplicado no bloco Gain escolhido no layout do preset, por cena.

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

A janela tem menu superior, barra lateral de navegação, cartões de conexão, layout 4×8
e medição, e seletor de idioma no topo (English, Português, Español). O visual é
monocromático em tons de cinza.

A área **Nivelamento** tem:

- **Conexão Quad Cortex** — conecta por USB-HID (automático), mostra preset, cena atual e firmware;
- **Layout do preset 4×8** — clique num espaço vazio para escolher onde entra o bloco Gain;
- **Medição & Nivelamento** — telemetria de Input/Output (RMS e pico), cenas A–H, segundos por
  cena, espera após trocar de cena, porta/canal MIDI, saídas USB (1+2, 3+4, 5+6, 7+8),
  botão *Testar saídas*, tabela de resultados com barra de nível e ajuste por cena;
- **Iniciar medição** — abre um popup com a cena atual, o timer regressivo, a barra de progresso
  e os níveis ao vivo; ao terminar, fecha o popup e atualiza a tabela;
- **Aplicar ajustes do último nivelamento** — aplica no bloco Gain do preset, por cena.

Depois de aplicar, salve o preset no próprio Quad Cortex.

## Controle direto (USB-HID)

A integração usa o pacote [`qc-mcp`](https://github.com/lexasoft123/qc-mcp) (MIT), que fala o
protocolo do Cortex Control:

```bash
pip install "git+https://github.com/lexasoft123/qc-mcp"
```

Com ele instalado, o app lê o preset ao vivo, cria/edita o bloco Gain e escreve os níveis por cena.

**CorOS 4.2.0**: o repositório traz em `vendor/qc-mcp-4.2/` o descriptor do protocolo 4.2 e o ajuste necessário (o campo `midi_port` deixou de existir). Depois de instalar o `qc-mcp`, rode:

```bash
python scripts/apply_qc_mcp_patch.py
```

O script é idempotente - rode de novo se reinstalar o `qc-mcp`. O `vendor/qc-mcp-4.2/extract_descriptors_from_exe.py` regenera o descriptor a partir do executável do Quad Cortex Control quando sair outra versão do CorOS.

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

- A medição usa RMS como aproximação de loudness; o teto de pico protege contra saturação.
- O ajuste é relativo à cena mais alta do preset: se uma cena já estiver muito baixa, o ganho
  é limitado a +12 dB (e o app avisa que a cena ficou limitada).
- O roteamento entre linhas usa a porta 16 (linha 1 → linha 3, confirmada na tela do QC); a
  montagem fica em 2 linhas porque o mapa de portas da linha 3 para a 4 não é documentado.
- O controle direto depende do `qc-mcp` instalado e do QC ligado por USB.
