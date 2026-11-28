# 03 - Arsenal Red-Team (`ataque_mqtt.py`) & Provas Lógicas de Defesa

Este documento especifica o funcionamento da suíte de testes de intrusão [**`ataque_mqtt.py`**](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/ataque_mqtt.py). O script foi desenhado para executar **6 ataques cibernéticos reais** contra o Broker MQTT e provar empiricamente (no console da **Yucatan API** e no banco PostgreSQL) como a arquitetura Zero-Trust neutraliza cada ameaça em memória RAM via **Drop Silencioso**.

---

## 💀 1. Visão Geral dos 6 Vetores de Ataque Implementados

```mermaid
flowchart TD
    RedTeam["💀 ataque_mqtt.py: Menu Interativo (1 a 6)"] --> A1["Ataque 1: MITM COM Chave (HMAC válido + 999°C)"]
    RedTeam --> A2["Ataque 2: MITM SEM Chave (Chave falsa)"]
    RedTeam --> A3["Ataque 3: Replay Temporal (Pacote de 2h atrás)"]
    RedTeam --> A4["Ataque 4: Tampering AES-GCM (Bit-Flipping XOR)"]
    RedTeam --> A5["Ataque 5: Spam Ghost DoS (UUIDs randômicos)"]
    RedTeam --> A6["Ataque 6: Sniffer + Spoofing ID (Rouba UUID real)"]

    A1 --> B5["🛑 Barrado em P5: validate_sensor_reading"]
    A2 & A5 & A6 --> B4["🛑 Barrado em P4: hmac.compare_digest == False"]
    A3 --> B2["🛑 Barrado em P2: |now - nonce| > 120.000 ms"]
    A4 --> BGCM["🛑 Barrado no GHASH: InvalidTag em GF(2¹²⁸)"]
```

---

## 🔬 2. Dissecação Técnica de Cada Ataque vs. Resposta da API

### Ataque 1 - MITM *COM* Chave Secreta Vazada (Linhas 55–71)
* **Hipótese de Ameaça**: Um invasor conseguiu extrair o `HARDWARE_SECRET_TOKEN` (ex.: via engenharia reversa ou vazamento de `.env`) e tenta injetar leituras catastróficas (`temperatura: 999`, `pressao: 9999`) com uma assinatura `HMAC-SHA256` **matematicamente válida** e `nonce` atual.
* **O que o script faz**:
  ```python
  texto_base = f"{fake_uuid}|{nonce}|999|99|99|9999|999|99"
  sig_real = hmac.new(REAL_SECRET.encode(), texto_base.encode(), hashlib.sha256).hexdigest()
  ```
* **Como a API neutraliza (`Proposição P5 = F`)**:
  O pacote passa pelas barreiras criptográficas ($P_1, P_2, P_3, P_4 = \mathbf{V}$), mas colide na **Validação de Sanidade Física (`validate_sensor_reading`)**. Como $\exists s \in S$ tal que $v_s \notin [\min_s, \max_s]$ (`temperatura=999.0 fora do range -40.0~60.0`), a API executa o Drop Silencioso antes do `INSERT`.

---

### Ataque 2 - MITM *SEM* Chave Secreta (Linhas 72–88)
* **Hipótese de Ameaça**: Um invasor conectado ao Mosquitto tenta publicar dados falsos assinando com uma chave chutada (`b"chave_inventada_pelo_hacker"`).
* **Como a API neutraliza (`Proposição P4 = F`)**:
  A comparação em tempo constante `hmac.compare_digest(computed_sig, signature)` retorna `False`. O pacote é descartado na 4ª barreira em microssegundos.

---

### Ataque 3 - Ataque de Replay Temporal (Linhas 89–101)
* **Hipótese de Ameaça**: O invasor captura no ar um pacote legítimo assinado pela estação verdadeira (com `REAL_SECRET` e valores físicos normais `25°C, 1013 hPa`) e tenta reenviá-lo horas depois para congelar o dashboard no passado.
* **O que o script faz**:
  ```python
  old_nonce = int(time.time() * 1000) - (1000 * 60 * 60 * 2) # 2 horas atrás
  ```
* **Como a API neutraliza (`Proposição P2 = F` e `P3 = F`)**:
  1. Se o pacote tiver mais de **2 minutos** (`abs(now_ms - nonce) > 120000`), ele morre instantaneamente na **2ª barreira** sem sequer gastar CPU calculando SHA-256.
  2. Se o atacante reenviar no mesmo segundo (dentro dos 2 minutos), ele morre na **3ª barreira** (`nonce in seen_nonces` em $O(1)$).

---

### Ataque 4 - Manipulação Criptográfica Bit-Flipping no `AES-256-GCM` (Linhas 102–122)
* **Hipótese de Ameaça**: No tópico `estacao/{UUID}/localizacao`, um atacante intercepta o pacote cifrado e altera **1 único byte** do `ciphertext` aplicando um `XOR` binário (`^ 0xFF`) para tentar deslocar a localização da estação no mapa sem conhecer a chave.
* **O que o script faz**:
  ```python
  ct_hacker = bytearray(ct_and_tag[:-16])
  ct_hacker[0] = ct_hacker[0] ^ 0xFF # Inverte todos os 8 bits do primeiro byte cifrado
  ```
