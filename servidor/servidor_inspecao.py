"""
Servidor de inspeção da Macro Cam: passa a foto pelo modelo.pt e devolve a
espécie pra tela da pistola. Fotos em fotos/inspecao/, resultados em
fotos/log_inspecao.csv.

    python servidor_inspecao.py

Página: http://localhost:8000
Deixe só este servidor ligado. Se treinar de novo, o modelo novo é carregado
na próxima foto.
"""

import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from comum import (CSS_BASE, PASTA_FOTOS, RAIZ, AnuncioESP, foto_valida,
                   nome_arquivo, registrar_log, resposta_tela)

PORTA = 8000
PASTA_INSPECAO = PASTA_FOTOS / "inspecao"
ARQ_LOG = PASTA_FOTOS / "log_inspecao.csv"
ARQ_MODELO = RAIZ / "modelo.pt"
LIMIAR_CONFIANCA = 0.70  # abaixo disso aparece "incerto", em amarelo


_modelo = {"ident": None, "mtime": None}
_trava_modelo = threading.Lock()


def carregar_modelo():
    """Carrega o modelo.pt (de novo, se o arquivo mudou). None se não existe."""
    if not ARQ_MODELO.exists():
        return None
    mtime = ARQ_MODELO.stat().st_mtime
    with _trava_modelo:
        if _modelo["mtime"] != mtime:
            from modelo_madeira import Identificador  # torch só é importado aqui
            _modelo["ident"] = Identificador(ARQ_MODELO)
            _modelo["mtime"] = mtime
            ident = _modelo["ident"]
            print(f"--> modelo carregado: {len(ident.classes)} especies ({', '.join(ident.classes)}); "
                  f"acerto na validacao {ident.info.get('acerto_validacao', 0) * 100:.0f}%")
        return _modelo["ident"]


def identificar(caminho_jpg: Path):
    """[(especie, confianca), ...] da mais provável pra menos, ou None sem modelo."""
    ident = carregar_modelo()
    if ident is None:
        return None
    with _trava_modelo:
        return ident(caminho_jpg)


estado = {"contador": 0, "ultima_foto": None, "ultimo_resultado": None}
trava = threading.Lock()
anuncio = AnuncioESP("inspecao", PORTA)


@asynccontextmanager
async def ciclo_de_vida(_app):
    anuncio.iniciar()
    yield


app = FastAPI(title="Macro Cam - Inspecao", lifespan=ciclo_de_vida)


@app.post("/api/captura")
async def captura(request: Request):
    dados = await request.body()
    if not foto_valida(dados):
        return JSONResponse(status_code=400, content=resposta_tela(False, "ERRO", "Foto invalida", "vermelho"))

    aparelho = request.headers.get("x-aparelho", "desconhecido")
    agora = datetime.now()
    PASTA_INSPECAO.mkdir(parents=True, exist_ok=True)
    caminho = PASTA_INSPECAO / nome_arquivo(agora)
    caminho.write_bytes(dados)

    especie, confianca, ranking = None, None, []
    try:
        ranking = await run_in_threadpool(identificar, caminho)
        erro = False
    except Exception as e:
        print(f"   !! erro no modelo: {e!r}")
        erro = True

    if erro:
        corpo = resposta_tela(False, "ERRO NO MODELO", "Veja o terminal do servidor", "vermelho")
    elif ranking is None:
        corpo = resposta_tela(False, "SEM MODELO", "Rode o treinar.py no note primeiro", "amarelo")
        ranking = []
    else:
        especie, confianca = ranking[0][0].replace("_", " "), float(ranking[0][1])
        certo = confianca >= LIMIAR_CONFIANCA
        detalhe = f"{confianca * 100:.0f}% de confianca"
        if not certo:
            detalhe += " (incerto)"
            if len(ranking) > 1:
                detalhe += f" - 2a: {ranking[1][0].replace('_', ' ')} {ranking[1][1] * 100:.0f}%"
        corpo = resposta_tela(True, especie, detalhe, "verde" if certo else "amarelo")

    corpo.update({"especie": especie, "confianca": confianca,
                  "arquivo": caminho.relative_to(RAIZ).as_posix()})
    with trava:
        estado["contador"] += 1
        estado["ultima_foto"] = caminho
        estado["ultimo_resultado"] = {
            **corpo, "especie_original": especie, "hora": agora.strftime("%H:%M:%S"),
            "kb": round(len(dados) / 1024),
            "top3": [(c.replace("_", " "), round(p * 100)) for c, p in ranking[:3]],
        }
    registrar_log(ARQ_LOG, {
        "data_hora": agora.isoformat(timespec="seconds"), "aparelho": aparelho,
        "arquivo": corpo["arquivo"], "bytes": len(dados), "especie": especie or "",
        "confianca": "" if confianca is None else f"{confianca:.4f}",
    })
    print(f"[{agora:%H:%M:%S}] {len(dados) / 1024:6.0f} KB  ->  {corpo['titulo']} | {corpo['detalhe']}")
    return corpo


