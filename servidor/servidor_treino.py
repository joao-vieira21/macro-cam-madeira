"""
Servidor de treino da Macro Cam: salva as fotos em fotos/dataset/<especie>/.

    python servidor_treino.py Ipe      (ou sem nome e escolhe na página)

Página: http://localhost:8001
Deixe só este servidor ligado. Segurando o gatilho, 1 foto por segundo.
Depois de coletar: python treinar.py
"""

import sys
import threading
from contextlib import asynccontextmanager
from datetime import datetime

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from comum import (CSS_BASE, PASTA_DATASET, PASTA_FOTOS, RAIZ, AnuncioESP,
                   classes_do_dataset, foto_valida, nome_arquivo, nome_pasta,
                   registrar_log, resposta_tela, sem_acento)

PORTA = 8001
ARQ_LOG = PASTA_FOTOS / "log_treino.csv"

estado = {
    "especie": " ".join(sys.argv[1:]).strip(),
    "contador": 0,            # a página recarrega a foto quando muda
    "ultima_foto": None,
    "ultimo_resultado": None,
}
trava = threading.Lock()


def especie_atual():
    with trava:
        return estado["especie"]


anuncio = AnuncioESP("treino", PORTA, extras=lambda: {"rotulo": especie_atual()})


@asynccontextmanager
async def ciclo_de_vida(_app):
    anuncio.iniciar()
    yield


app = FastAPI(title="Macro Cam - Treino", lifespan=ciclo_de_vida)


class NovaEspecie(BaseModel):
    especie: str = ""


@app.post("/api/captura")
async def captura(request: Request):
    dados = await request.body()
    if not foto_valida(dados):
        return JSONResponse(status_code=400, content=resposta_tela(False, "ERRO", "Foto invalida", "vermelho"))

    especie = especie_atual()
    if not especie:
        return resposta_tela(False, "SEM ESPECIE", "Digite a especie na pagina do note (localhost:8001)",
                             "amarelo", rotulo="")

    aparelho = request.headers.get("x-aparelho", "desconhecido")
    agora = datetime.now()
    pasta = PASTA_DATASET / nome_pasta(especie)
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome_arquivo(agora)
    caminho.write_bytes(dados)
    total = sum(1 for _ in pasta.glob("*.jpg"))

    corpo = resposta_tela(True, especie, f"Foto {total} salva no dataset", "azul",
                          rotulo=sem_acento(especie), arquivo=caminho.relative_to(RAIZ).as_posix())
    with trava:
        estado["contador"] += 1
        estado["ultima_foto"] = caminho
        estado["ultimo_resultado"] = {"especie": especie, "total": total, "hora": agora.strftime("%H:%M:%S"),
                                      "kb": round(len(dados) / 1024), "arquivo": corpo["arquivo"]}
    registrar_log(ARQ_LOG, {"data_hora": agora.isoformat(timespec="seconds"), "aparelho": aparelho,
                            "especie": especie, "arquivo": corpo["arquivo"], "bytes": len(dados)})
    print(f"[{agora:%H:%M:%S}] {especie:<20} foto {total:4d}  ({len(dados) / 1024:.0f} KB)")
    return corpo


@app.post("/api/especie")
def definir_especie(nova: NovaEspecie):
    especie = nova.especie.strip()
    with trava:
        estado["especie"] = especie
        estado["contador"] += 1
    anuncio.avisar_agora()
    print(f"--> coletando: {especie or '(nenhuma)'}")
    return {"ok": True, "especie": especie}


@app.get("/api/estado")
def ver_estado():
    with trava:
        return {
            "especie": estado["especie"],
            "pasta": nome_pasta(estado["especie"]) if estado["especie"] else "",
            "contador": estado["contador"],
            "esp_conectado": anuncio.conectado,
            "ultimo": estado["ultimo_resultado"],
            "classes": classes_do_dataset(),
        }


@app.delete("/api/ultima")
def apagar_ultima():
    with trava:
        foto = estado["ultima_foto"]
        if foto is None or not foto.exists():
            return JSONResponse(status_code=404, content={"ok": False, "erro": "nenhuma foto pra apagar"})
        foto.unlink()
        estado["ultima_foto"] = None
        estado["ultimo_resultado"] = None
        estado["contador"] += 1
    print(f"--> apagada: {foto.relative_to(RAIZ).as_posix()}")
    return {"ok": True}