* **Como a API neutraliza (`Falha Algébrica em GF(2^128)`)**:
  Como o modo **GCM (Galois/Counter Mode)** é um esquema **AEAD**, a `tag` de 16 bytes autentica cada bit do `ciphertext`. Ao rodar `aesgcm.decrypt(iv, ciphertext + tag, None)` em `app/core/crypto.py`, o polinômio GHASH recalculado diverge da `tag`, levantando exceção imediata e abortando a chamada ao Google Maps.

---

### Ataque 5 - Spam Ghost / Exaustão de Persistência no PostgreSQL (Linhas 123–135)
* **Hipótese de Ameaça**: O atacante dispara um laço gerando $N$ estações fantasmas (`uuid.uuid4()`) a cada milissegundo para tentar acionar a auto-criação de estações (`ensure_station_exists_by_id`) e lotar o disco do banco PostgreSQL com milhões de registros lixo.
* **Como a API neutraliza (`Inversão Arquitetural Zero-Trust`)**:
  Na `yucatan-api`, a função `ensure_station_exists_by_id` só é chamada na **linha 120 de `mqtt.py`**, **depois** que o pacote já superou `HMAC-SHA256` e `SENSOR_LIMITS`. Como os pacotes do Spam Ghost não possuem assinatura válida, `100%` das milhões de requisições morrem na memória RAM com **zero queries emitidas ao PostgreSQL**.

---

### Ataque 6 - Sniffer Passivo + Ataque de Spoofing (Anti-Banimento) (Linhas 136–179)
* **Hipótese de Ameaça (O Ataque Mais Sofisticado)**:
  Se um servidor IoT implementar um *Firewall de Rate-Limit / Fail2Ban ingênuo* que bloqueia por 10 minutos qualquer `station_id` que envie 20 pacotes com assinatura inválida, um invasor pode derrubar uma estação legítima sem saber a senha dela!
* **O que o script faz**:
  1. Entra em **Modo Sniffer** assinando `estacao/+/dados` no Mosquitto;
  2. Aguarda silenciosamente uma estação ESP32 real transmitir na rede e captura o seu `station_id` verdadeiro (`alvo_uuid = vitima_capturada[0]`);
  3. Desconecta o sniffer e dispara uma rajada de $N$ pacotes com assinaturas falsas em nome da `alvo_uuid` para tentar forçar o backend a banir a estação verdadeira!
* **Como a API neutraliza (`ADR 02 - Revogação de Banimento por ID + Silent Drop`)**:
  Exatamente por causa desse vetor demonstrado pelo `ataque_mqtt.py`, a arquitetura da **Yucatan API** aboliu listas de banimento por `station_id`. Cada pacote é julgado individualmente por sua prova matemática (`HMAC-SHA256`): a rajada falsa do atacante sofre *Silent Drop* em RAM, enquanto o pacote verdadeiro enviado pelo ESP32 legítimo no segundo seguinte é aceito normalmente, mantendo **100% de disponibilidade (*Uptime*)** da estação vítima!

---

## 📊 3. Matriz de Verificação Rápida (Gabarito para Apresentação / Banca)

| Opção no Menu (`ataque_mqtt.py`) | Tópico Alvo | Barreira que Intercepta na API | Log Esperado no Console da `yucatan-api` | Impacto no Banco PostgreSQL |
| :---: | :--- | :--- | :--- | :---: |
| **`1`** | `estacao/{id}/dados` | **Barreira 5 (`P5`)**: Limites Físicos | `[MQTT-SECURITY] 🌡️ Leitura fisicamente impossível: temperatura=999.0` | `0 INSERTs` |
| **`2`** | `estacao/{id}/dados` | **Barreira 4 (`P4`)**: `HMAC-SHA256` | `[MQTT-SECURITY] ⚠️ Intrusão detectada HMAC em: estacao/...` | `0 INSERTs` |
| **`3`** | `estacao/{id}/dados` | **Barreira 2 (`P2`)**: Janela `>120s` | `[MQTT-SECURITY] ⏳ Replay Attack Temporal: Pacote obsoleto (>2min).` | `0 INSERTs` |
| **`4`** | `estacao/{id}/localizacao` | **Decriptação AEAD**: Tag `AES-GCM` | `[CRYPTO-ERROR] ❌ Falha GCM/AES-256: Provavel tentativa de intrusao...` | `0 INSERTs` |
| **`5`** | `estacao/{rnd}/dados` | **Barreira 4 (`P4`)**: Anti-Ghost DoS | `[MQTT-SECURITY] ⚠️ Intrusão detectada HMAC` (para cada Ghost) | `0 Estações Criadas` |
| **`6`** | `estacao/{vitima}/dados` | **Barreira 4 (`P4`)**: Drop sem Ban | Descarta os falsos e **continua salvando os pacotes reais da vítima!** | Vítima segue `100% Online` |
