/*
 * Macro Cam - identificação de espécie de madeira
 * ESP32-S3 CAM (Freenove N16R8) + OV5640 + TFT ILI9341 2.8" + LEDs
 *
 * O ESP cria o Wi-Fi "MacroCam". O notebook entra nele e roda um dos
 * servidores (servidor_treino.py ou servidor_inspecao.py), que se apresenta
 * ao ESP a cada 3 s. O gatilho tira a foto e manda pro servidor que estiver
 * ligado; a resposta aparece na tela. Com o servidor de treino, segurar o
 * gatilho tira 1 foto por segundo.
 *
 * Monitor Serial 115200. Comandos: f = foto, s = status, l = liga/desliga LEDs
 *
 * Bibliotecas: Adafruit ILI9341 (com GFX e BusIO) e ArduinoJson 7.x
 * Placa: ESP32S3 Dev Module, PSRAM OPI, Flash 16MB, Huge APP (3MB No OTA).
 * USB CDC On Boot: Enabled na USB nativa, Disabled na porta UART/COM.
 */

#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ILI9341.h>
#include <ArduinoJson.h>
#include "esp_camera.h"

// ---------------- Rede ----------------
const char* AP_NOME     = "MacroCam";
const char* AP_SENHA    = "macrocam123";
const char* ID_APARELHO = "macrocam-01";

// ---------------- Pinos ----------------
#define TFT_SCK      47
#define TFT_MOSI     21
#define TFT_MISO     -1
#define TFT_CS        2
#define TFT_DC        1
#define TFT_RST      42
#define TFT_BL       -1    // backlight ligado direto no 3V3
#define TFT_ROTACAO   2    // em pé; 0 gira 180 graus, 1 ou 3 deita

// Botão entre o pino e o GND (pull-up interno).
// 38/39/40 são do slot SD: não usar cartão SD na placa.
#define PINO_GATILHO 39
const bool USAR_BOOT_COMO_GATILHO = true;

#define PINO_LEDS    40    // base do BC337 via 330R
const bool LEDS_ATIVO_ALTO = true;
#define LEDS_APAGAR_APOS_MS 20000   // 0 = sempre acesos

// Pinagem da câmera da Freenove ESP32-S3 CAM
#define CAM_PWDN     -1
#define CAM_RESET    -1
#define CAM_XCLK     15
#define CAM_SIOD      4
#define CAM_SIOC      5
#define CAM_Y9       16
#define CAM_Y8       17
#define CAM_Y7       18
#define CAM_Y6       12
#define CAM_Y5       10
#define CAM_Y4        8
#define CAM_Y3        9
#define CAM_Y2       11
#define CAM_VSYNC     6
#define CAM_HREF      7
#define CAM_PCLK     13

// ---------------- Foto ----------------
#define RESOLUCAO        FRAMESIZE_UXGA  // 1600x1200
#define QUALIDADE_JPEG   10              // menor = melhor; abaixo de ~8 pode estourar o buffer
#define FRAMES_DESCARTE  2

// Treino e inspeção precisam usar o mesmo ajuste. Mudou aqui, refaça o dataset.
#define CAM_XCLK_HZ      10000000  // 10 MHz dá menos listras que 20 MHz
#define CAM_CONTRASTE    1         // -2..2
#define CAM_NITIDEZ      1         // -3..3
#define CAM_SATURACAO    0         // -2..2
#define CAM_BRANCO       1         // 0 = automático, 1 = sol (fixo)
#define ESPERA_LEDS_MS   800
#define INTERVALO_RAJADA_MS 1000
#define VALIDADE_REGISTRO_MS 10000
#define STATUS_SERIAL_MS 15000

Adafruit_ILI9341 tft(&SPI, TFT_DC, TFT_CS, TFT_RST);
WebServer web(80);

