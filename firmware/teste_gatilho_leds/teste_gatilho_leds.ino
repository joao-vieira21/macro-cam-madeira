/*
 * Teste do gatilho e dos LEDs (sem câmera, tela ou Wi-Fi).
 * Monitor Serial em 115200.
 *
 * Os LEDs piscam a cada 2 s. Se ficarem acesos direto, o problema é no
 * circuito do LED. O Serial mostra o gatilho e o BOOT quando mudam: parado
 * deve aparecer "solto (HIGH)".
 */

#define PINO_GATILHO 39
#define PINO_LEDS    40

void setup() {
  pinMode(PINO_LEDS, OUTPUT);
  digitalWrite(PINO_LEDS, LOW);

  Serial.begin(115200);
  delay(1500);
  pinMode(PINO_GATILHO, INPUT_PULLUP);
  pinMode(0, INPUT_PULLUP);
  Serial.println("\n=== TESTE GATILHO / LEDS ===");
  Serial.println("LEDs devem piscar a cada 2 s. Aperte e solte o gatilho algumas vezes.");
}

void loop() {
  static uint32_t ultimaTroca = 0;
  static bool ledLigado = false;
  if (millis() - ultimaTroca >= 2000) {
    ultimaTroca = millis();
    ledLigado = !ledLigado;
    digitalWrite(PINO_LEDS, ledLigado ? HIGH : LOW);
    Serial.printf("LEDs: %s (GPIO%d = %s)\n", ledLigado ? "LIGADOS" : "desligados", PINO_LEDS, ledLigado ? "HIGH" : "LOW");
  }

  static int antesGatilho = -1, antesBoot = -1;
  int gatilho = digitalRead(PINO_GATILHO);
  int boot    = digitalRead(0);
  if (gatilho != antesGatilho || boot != antesBoot) {
    antesGatilho = gatilho;
    antesBoot    = boot;
    Serial.printf("Gatilho GPIO%d: %s   |   BOOT GPIO0: %s\n", PINO_GATILHO,
                  gatilho == LOW ? "APERTADO (LOW)" : "solto (HIGH)",
                  boot    == LOW ? "APERTADO (LOW)" : "solto (HIGH)");
  }
  delay(10);
}
