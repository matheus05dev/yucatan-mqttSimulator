# 🌦️ Yucatan MQTT Simulator & Red-Team Suite

> Gêmeo Digital (*Digital Twin*) em Python do microcontrolador **ESP32** e suíte de testes de intrusão (**Red-Team IoT**) para validação de telemetria, geolocalização Wi-Fi via kernel (`pywifi`) e auditoria das defesas Zero-Trust da **Yucatan API**.

---

## 🎯 Escopo & Os 2 Módulos do Repositório

Este repositório cumpre dois papéis complementares no ecossistema **Yucatan** (UNIP Sorocaba — Projeto e Desenvolvimento 2):

1. **`simulator.py` (Gêmeo Digital da Estação ESP32)**:
   * Emula com fidelidade bit-a-bit o comportamento do firmware C++ (`estacao.cpp`) sem exigir a placa física conectada na porta USB.
   * **Memória Não-Volátil Emulada (`estacao_config.txt`)**: Sorteia um `UUIDv4` no primeiro boot e o reaproveita nas execuções seguintes.
   * **Captura RF Nativa (`pywifi`) + Filtro GDOP + Min-Heap $O(N \log K)$**: Acessa diretamente a placa Wi-Fi do computador para ler os BSSIDs e RSSIs reais em `dBm`, aplica a deduplicação MAC (`0xFD` bitmask), seleciona o Top-10 via `heapq.nlargest` e publica cifrado em **`AES-256-GCM`** no tópico `estacao/{UUID}/localizacao`.
   * **4 Motores de Biosimulação Climática**: Gera séries temporais contínuas e fisicamente coerentes assinadas com **`HMAC-SHA256`** e `nonce` de alta precisão (`time.time_ns() // 1_000_000`) no tópico `estacao/{UUID}/dados`.

2. **`ataque_mqtt.py` (Arsenal Red-Team / Pentest IoT)**:
   * Ferramenta interativa de estresse cibernético construída para atacar o broker Mosquitto com **6 vetores reais de invasão IoT** (MITM com chave vazada, MITM sem chave, Replay Attack temporal, Bit-Flipping `^ 0xFF` em `AES-256-GCM`, Spam Ghost de exaustão de banco e Sniffer/Spoofing de ID), comprovando ao vivo a eficácia do *Silent Drop* da API.

---

## 📂 Estrutura do Repositório

```text
yucatan-mqttSimulator/
├── simulator.py            # Gêmeo Digital (4 motores de clima + pywifi + AES-GCM + HMAC)
├── ataque_mqtt.py          # Arsenal Red-Team com 6 ataques contra o Broker/API
├── estacao_config.txt      # Persistência local do UUIDv4 da estação (gerado no 1º boot)
├── .env.example            # Template da chave secreta compartilhada
├── requirements.txt        # Dependências (paho-mqtt, pywifi, cryptography, python-dotenv)
└── docs/                   # Manuais técnicos, física de simulação e provas de segurança
```

---

## ⚡ Quickstart (Como Rodar em 3 Minutos)

### 1. Pré-requisitos
* **Broker MQTT (Mosquitto)** rodando em `localhost:1883` e **`yucatan-api`** ativa em `localhost:8000`.
* Placa Wi-Fi habilitada no computador host (para a varredura `pywifi` no boot do simulador).

### 2. Configurar Ambiente e `.env`
```powershell
# 1. Criar e ativar o ambiente virtual
py -3.12 -m venv venv
venv\Scripts\activate

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Criar o arquivo .env a partir do exemplo
Copy-Item .env.example .env
```

Configure no `.env` exatamente o mesmo token definido na API e no ESP32:
```ini
HARDWARE_SECRET_TOKEN="sua_chave_secreta_compartilhada"
```

### 3. Executar o Simulador ou o Arsenal Red-Team
```powershell
# Rodar a Estação Virtual (escolha entre os modos 1 a 4 no menu)
python simulator.py

# Rodar a Suíte de Ataques IoT (escolha entre os ataques 1 a 6 no menu)
python ataque_mqtt.py
```

---

## 📡 Contratos das 2 Vias de Comunicação MQTT

### Via 1: Tópico de Geolocalização Blindada (`estacao/{UUID}/localizacao`)
Disparado exclusivamente na ignição do script (`loop_counter == 1`). Os BSSIDs reais da vizinhança viajam encriptados em `AES-256-GCM`:
```json
{
  "station_id": "efb9a3b2-82b7-48af-9a22-925b2bfb96d1",
  "iv": "kkg8NZmw7CdAbDoj",
  "tag": "2x1weHJLwpIrx7/fq9R3nA==",
  "ciphertext": "mpUDVTCVZ1V65ccUG93QV28mfojmwJ7RUDS..."
}
```

### Via 2: Tópico de Telemetria Assinada (`estacao/{UUID}/dados`)
Disparado continuamente a cada `10 segundos` com assinatura `HMAC-SHA256`:
```json
{
  "station_id": "efb9a3b2-82b7-48af-9a22-925b2bfb96d1",
  "mac": "50:BB:B5:9C:A3:3C",
  "temperatura": 22,
  "umidade": 88,
  "luz_pct": 28,
  "pressao": 1011,
  "gas": 0,
  "chuva_mm": 12,
  "nonce": 1760643912450,
  "signature": "6b1c9ea804c0771e7a5fb043090ec2dd465607019bf..."
}
```

> 💡 **Gestão Multi-Estação & Modo Enxame**: Ao iniciar o `simulator.py`, você pode escolher uma estação individual ou ativar o **Modo Enxame (`[T]`)** para disparar todas as estações cadastradas em `estacoes.json` simultaneamente no mesmo loop. Cada estação do enxame possui seu próprio `UUID`, MAC virtual derivado (`52:XX:...`) e física de microclima independente com assinaturas `HMAC-SHA256` e triangulação `AES-256-GCM` individuais!

---

## 📚 Documentação Técnica Aprofundada (`/docs`)

1. [**`01_Motores_Biosimulacao_e_Fisica.md`**](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/docs/01_Motores_Biosimulacao_e_Fisica.md) — Modelagem estocástica dos 4 modos climáticos, travas de domínio físico (*Clamping*), persistência de identidade e aritmética de nonce sem drift IEEE 754 (`time_ns`).
2. [**`02_Base_Geolocalizacao_e_Captura_RF_PyWiFi.md`**](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/docs/02_Base_Geolocalizacao_e_Captura_RF_PyWiFi.md) — Base da Geolocalização no Simulador: acesso ao driver de rádio via `pywifi`, filtro de deduplicação GDOP (`0xFD` bitmask), `heapq.nlargest` $O(N \log K)$ e criptografia `AESGCM`.
3. [**`03_Arsenal_RedTeam_e_Provas_Logicas.md`**](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/docs/03_Arsenal_RedTeam_e_Provas_Logicas.md) — Documentação completa do `ataque_mqtt.py`: dissecação dos 6 ataques cibernéticos e a Tabela-Verdade provando como a API neutraliza cada vetor.