bool cameraOk     = false;
bool naTelaPronto = false;
bool precisaRedesenhar = false;
uint32_t fotosEnviadas = 0;
bool pedidoFotoSerial = false;

String baseTreino = "";          // ex: "http://192.168.4.2:8001"
String baseInspecao = "";
uint32_t contatoTreino = 0;
uint32_t contatoInspecao = 0;
bool okTreino = false;
bool okInspecao = false;
String especieTreino = "";

const uint16_t COR_CABECALHO = 0x18E3;

struct Resposta {
  bool ok;
  String titulo;
  String detalhe;
  uint16_t cor;
};

// ---------------- LEDs ----------------
bool ledsAcesos = false;
uint32_t ledsAcesosEm = 0;
uint32_t ultimoUsoLeds = 0;

void leds(bool ligar) {
  digitalWrite(PINO_LEDS, (ligar == LEDS_ATIVO_ALTO) ? HIGH : LOW);
  if (ligar != ledsAcesos) {
    Serial.printf("[LED] %s (GPIO%d = %s)\n", ligar ? "acesos" : "apagados", PINO_LEDS,
                  (ligar == LEDS_ATIVO_ALTO) ? "HIGH" : "LOW");
  }
  if (ligar && !ledsAcesos) ledsAcesosEm = millis();
  ledsAcesos = ligar;
}

void ledsUsar() {
  ultimoUsoLeds = millis();
  if (!ledsAcesos) leds(true);
}

void ledsVerificarInatividade() {
  if (LEDS_APAGAR_APOS_MS > 0 && ledsAcesos && millis() - ultimoUsoLeds > LEDS_APAGAR_APOS_MS) {
    Serial.printf("[LED] %d s sem uso, apagando\n", LEDS_APAGAR_APOS_MS / 1000);
    leds(false);
  }
}

// ---------------- Tela ----------------
// A fonte do TFT não tem acento
String soAscii(const String& s) {
  String out;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if ((uint8_t)c < 0x80) out += c;
  }
  return out;
}

void textoCentralizado(const String& txt, int16_t y, uint8_t tamanho, uint16_t cor) {
  tft.setTextSize(tamanho);
  tft.setTextColor(cor);
  tft.setTextWrap(false);
  int16_t x1, y1;
  uint16_t w, h;
  tft.getTextBounds(txt, 0, 0, &x1, &y1, &w, &h);
  int16_t x = (tft.width() - (int16_t)w) / 2;
  if (x < 0) x = 0;
  tft.setCursor(x, y);
  tft.print(txt);
}

// Maior tamanho que couber numa linha; senão quebra. Retorna o y seguinte.
int16_t textoAjustado(String txt, int16_t y, uint16_t cor, uint8_t tamMax) {
  for (uint8_t tam = tamMax; tam >= 2; tam--) {
    int porLinha = tft.width() / (6 * tam);
    if ((int)txt.length() <= porLinha) {
      textoCentralizado(txt, y, tam, cor);
      return y + 8 * tam + 6;
    }
  }
  const uint8_t tam = 2;
  int porLinha = tft.width() / (6 * tam);
  while (txt.length() > 0) {
    int corte;
    if ((int)txt.length() <= porLinha) {
      corte = txt.length();
    } else {
      corte = txt.lastIndexOf(' ', porLinha);
      if (corte <= 0) corte = porLinha;
    }
    textoCentralizado(txt.substring(0, corte), y, tam, cor);
    txt = txt.substring(corte);
    txt.trim();
    y += 8 * tam + 4;
  }
  return y;
}