@app.get("/api/estado")
def ver_estado():
    ident = _modelo["ident"]
    with trava:
        return {
            "contador": estado["contador"],
            "esp_conectado": anuncio.conectado,
            "ultimo": estado["ultimo_resultado"],
            "modelo": ({"classes": [c.replace("_", " ") for c in ident.classes],
                        "acerto": ident.info.get("acerto_validacao")} if ident else None),
            "modelo_existe": ARQ_MODELO.exists(),
        }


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
<title>Macro Cam - Inspeção</title>
<style>""" + CSS_BASE + """</style>
</head>
<body>
<header>
  <h1>MACRO CAM</h1>
  <span class="badge inspecao">INSPEÇÃO</span>
  <span id="esp" class="badge esp-off">ESP ...</span>
</header>
<main>
  <section class="foto" id="foto"><span class="vazio">Aperte o gatilho da pistola</span></section>
  <aside>
    <div class="card">
      <h2>Resultado</h2>
      <div id="titulo" class="grande">-</div>
      <div id="detalhe" class="detalhe"></div>
      <table id="top3" style="margin-top:10px"></table>
      <div id="meta" class="meta"></div>
    </div>
    <div class="card">
      <h2>Modelo</h2>
      <div id="modelo" class="detalhe">-</div>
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

    document.getElementById('modelo').textContent = e.modelo
      ? e.modelo.classes.join(', ') + (e.modelo.acerto != null ? ' · acerto na validação ' + Math.round(e.modelo.acerto * 100) + '%' : '')
      : (e.modelo_existe ? 'modelo.pt encontrado (carrega na primeira foto)' : 'Nenhum modelo: rode python treinar.py');

    if (e.contador !== contadorVisto) {
      contadorVisto = e.contador;
      const u = e.ultimo;
      if (!u) return;
      document.getElementById('foto').innerHTML = '<img src="/ultima.jpg?n=' + e.contador + '" alt="última foto">';
      const t = document.getElementById('titulo');
      t.textContent = u.especie_original || u.titulo;
      t.className = 'grande ' + u.cor;
      document.getElementById('detalhe').textContent = u.detalhe;
      document.getElementById('top3').innerHTML = u.top3.map(([c, p]) =>
        '<tr><td>' + esc(c) + '</td><td>' + p + '%</td></tr>').join('');
      document.getElementById('meta').textContent = u.hora + ' · ' + u.kb + ' KB · ' + u.arquivo;
    }
  } catch (err) { /* servidor reiniciando */ }
}
atualizar();
setInterval(atualizar, 1000);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    PASTA_INSPECAO.mkdir(parents=True, exist_ok=True)
    print("=" * 62)
    print("  MACRO CAM - servidor de INSPECAO")
    print("  1) Notebook no Wi-Fi 'MacroCam' (senha macrocam123)")
    print("  2) Deixe so este servidor rodando (feche o de treino)")
    print(f"  Pagina: http://localhost:{PORTA}")
    print(f"  Modelo: {ARQ_MODELO.name if ARQ_MODELO.exists() else 'nenhum ainda (rode treinar.py)'}")
    print("=" * 62)
    if ARQ_MODELO.exists():
        print("  carregando o modelo (a primeira vez pode levar uns segundos)...")
        try:
            carregar_modelo()
        except Exception as e:
            print(f"   !! modelo.pt nao carregou: {e!r} (rode o treinar.py de novo)")
    uvicorn.run(app, host="0.0.0.0", port=PORTA, log_level="warning")
