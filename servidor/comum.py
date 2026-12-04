"""
Código comum aos dois servidores da Macro Cam (treino e inspeção).
"""

import csv
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

ESP_ENDERECO = "192.168.4.1"
RAIZ = Path(__file__).resolve().parent
PASTA_FOTOS = RAIZ / "fotos"
PASTA_DATASET = PASTA_FOTOS / "dataset"


def sem_acento(txt: str) -> str:
    return unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode()


def nome_pasta(rotulo: str) -> str:
    """'Ipê roxo' -> 'Ipe_roxo' (pasta segura pra Windows/PyTorch)."""
    s = re.sub(r"[^A-Za-z0-9 _-]+", "", sem_acento(rotulo)).strip()
    return re.sub(r"\s+", "_", s) or "sem_nome"


def resposta_tela(ok: bool, titulo: str, detalhe: str, cor: str, **extra):
    """JSON que o ESP mostra na tela. Sem acento (a fonte do TFT não tem).
    cor: verde | amarelo | vermelho | azul | branco"""
    return {"ok": ok, "titulo": sem_acento(titulo), "detalhe": sem_acento(detalhe), "cor": cor, **extra}


def foto_valida(dados: bytes) -> bool:
    return len(dados) >= 1000 and dados.startswith(b"\xff\xd8")


def nome_arquivo(agora) -> str:
    return agora.strftime("%Y%m%d_%H%M%S_%f")[:-3] + ".jpg"


def classes_do_dataset():
    if not PASTA_DATASET.exists():
        return []
    return sorted(
        ({"nome": p.name, "fotos": sum(1 for _ in p.glob("*.jpg"))}
         for p in PASTA_DATASET.iterdir() if p.is_dir()),
        key=lambda c: c["nome"].lower(),
    )


def registrar_log(arquivo: Path, linha: dict):
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    novo = not arquivo.exists()
    # BOM só na criação, pro Excel abrir os acentos
    with arquivo.open("a", newline="", encoding="utf-8-sig" if novo else "utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linha.keys()), delimiter=";")
        if novo:
            w.writeheader()
        w.writerow(linha)


class AnuncioESP:
    """Avisa o ESP a cada 3 s que este PC é o servidor de <papel> (treino ou inspecao)."""

    def __init__(self, papel: str, porta: int, extras=None):
        self.papel = papel
        self.porta = porta
        self.extras = extras or (lambda: {})
        self.conectado = False

    def iniciar(self):
        threading.Thread(target=self._laco, daemon=True).start()

    def avisar_agora(self):
        def tentar():
            try:
                self._uma_vez()
            except Exception:
                pass  # o próximo aviso normal resolve
        threading.Thread(target=tentar, daemon=True).start()

    def _url(self):
        params = {"porta": self.porta, "papel": self.papel}
        params.update({k: sem_acento(str(v)) for k, v in self.extras().items()})
        return f"http://{ESP_ENDERECO}/registrar?{urllib.parse.urlencode(params)}"

    def _uma_vez(self):
        # sem proxy: o Windows às vezes tenta mandar 192.168.4.1 pro proxy do sistema
        cliente = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with cliente.open(self._url(), timeout=2) as r:
            r.read()

    def _laco(self):
        falhas = 0
        while True:
            try:
                self._uma_vez()
                falhas = 0
                if not self.conectado:
                    self.conectado = True
                    print(f"--> ESP encontrado em {ESP_ENDERECO}: conectado!")
            except Exception:
                falhas += 1
                # enquanto envia uma foto o ESP não responde, então tolera algumas falhas
                if falhas == 4:
                    print(f"--> ESP nao encontrado em {ESP_ENDERECO}. "
                          f"O notebook esta no Wi-Fi 'MacroCam'? O ESP esta ligado?")
                    self.conectado = False
            time.sleep(3)


CSS_BASE = """
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
         background: #f4f2ee; color: #1f1d1a; }
  header { padding: 14px 24px; background: #1f1d1a; color: #f4f2ee;
           display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
  header h1 { font-size: 18px; margin: 0; letter-spacing: .04em; }
  .badge { padding: 4px 10px; border-radius: 999px; font-size: 13px; font-weight: 600; }
  .badge.treino { background: #2563a8; } .badge.inspecao { background: #2f7d4f; }
  .badge.esp-ok { background: #3a3733; color: #9be3b4; } .badge.esp-off { background: #b3261e; }
  main { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 20px; padding: 20px 24px; }
  .foto { background: #000; border-radius: 10px; min-height: 60vh; display: flex;
          align-items: center; justify-content: center; overflow: hidden; }
  .foto img { max-width: 100%; max-height: 78vh; display: block; }
  .foto .vazio { color: #888; }
  .card { background: #fff; border-radius: 10px; padding: 16px; margin-bottom: 16px;
          box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  .card h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: #77716a; margin: 0 0 10px; }
  .grande { font-size: 30px; font-weight: 700; line-height: 1.15; }
  .detalhe { font-size: 16px; margin-top: 6px; color: #4a4540; }
  .meta { font-size: 12px; margin-top: 10px; color: #8a847c; }
  .verde { color: #2f7d4f; } .amarelo { color: #a87a12; } .vermelho { color: #b3261e; } .azul { color: #2563a8; }
  input { width: 100%; padding: 10px; font-size: 16px; border: 1px solid #ccc5bb; border-radius: 8px; }
  .botoes { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  button { padding: 9px 14px; font-size: 14px; border: 0; border-radius: 8px; cursor: pointer; background: #1f1d1a; color: #fff; }
  button.sec { background: #e7e3dc; color: #1f1d1a; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  td { padding: 6px 4px; border-bottom: 1px solid #eee9e2; }
  td:last-child { text-align: right; font-variant-numeric: tabular-nums; }
  tr.ativa td { font-weight: 700; color: #2563a8; }
  .dica { font-size: 13px; color: #77716a; margin-top: 8px; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
"""