void desenharCabecalho() {
  tft.fillRect(0, 0, tft.width(), 26, COR_CABECALHO);
  tft.setTextWrap(false);
  tft.setTextSize(2);
  tft.setTextColor(ILI9341_WHITE);
  tft.setCursor(8, 6);
  tft.print("MACRO CAM");

  String status;
  uint16_t cor;
  if (okTreino && okInspecao) {
    status = "2 SERVIDORES!";
    cor = ILI9341_YELLOW;
  } else if (okTreino) {
    status = especieTreino.length() ? String("TREINO: ") + especieTreino : String("TREINO");
    cor = ILI9341_CYAN;
  } else if (okInspecao) {
    status = "INSPECAO";
    cor = ILI9341_GREEN;
  } else {
    status = "sem PC";
    cor = ILI9341_RED;
  }
  status = soAscii(status);
  int maxLetras = (tft.width() - 128) / 6;
  if ((int)status.length() > maxLetras) status = status.substring(0, maxLetras);
  tft.setTextSize(1);
  tft.setCursor(tft.width() - 6 - (int)status.length() * 6, 10);
  tft.setTextColor(cor);
  tft.print(status);
  precisaRedesenhar = false;
}

void desenharRodape(const String& txt) {
  int16_t y = tft.height() - 14;
  tft.fillRect(0, y - 2, tft.width(), 16, ILI9341_BLACK);
  tft.setTextSize(1);
  tft.setTextColor(ILI9341_DARKGREY);
  tft.setCursor(6, y);
  tft.print(txt);
  String fotos = "fotos: " + String(fotosEnviadas);
  tft.setCursor(tft.width() - 6 - (int)fotos.length() * 6, y);
  tft.print(fotos);
}

void tela(const String& titulo, const String& detalhe, uint16_t cor, const String& rodape) {
  naTelaPronto = false;
  tft.fillScreen(ILI9341_BLACK);
  desenharCabecalho();
  int16_t y = textoAjustado(soAscii(titulo), 70, cor, 4);
  if (detalhe.length() > 0) {
    textoAjustado(soAscii(detalhe), y + 16, ILI9341_WHITE, 2);
  }
  if (rodape.length() > 0) {
    desenharRodape(rodape);
  } else {
    desenharRodape(String("Wi-Fi: ") + AP_NOME);
  }
}

void tela(const String& titulo, const String& detalhe, uint16_t cor) {
  tela(titulo, detalhe, cor, "");
}

void telaPronto() {
  if (!cameraOk) {
    tela("ERRO CAMERA", "Confira o flat cable e reinicie", ILI9341_RED);
  } else if (okTreino && okInspecao) {
    tela("2 SERVIDORES", "Deixe so um rodando no note: treino OU inspecao", ILI9341_YELLOW);
  } else if (okTreino) {
    if (especieTreino.length()) {
      tela("TREINO", especieTreino + ": aperte ou segure o gatilho (1 foto/s)", ILI9341_CYAN);
    } else {
      tela("TREINO", "Escolha a especie na pagina do note (localhost:8001)", ILI9341_YELLOW);
    }
  } else if (okInspecao) {
    tela("PRONTO", "Aperte o gatilho pra identificar a madeira", ILI9341_GREEN);
  } else {
    tela("AGUARDANDO PC",
         String("Wi-Fi ") + AP_NOME + " (senha " + AP_SENHA + ") e rode servidor_treino.py ou servidor_inspecao.py",
         ILI9341_YELLOW);
  }
  naTelaPronto = true;
}

// ---------------- Rede ----------------
void handleRegistrar() {
  String papel = web.hasArg("papel") ? web.arg("papel") : String("inspecao");
  String porta = web.hasArg("porta") ? web.arg("porta") : String("8000");
  String base  = String("http://") + web.client().remoteIP().toString() + ":" + porta;

  if (papel == "treino") {
    if (base != baseTreino) {
      baseTreino = base;
      Serial.printf("[REDE] servidor de TREINO se apresentou: %s\n", base.c_str());
    }
    contatoTreino = millis();
    String especie = web.arg("rotulo");
    if (especie != especieTreino) {
      especieTreino = especie;
      Serial.printf("[REDE] especie do treino: %s\n", especie.length() ? especie.c_str() : "(nenhuma ainda)");
      precisaRedesenhar = true;
    }
  } else {
    if (base != baseInspecao) {
      baseInspecao = base;
      Serial.printf("[REDE] servidor de INSPECAO se apresentou: %s\n", base.c_str());
    }
    contatoInspecao = millis();
  }
  web.send(200, "application/json", String("{\"ok\":true,\"aparelho\":\"") + ID_APARELHO + "\"}");
}