@app.get("/ultima.jpg")
def ultima_foto():
    with trava:
        foto = estado["ultima_foto"]
    if foto is None or not foto.exists():
        return JSONResponse(status_code=404, content={"ok": False})
    return FileResponse(foto, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/", response_class=HTMLResponse)
def pagina():
    return PAGINA_HTML


PAGINA_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Macro Cam - Treino</title>
<style>""" + CSS_BASE + """</style>
</head>
<body>
<header>
  <h1>MACRO CAM</h1>
  <span class="badge treino">TREINO</span>
  <span id="esp" class="badge esp-off">ESP ...</span>
</header>
<main>
  <section class="foto" id="foto"><span class="vazio">Aperte ou segure o gatilho da pistola</span></section>
  <aside>
    <div class="card">
      <h2>Coletando</h2>
      <div id="especie" class="grande azul">-</div>
      <div id="ultimo" class="detalhe"></div>
      <div id="meta" class="meta"></div>
    </div>
    <div class="card">
      <h2>Trocar espécie</h2>
      <input id="nova" list="lista-classes" placeholder="Ex: Ipê"
             onkeydown="if (event.key === 'Enter') trocar()">
      <datalist id="lista-classes"></datalist>
      <div class="botoes"><button onclick="trocar()">Coletar esta espécie</button></div>
      <div class="dica">Fotografe peças diferentes e vá deslizando a pistola pela peça.</div>
    </div>
    <div class="card">
      <h2>Dataset</h2>
      <table id="tabela"></table>
      <div class="botoes"><button class="sec" onclick="apagarUltima()">Apagar última foto</button></div>
      <div class="dica">Depois de coletar, rode <b>python treinar.py</b>.</div>
    </div>
  </aside>
</main>
<script>
let contadorVisto = -1;
const esc = t => String(t).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function atualizar() {
  try {
    const e = await (await fetch('/api/estado')).json();
    const esp = document.getElementById('esp');
    esp.className = 'badge ' + (e.esp_conectado ? 'esp-ok' : 'esp-off');
    esp.textContent = e.esp_conectado ? 'ESP conectado' : 'ESP não encontrado — conecte no Wi-Fi MacroCam';

    const esp_ = document.getElementById('especie');
    esp_.textContent = e.especie || 'nenhuma espécie';
    esp_.className = 'grande ' + (e.especie ? 'azul' : 'amarelo');

    document.getElementById('lista-classes').innerHTML =
      e.classes.map(c => '<option value="' + esc(c.nome.replace(/_/g, ' ')) + '">').join('');
    document.getElementById('tabela').innerHTML = e.classes.length
      ? e.classes.map(c => '<tr class="' + (c.nome === e.pasta ? 'ativa' : '') + '"><td>' +
          esc(c.nome.replace(/_/g, ' ')) + '</td><td>' + c.fotos + '</td></tr>').join('')
      : '<tr><td>Nenhuma foto no dataset ainda</td><td></td></tr>';

    if (e.contador !== contadorVisto) {
      contadorVisto = e.contador;
      const u = e.ultimo, foto = document.getElementById('foto');
      if (u) {
        foto.innerHTML = '<img src="/ultima.jpg?n=' + e.contador + '" alt="última foto">';
        document.getElementById('ultimo').textContent = 'Foto ' + u.total + ' de ' + u.especie;
        document.getElementById('meta').textContent = u.hora + ' · ' + u.kb + ' KB · ' + u.arquivo;
      } else {
        foto.innerHTML = '<span class="vazio">Aperte ou segure o gatilho da pistola</span>';
        document.getElementById('ultimo').textContent = '';
        document.getElementById('meta').textContent = '';
      }
    }
  } catch (err) { /* servidor reiniciando */ }
}

async function trocar() {
  const inp = document.getElementById('nova');
  await fetch('/api/especie', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ especie: inp.value }) });
  inp.value = '';
  atualizar();
}

async function apagarUltima() {
  if (!confirm('Apagar a última foto do disco?')) return;
  await fetch('/api/ultima', { method: 'DELETE' });
  atualizar();
}

atualizar();
setInterval(atualizar, 1000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    PASTA_DATASET.mkdir(parents=True, exist_ok=True)
    print("=" * 62)
    print("  MACRO CAM - servidor de TREINO")
    print("  1) Notebook no Wi-Fi 'MacroCam' (senha macrocam123)")
    print("  2) Deixe so este servidor rodando (feche o de inspecao)")
    print(f"  Pagina: http://localhost:{PORTA}")
    print(f"  Coletando: {estado['especie'] or '(nenhuma - escolha na pagina)'}")
    print(f"  Fotos em: {PASTA_DATASET}")
    print("=" * 62)
    uvicorn.run(app, host="0.0.0.0", port=PORTA, log_level="warning")