void handleRaiz() {
  String txt = "Macro Cam OK\nTreino: ";
  txt += okTreino ? baseTreino : String("desligado");
  txt += "\nInspecao: ";
  txt += okInspecao ? baseInspecao : String("desligado");
  web.send(200, "text/plain", txt);
}

void eventoWiFi(WiFiEvent_t evento, WiFiEventInfo_t info) {
  switch (evento) {
    case ARDUINO_EVENT_WIFI_AP_STACONNECTED:
      Serial.println("[WIFI] um aparelho entrou na rede (notebook?)");
      break;
    case ARDUINO_EVENT_WIFI_AP_STADISCONNECTED:
      Serial.println("[WIFI] um aparelho saiu da rede");
      break;
    case ARDUINO_EVENT_WIFI_AP_STAIPASSIGNED:
      Serial.printf("[WIFI] IP entregue ao aparelho: %s\n",
                    IPAddress(info.wifi_ap_staipassigned.ip.addr).toString().c_str());
      break;
    default:
      break;
  }
}

void iniciarRede() {
  WiFi.onEvent(eventoWiFi);
  WiFi.mode(WIFI_AP);
  bool ok = WiFi.softAP(AP_NOME, AP_SENHA);
  WiFi.setSleep(false);
  Serial.printf("[WIFI] rede \"%s\" (senha %s): %s. ESP em http://%s\n", AP_NOME, AP_SENHA,
                ok ? "criada" : "FALHOU", WiFi.softAPIP().toString().c_str());
  web.on("/registrar", handleRegistrar);
  web.on("/", handleRaiz);
  web.begin();
  Serial.println("[WIFI] esperando o servidor do notebook se apresentar...");
}

uint16_t corDe(const char* nome) {
  if (!strcmp(nome, "verde"))    return ILI9341_GREEN;
  if (!strcmp(nome, "amarelo"))  return ILI9341_YELLOW;
  if (!strcmp(nome, "vermelho")) return ILI9341_RED;
  if (!strcmp(nome, "azul"))     return ILI9341_CYAN;
  return ILI9341_WHITE;
}

Resposta chamarServidor(bool treino, const String& rota, uint8_t* dados, size_t tamanho, const char* tipo) {
  Resposta r = { false, "ERRO", "", ILI9341_RED };
  String url = (treino ? baseTreino : baseInspecao) + rota;
  Serial.printf("[ENVIO] POST %s (%u KB)...\n", url.c_str(), (unsigned)(tamanho / 1024));

  HTTPClient http;
  http.setConnectTimeout(5000);
  http.setTimeout(20000);
  if (!http.begin(url)) {
    Serial.println("[ENVIO] ERRO: endereco invalido");
    r.detalhe = "Endereco do servidor invalido";
    return r;
  }
  http.addHeader("Content-Type", tipo);
  http.addHeader("X-Aparelho", ID_APARELHO);

  uint32_t t0 = millis();
  int codigo = http.POST(dados, tamanho);
  uint32_t ms = millis() - t0;
  if (codigo <= 0) {
    Serial.printf("[ENVIO] FALHOU depois de %lu ms: %s\n", (unsigned long)ms,
                  HTTPClient::errorToString(codigo).c_str());
    Serial.println("[ENVIO] dica: firewall do Windows bloqueando o Python? servidor fechou?");
    http.end();
    r.detalhe = "PC nao respondeu (firewall?)";
    return r;
  }

  String corpo = http.getString();
  http.end();
  if (treino) contatoTreino = millis(); else contatoInspecao = millis();
  Serial.printf("[ENVIO] HTTP %d em %lu ms\n", codigo, (unsigned long)ms);
  Serial.printf("[ENVIO] resposta: %s\n", corpo.c_str());

  JsonDocument doc;
  if (deserializeJson(doc, corpo)) {
    Serial.println("[ENVIO] ERRO: resposta nao e JSON");
    r.detalhe = "Resposta invalida (HTTP " + String(codigo) + ")";
    return r;
  }

  const char* titulo  = doc["titulo"]  | "";
  const char* detalhe = doc["detalhe"] | "";
  const char* cor     = doc["cor"]     | "branco";

  r.ok  = (codigo == 200) && (doc["ok"] | false);
  r.cor = corDe(cor);
  if (strlen(titulo) > 0) r.titulo = titulo;
  else                    r.titulo = r.ok ? "OK" : "ERRO";
  if (strlen(detalhe) > 0) r.detalhe = detalhe;
  else                     r.detalhe = String("HTTP ") + String(codigo);
  return r;
}

// ---------------- Câmera ----------------
bool iniciarCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer   = LEDC_TIMER_0;
  c.pin_d0 = CAM_Y2;  c.pin_d1 = CAM_Y3;  c.pin_d2 = CAM_Y4;  c.pin_d3 = CAM_Y5;
  c.pin_d4 = CAM_Y6;  c.pin_d5 = CAM_Y7;  c.pin_d6 = CAM_Y8;  c.pin_d7 = CAM_Y9;
  c.pin_xclk     = CAM_XCLK;
  c.pin_pclk     = CAM_PCLK;
  c.pin_vsync    = CAM_VSYNC;
  c.pin_href     = CAM_HREF;
  c.pin_sccb_sda = CAM_SIOD;
  c.pin_sccb_scl = CAM_SIOC;
  c.pin_pwdn     = CAM_PWDN;
  c.pin_reset    = CAM_RESET;
  c.xclk_freq_hz = CAM_XCLK_HZ;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size   = RESOLUCAO;
  c.jpeg_quality = QUALIDADE_JPEG;
  c.fb_count     = 2;
  c.fb_location  = CAMERA_FB_IN_PSRAM;
  c.grab_mode    = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("[CAMERA] FALHOU: erro 0x%x\n", (unsigned)err);
    if (err == ESP_ERR_NOT_FOUND) Serial.println("[CAMERA] -> sensor nao encontrado: flat cable solto/invertido?");
    if (err == ESP_ERR_NO_MEM)    Serial.println("[CAMERA] -> sem memoria: PSRAM esta em OPI PSRAM?");
    return false;
  }

  sensor_t* s = esp_camera_sensor_get();
  Serial.printf("[CAMERA] OK. Sensor PID: 0x%04X\n", s->id.PID);
  if (s->id.PID != OV5640_PID) {
    Serial.println("[CAMERA] aviso: o sensor detectado nao e OV5640");
  }
  if (s->set_contrast)   s->set_contrast(s, CAM_CONTRASTE);
  if (s->set_sharpness)  s->set_sharpness(s, CAM_NITIDEZ);
  if (s->set_saturation) s->set_saturation(s, CAM_SATURACAO);
  if (s->set_lenc)       s->set_lenc(s, 1);
  if (s->set_exposure_ctrl) s->set_exposure_ctrl(s, 1);
  if (s->set_gain_ctrl)  s->set_gain_ctrl(s, 1);
  if (CAM_BRANCO == 0) {
    if (s->set_whitebal) s->set_whitebal(s, 1);
    if (s->set_wb_mode)  s->set_wb_mode(s, 0);
  } else {
    if (s->set_whitebal) s->set_whitebal(s, 1);
    if (s->set_awb_gain) s->set_awb_gain(s, 1);
    if (s->set_wb_mode)  s->set_wb_mode(s, CAM_BRANCO);
  }
  Serial.printf("[CAMERA] ajustes: XCLK %d MHz, JPEG %d, contraste %d, nitidez %d, saturacao %d, branco %s\n",
                CAM_XCLK_HZ / 1000000, QUALIDADE_JPEG, CAM_CONTRASTE, CAM_NITIDEZ, CAM_SATURACAO,
                CAM_BRANCO == 0 ? "automatico" : "fixo (sol)");

  // Imagem espelhada ou de ponta-cabeça:
  // s->set_vflip(s, 1);
  // s->set_hmirror(s, 1);
  return true;
}

camera_fb_t* tirarFoto() {
  // LEDs recém-acesos: dá tempo da exposição ajustar
  ledsUsar();
  uint32_t acesos = millis() - ledsAcesosEm;
  if (acesos < ESPERA_LEDS_MS) {
    Serial.printf("[FOTO] esperando %lu ms a exposicao ajustar com os LEDs\n",
                  (unsigned long)(ESPERA_LEDS_MS - acesos));
    delay(ESPERA_LEDS_MS - acesos);
  }
  for (int i = 0; i < FRAMES_DESCARTE; i++) {
    camera_fb_t* velho = esp_camera_fb_get();
    if (velho) esp_camera_fb_return(velho);
  }
  camera_fb_t* fb = esp_camera_fb_get();
  ledsUsar();
  return fb;
}

// ---------------- Gatilho ----------------
bool gatilhoSegurado() {
  bool l = (digitalRead(PINO_GATILHO) == LOW);
  if (USAR_BOOT_COMO_GATILHO) l = l || (digitalRead(0) == LOW);
  return l;
}

// true só no instante do aperto (debounce de 40 ms)
bool gatilhoApertado() {
  static bool primeiraVez     = true;
  static bool estadoEstavel   = false;
  static bool leituraAnterior = false;
  static uint32_t mudouEm     = 0;

  bool leitura = gatilhoSegurado();
  if (primeiraVez) {
    // ligou com o gatilho apertado: só conta depois de soltar
    primeiraVez = false;
    estadoEstavel = leituraAnterior = leitura;
    return false;
  }
  if (leitura != leituraAnterior) {
    leituraAnterior = leitura;
    mudouEm = millis();
  }
  if (millis() - mudouEm > 40 && leitura != estadoEstavel) {
    estadoEstavel = leitura;
    Serial.printf("[GATILHO] %s\n", estadoEstavel ? "apertado" : "solto");
    if (estadoEstavel) return true;
  }
  return false;
}

// ---------------- Captura ----------------
// Retorna true se a foto foi pro treino (segurando o gatilho, continua tirando)
bool cicloDeCaptura(bool emRajada) {
  if (!cameraOk) {
    Serial.println("[FOTO] cancelada: a camera nao iniciou (veja [CAMERA] no inicio)");
    tela("ERRO CAMERA", "Confira o flat cable e reinicie", ILI9341_RED);
    return false;
  }
  if (okTreino && okInspecao) {
    Serial.println("[FOTO] cancelada: os DOIS servidores estao ligados. Feche um deles.");
    tela("2 SERVIDORES", "Deixe so um rodando no note: treino OU inspecao", ILI9341_YELLOW);
    return false;
  }
  if (!okTreino && !okInspecao) {
    Serial.println("[FOTO] cancelada: nenhum servidor se apresentou.");
    Serial.println("[FOTO] -> notebook no Wi-Fi MacroCam? servidor_treino.py ou servidor_inspecao.py rodando?");
    tela("SEM PC", "Rode servidor_treino.py ou servidor_inspecao.py no note", ILI9341_RED);
    return false;
  }
  bool treino = okTreino;

  if (!emRajada) tela("FOTO...", "Segure firme", ILI9341_WHITE);
  uint32_t t0 = millis();
  camera_fb_t* fb = tirarFoto();
  if (!fb) {
    Serial.println("[FOTO] ERRO: a camera nao entregou a foto");
    tela("ERRO", "Falha ao capturar a foto", ILI9341_RED);
    return false;
  }
  Serial.printf("[FOTO] capturada: %u KB, %ux%u, em %lu ms -> servidor de %s\n",
                (unsigned)(fb->len / 1024), (unsigned)fb->width, (unsigned)fb->height,
                (unsigned long)(millis() - t0), treino ? "TREINO" : "INSPECAO");

  tela(treino ? "ENVIANDO..." : "ANALISANDO...",
       String("Foto de ") + String((unsigned)(fb->len / 1024)) + " KB enviada ao note", ILI9341_CYAN);
  Resposta r = chamarServidor(treino, "/api/captura", fb->buf, fb->len, "image/jpeg");
  esp_camera_fb_return(fb);

  if (r.ok) fotosEnviadas++;
  Serial.printf("[TELA] %s | %s\n", r.titulo.c_str(), r.detalhe.c_str());
  bool rajada = r.ok && treino;
  tela(r.titulo, r.detalhe, r.cor,
       rajada ? "segure = 1 foto/s" : "gatilho = nova foto");
  return rajada;
}

// ---------------- Serial ----------------
void imprimirStatus(bool completo) {
  const char* servidor = (okTreino && okInspecao) ? "OS DOIS (feche um!)"
                       : okTreino ? "TREINO" : okInspecao ? "INSPECAO" : "nenhum";
  if (!completo) {
    Serial.printf("[STATUS] Wi-Fi: %d aparelho(s) | servidor: %s | gatilho: %s | LEDs: %s | fotos: %lu\n",
                  WiFi.softAPgetStationNum(), servidor, gatilhoSegurado() ? "APERTADO" : "solto",
                  ledsAcesos ? "acesos" : "apagados", (unsigned long)fotosEnviadas);
    return;
  }
  Serial.println("------------------------------------------------------------");
  Serial.printf("[STATUS] camera: %s | fotos enviadas: %lu\n", cameraOk ? "OK" : "ERRO", (unsigned long)fotosEnviadas);
  Serial.printf("[STATUS] Wi-Fi %s: %d aparelho(s) conectado(s)\n", AP_NOME, WiFi.softAPgetStationNum());
  Serial.printf("[STATUS] servidor TREINO:   %s", okTreino ? baseTreino.c_str() : "desligado");
  if (okTreino) Serial.printf(" (especie: %s)", especieTreino.length() ? especieTreino.c_str() : "nenhuma");
  Serial.println();
  Serial.printf("[STATUS] servidor INSPECAO: %s\n", okInspecao ? baseInspecao.c_str() : "desligado");
  Serial.printf("[STATUS] gatilho (GPIO%d): %s | LEDs (GPIO%d): %s\n", PINO_GATILHO,
                gatilhoSegurado() ? "APERTADO" : "solto", PINO_LEDS, ledsAcesos ? "acesos" : "apagados");
  Serial.println("[STATUS] comandos: f = foto | s = status | l = liga/desliga LEDs");
  Serial.println("------------------------------------------------------------");
}

void lerComandoSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'f' || c == 'F') {
      Serial.println("[SERIAL] comando: tirar foto");
      pedidoFotoSerial = true;
    } else if (c == 's' || c == 'S') {
      imprimirStatus(true);
    } else if (c == 'l' || c == 'L') {
      Serial.println("[SERIAL] comando: liga/desliga LEDs");
      ultimoUsoLeds = millis();
      leds(!ledsAcesos);
    }
  }
}

void setup() {
  // LEDs antes de tudo: o pino pode ter pull-up na placa e acender sozinho
  pinMode(PINO_LEDS, OUTPUT);
  leds(LEDS_APAGAR_APOS_MS == 0);

  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("============================================================");
  Serial.println("  MACRO CAM - iniciando");
  Serial.println("============================================================");

  pinMode(PINO_GATILHO, INPUT_PULLUP);
  if (USAR_BOOT_COMO_GATILHO) pinMode(0, INPUT_PULLUP);
  Serial.printf("[GATILHO] GPIO%d agora: %s\n", PINO_GATILHO,
                gatilhoSegurado() ? "APERTADO (se nao estiver apertando, confira a fiacao!)" : "solto (ok)");
  Serial.printf("[LED] pino GPIO%d, apagados; acendem no gatilho e apagam apos %d s sem uso\n",
                PINO_LEDS, LEDS_APAGAR_APOS_MS / 1000);

  if (TFT_BL >= 0) {
    pinMode(TFT_BL, OUTPUT);
    digitalWrite(TFT_BL, HIGH);
  }
  SPI.begin(TFT_SCK, TFT_MISO, TFT_MOSI, TFT_CS);
  tft.begin(40000000);
  tft.setRotation(TFT_ROTACAO);
  tela("INICIANDO", "Camera...", ILI9341_WHITE);
  Serial.println("[TELA] iniciada");

  if (!psramFound()) {
    Serial.println("[PSRAM] NAO encontrada! Ferramentas > PSRAM > OPI PSRAM e grave de novo");
    tela("ERRO PSRAM", "Ferramentas > PSRAM > OPI PSRAM", ILI9341_RED);
    while (true) delay(1000);
  }
  Serial.printf("[PSRAM] OK, %u KB livres\n", (unsigned)(ESP.getFreePsram() / 1024));

  cameraOk = iniciarCamera();
  iniciarRede();
  telaPronto();
  Serial.println("[PRONTO] comandos no Monitor Serial: f = foto | s = status | l = liga/desliga LEDs");
}

void loop() {
  web.handleClient();
  lerComandoSerial();

  bool agoraT = baseTreino.length() > 0 && (millis() - contatoTreino < VALIDADE_REGISTRO_MS);
  bool agoraI = baseInspecao.length() > 0 && (millis() - contatoInspecao < VALIDADE_REGISTRO_MS);
  if (agoraT != okTreino) {
    okTreino = agoraT;
    Serial.printf("[REDE] servidor de TREINO %s\n", okTreino ? "CONECTADO" : "sumiu (10 s sem sinal)");
    precisaRedesenhar = true;
  }
  if (agoraI != okInspecao) {
    okInspecao = agoraI;
    Serial.printf("[REDE] servidor de INSPECAO %s\n", okInspecao ? "CONECTADO" : "sumiu (10 s sem sinal)");
    precisaRedesenhar = true;
  }
  if (precisaRedesenhar) {
    if (okTreino && okInspecao) Serial.println("[REDE] ATENCAO: os dois servidores estao ligados. Deixe so um.");
    if (naTelaPronto) telaPronto();
    else desenharCabecalho();
  }

  ledsVerificarInatividade();

  static uint32_t ultimoStatus = 0;
  if (millis() - ultimoStatus >= STATUS_SERIAL_MS) {
    ultimoStatus = millis();
    imprimirStatus(false);
  }

  bool apertou = gatilhoApertado();
  if (apertou || pedidoFotoSerial) {
    pedidoFotoSerial = false;
    ledsUsar();
    uint32_t inicio = millis();
    bool rajada = cicloDeCaptura(false);

    if (rajada && apertou && gatilhoSegurado()) Serial.println("[RAJADA] gatilho segurado: 1 foto por segundo");
    while (rajada && apertou && gatilhoSegurado()) {
      while (millis() - inicio < INTERVALO_RAJADA_MS && gatilhoSegurado()) {
        web.handleClient();
        delay(5);
      }
      if (!gatilhoSegurado()) break;
      inicio = millis();
      rajada = cicloDeCaptura(true);
    }
  }

  delay(2);
}
